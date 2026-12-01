"""The mover: how every byte of compute moves, through its links (contract boundary 3), and what a
program that carries this file alone of compute takes with it, rosa-local's computer's part
(``deploy/rosa-local``): a file's digest, by which compute names every file, and ``TASK``, the
variable that names where a job's task lies. It imports nothing else of compute (``test_walls``),
and the rest of compute takes these from here, so each is defined once."""

from __future__ import annotations

import base64
import hashlib
import http.client
import os
import random
import socket
import threading
import time
import uuid
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import suppress
from pathlib import Path
from threading import Event, Lock, Thread
from urllib.parse import urlsplit
from urllib.request import url2pathname

STALL_SECONDS = 300
REQUEST_SECONDS = 60
# The variable under which a machine states, in a job's environment, the folder where it mounted
# the task the job's request names (``compute.runtime``, boundary 7); a person's computer names its
# own copy of a task's files under it too.
TASK = "COMPUTE_TASK"


class Refused(ValueError):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def present(path, size):
    """Whether a whole file of ``size`` is at ``path``: each arrives by one rename, so one at its
    size is complete, and no byte is read."""
    return path.is_file() and path.stat().st_size == size


# --- the mover ----------------------------------------------------------------------------------

# The bytes read or sent at a time.
BLOCK = 1024 * 1024
# A part that fails for a reason that may pass is tried again, after a wait that doubles from the
# first of these seconds to the last and is drawn between half and one and a half times, for as long
# as ``STALL_SECONDS`` from its first failure.
BACKOFF = (1, 30)
# How many times the links of one part may be renewed, after they ended or after a copy they were
# to went: links that end again at once are a fault.
RENEWALS = 3
# The answers of a store that mean a part is done, that its link has ended, that its object is
# gone, and that the object is already there (contract/README.md, boundary 3).
DONE, EXPIRED, GONE, ALREADY = (200, 204, 206), 403, 404, 412


class _Again(Exception):
    """A part failed for a reason that may pass: a 409, a 5xx, or a connection that broke."""


class _Expired(Exception):
    """A link has ended: the store answered 403."""


class _Gone(Exception):
    """A download found no object at its link: the store answered 404."""


def _times(matrix, vector):
    total = 0
    for row in matrix:
        if not vector:
            break
        if vector & 1:
            total ^= row
        vector >>= 1
    return total


def _square(matrix):
    return [_times(matrix, row) for row in matrix]


def crc32_combine(first, second, length):
    """The CRC-32 of two byte strings joined, from their CRC-32s and the length of the second: the
    whole-file checksum of a multipart upload is made as its parts are read, however they are
    spread over connections. This is zlib's ``crc32_combine``, which Python does not expose."""
    if length <= 0:
        return first
    # The operator that appends one zero bit, then two, then four; each square doubles it.
    odd = _square(_square([0xEDB88320] + [1 << n for n in range(31)]))
    while True:
        even = _square(odd)
        if length & 1:
            first = _times(even, first)
        length >>= 1
        if not length:
            break
        odd = _square(even)
        if length & 1:
            first = _times(odd, first)
        length >>= 1
        if not length:
            break
    return first ^ second


class _Item:
    """One file in flight: where it is read from or written to, its ``FILE`` of links, and what a
    download or an upload keeps while its parts arrive in any order."""

    def __init__(self, path, file, temporary):
        self.path, self.file, self.size = Path(path), file, file["size"]
        self.download = file["parts"][0]["method"] == "GET"
        self.lock, self.remaining, self.told = Lock(), len(file["parts"]), None
        self.etags, self.crcs = {}, {}
        # A download goes to a file of its own, which one rename makes the file.
        self.temporary, self.descriptor = None, None
        if self.download:
            folder = self.path.parent if temporary is None else Path(temporary)
            self.temporary = folder / f".{self.path.name}.{uuid.uuid4().hex}.part"

    def completed(self):
        """What a multipart upload returns for its second ``PUT /views``; None for any other."""
        if not self.file["upload_id"]:
            return None
        parts = self.file["parts"]
        crc = self.crcs[0]
        for index in range(1, len(parts)):
            crc = crc32_combine(crc, self.crcs[index], parts[index]["length"])
        return {
            "upload_id": self.file["upload_id"],
            "parts": [
                {"number": part["number"], "etag": self.etags[index]}
                for index, part in enumerate(parts)
            ],
            "crc32": base64.b64encode(crc.to_bytes(4, "big")).decode(),
        }


class _Mover:
    """The state of one ``move``: its items, its threads' connections, and the way it stops."""

    def __init__(self, items, connections, temporary, renew, missing, cancelled, timeout, connect):
        self.items = [_Item(path, file, temporary) for path, file in items]
        self.connections, self.renew, self.missing = connections, renew, missing
        self.cancelled, self.connect = cancelled, connect
        self.deadline = None if timeout is None else time.monotonic() + timeout
        self.stopped, self.guard, self.failures = Event(), Lock(), []
        self.opened, self.local = [], threading.local()

    # -- stopping -------------------------------------------------------------------------------

    def stop(self, error):
        """Record the first failure and cut every connection, so that no thread waits on a store
        that no longer matters."""
        with self.guard:
            if not self.failures:
                self.failures.append(error)
            self.stopped.set()
            connections = tuple(self.opened)
        for connection in connections:
            if connection.sock is not None:
                with suppress(OSError):
                    connection.sock.shutdown(socket.SHUT_RDWR)

    def check(self):
        if self.stopped.is_set():
            raise self.failures[0]

    def watch(self, finished):
        while not finished.wait(0.05):
            if self.deadline is not None and time.monotonic() >= self.deadline:
                return self.stop(TimeoutError("compute transfer deadline expired"))
            if self.cancelled is not None and self.cancelled():
                return self.stop(
                    InterruptedError("output transfer cancelled; job still owns its output")
                )

    # -- the run --------------------------------------------------------------------------------

    def run(self):
        finished, watcher = Event(), None
        if self.cancelled is not None or self.deadline is not None:
            watcher = Thread(target=self.watch, args=(finished,), daemon=True)
            watcher.start()
        try:
            work = self.prepare()
            with ThreadPoolExecutor(max(1, min(self.connections, len(work)))) as pool:
                futures = [pool.submit(self.part, item, index) for item, index in work]
                try:
                    for future in as_completed(futures):
                        future.result()
                except BaseException as error:
                    self.stop(error)
                    for future in futures:
                        future.cancel()
                    raise
        finally:
            finished.set()
            if watcher is not None:
                watcher.join()
            self.close()
        return [item.completed() for item in self.items]

    def prepare(self):
        """Refuse an upload whose origin is not the size it was named at, make the folders each
        download is written to, and list the parts to move, the largest files first."""
        for item in self.items:
            if not item.download:
                if item.path.stat().st_size != item.size:
                    raise ValueError(f"upload size differs from its manifest: {item.path}")
            elif present(item.path, item.size):
                item.remaining = 0
            else:
                item.path.parent.mkdir(parents=True, exist_ok=True)
                item.temporary.parent.mkdir(parents=True, exist_ok=True)
        return [
            (item, index)
            for item in sorted(self.items, key=lambda item: -item.size)
            if item.remaining
            for index in range(len(item.file["parts"]))
        ]

    def close(self):
        """Close every connection, and what a download that did not finish left: its descriptor
        and its temporary file."""
        with self.guard:
            connections, self.opened = tuple(self.opened), []
        for connection in connections:
            connection.close()
        for item in self.items:
            if item.descriptor is not None:
                os.close(item.descriptor)
                item.descriptor = None
                item.temporary.unlink(missing_ok=True)

    # -- one part -------------------------------------------------------------------------------

    def part(self, item, index):
        """Move one part, and when it is the last of its file, land the file. A part that fails
        for a reason that may pass is tried again for as long as ``STALL_SECONDS``; a link that
        has ended is asked of the caller again, and a 404 on a download is told to the caller,
        which may answer new links."""
        began, wait, renewals = time.monotonic(), BACKOFF[0], 0
        self.check()
        if item.download:
            with item.lock:
                # The first of a download's parts to start opens its file and the last closes it,
                # so a move holds no more of its downloads' files open than it has connections.
                if item.descriptor is None:
                    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_CLOEXEC
                    item.descriptor = os.open(item.temporary, flags, 0o666)
                    os.ftruncate(item.descriptor, item.size)
        while True:
            self.check()
            file = item.file
            try:
                kept = (self.get if item.download else self.put)(item, file["parts"][index])
                break
            except _Expired:
                renewals += 1
                self.renewed(item, file, renewals)
            except _Gone:
                with item.lock:
                    # Told once for each of its links, whatever number of its parts find the object
                    # gone; a caller may answer new ones, for a copy in a region that went, which
                    # count as the part's renewals do.
                    if self.missing is not None and item.file is file and item.told is not file:
                        item.told, renewals = file, renewals + 1
                        fresh = self.missing((item.path, file))
                        if fresh is not None and renewals <= RENEWALS:
                            self.relink(item, file, fresh)
                    if item.file is file:
                        raise FileNotFoundError(f"{item.path}: no object at its link") from None
            except _Again as error:
                self.check()
                if time.monotonic() - began > STALL_SECONDS:
                    raise ConnectionError(f"{item.path}: {error}") from error
                self.stopped.wait(wait * random.uniform(0.5, 1.5))
                wait = min(wait * 2, BACKOFF[1])
        with item.lock:
            if not item.download:
                item.etags[index], item.crcs[index] = kept
            item.remaining -= 1
            if item.remaining == 0 and item.download:
                descriptor, item.descriptor = item.descriptor, None
                os.close(descriptor)
                try:
                    os.replace(item.temporary, item.path)
                except BaseException:
                    item.temporary.unlink(missing_ok=True)
                    raise

    def renewed(self, item, seen, renewals):
        """The links of ``seen`` have ended: take the caller's new ones, unless another part of the
        file already has. A multipart upload cannot take new ones, since its parts belong to its
        upload."""
        if self.renew is None or item.file["upload_id"] or renewals > RENEWALS:
            raise Refused(403, f"{item.path}: its links have ended")
        with item.lock:
            if item.file is seen:
                self.relink(item, seen, self.renew((item.path, seen)))

    @staticmethod
    def relink(item, seen, fresh):
        """The item's links are ``fresh`` in place of ``seen``, which must name the same file."""
        if fresh["size"] != seen["size"] or len(fresh["parts"]) != len(seen["parts"]):
            raise ValueError(f"{item.path}: its new links name another file")
        item.file = fresh

    # -- the store ------------------------------------------------------------------------------

    def connection(self, url):
        """This thread's connection to the host of ``url``, that host, and the request target."""
        parts = urlsplit(url)
        kept = self.local.__dict__.setdefault("kept", {})
        if parts.netloc not in kept:
            kept[parts.netloc] = self.connect(parts.netloc)
            with self.guard:
                self.opened.append(kept[parts.netloc])
        target = parts.path + (f"?{parts.query}" if parts.query else "")
        return kept[parts.netloc], parts.netloc, target

    def drop(self, connection):
        """A connection that broke, or whose store refused, is not used again."""
        kept = self.local.__dict__.setdefault("kept", {})
        for netloc in [netloc for netloc, found in kept.items() if found is connection]:
            del kept[netloc]
        connection.close()

    def net(self, connection, call, *arguments):
        """A call that reaches the store: a failure of the connection is a reason to try again."""
        try:
            return call(*arguments)
        except (OSError, http.client.HTTPException) as error:
            self.drop(connection)
            raise _Again(repr(error)) from error

    def refusal(self, connection, response, upload):
        """The exception that says what the part does about a store's answer that is not done."""
        status, text = response.status, ""
        with suppress(OSError, http.client.HTTPException):
            text = response.read(300).decode(errors="replace")
        self.drop(connection)
        if status == EXPIRED:
            raise _Expired
        if status == GONE and not upload:
            raise _Gone
        if status == 409 or status >= 500:
            raise _Again(f"HTTP {status}: {text}")
        raise Refused(status, f"HTTP {status}: {text}")

    def get(self, item, part):
        """Download one part into the file's temporary name, at its offset."""
        if part["url"].startswith("file:"):
            return self.read_local(item, part)
        headers = dict(part["headers"])
        if part["length"]:
            # An empty file is one part of no bytes, which has no range to ask for.
            headers["Range"] = f"bytes={part['offset']}-{part['offset'] + part['length'] - 1}"
        connection, netloc, target = self.connection(part["url"])
        self.net(connection, connection.request, "GET", target, None, {"Host": netloc, **headers})
        response = self.net(connection, connection.getresponse)
        if response.status not in DONE:
            self.refusal(connection, response, False)
        if int(response.getheader("Content-Length", -1)) != part["length"]:
            self.drop(connection)
            raise ValueError(f"{item.path}: download size differs from its manifest")
        offset, remaining = part["offset"], part["length"]
        while remaining:
            self.check()
            block = self.net(connection, response.read, min(BLOCK, remaining))
            if not block:
                self.drop(connection)
                raise _Again("download was interrupted")
            pwrite_all(item.descriptor, block, offset)
            offset, remaining = offset + len(block), remaining - len(block)
        self.net(connection, response.read)
        return None

    def put(self, item, part):
        """Upload one part from the file's origin. Returns its ETag and the CRC-32 of its bytes,
        which a multipart upload keeps."""
        if part["url"].startswith("file:"):
            return self.write_local(item, part)
        connection, netloc, target = self.connection(part["url"])
        headers = {"Host": netloc, "Content-Length": str(part["length"]), **part["headers"]}

        def begin():
            connection.putrequest("PUT", target, skip_host=True, skip_accept_encoding=True)
            for name, value in headers.items():
                connection.putheader(name, value)
            connection.endheaders()

        self.net(connection, begin)
        crc, remaining, cut = 0, part["length"], False
        with item.path.open("rb") as stream:
            stream.seek(part["offset"])
            while remaining and not cut:
                self.check()
                block = stream.read(min(BLOCK, remaining))
                if not block:
                    raise ValueError(f"upload was truncated at its origin: {item.path}")
                try:
                    connection.send(block)
                except OSError:
                    # A store can refuse before the end of the body, and the refusal is waiting.
                    cut = True
                crc, remaining = zlib.crc32(block, crc), remaining - len(block)
        response = self.net(connection, connection.getresponse)
        etag = response.getheader("ETag")
        if response.status == ALREADY:
            # There already, whether or not the store read the whole body before it said so.
            self.net(connection, response.read)
            if cut:
                self.drop(connection)
            return etag, crc
        if response.status in DONE:
            self.net(connection, response.read)
            if cut:
                self.drop(connection)
                raise _Again("the connection broke while the part was sent")
            return etag, crc
        return self.refusal(connection, response, True)

    def read_local(self, item, part):
        """A local place's store is a folder: the object is read where the link says."""
        source = Path(url2pathname(urlsplit(part["url"]).path))
        try:
            stream = source.open("rb")
        except FileNotFoundError:
            raise _Gone from None
        with stream:
            stream.seek(part["offset"])
            offset, remaining = part["offset"], part["length"]
            while remaining:
                self.check()
                block = stream.read(min(BLOCK, remaining))
                if not block:
                    raise ValueError(f"{source} is shorter than its manifest")
                pwrite_all(item.descriptor, block, offset)
                offset, remaining = offset + len(block), remaining - len(block)

    def write_local(self, item, part):
        """The object is written beside and linked in without replacing, so a name that exists is
        a 412, which is done."""
        target = Path(url2pathname(urlsplit(part["url"]).path))
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.upload")
        try:
            with item.path.open("rb") as stream, temporary.open("wb") as output:
                stream.seek(part["offset"])
                remaining = part["length"]
                while remaining:
                    self.check()
                    block = stream.read(min(BLOCK, remaining))
                    if not block:
                        raise ValueError(f"upload was truncated at its origin: {item.path}")
                    output.write(block)
                    remaining -= len(block)
            with suppress(FileExistsError):
                os.link(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return None, 0


def pwrite_all(descriptor, block, offset):
    """``block`` at ``offset`` of a file, all of it: ``os.pwrite`` may write less, and the rest of
    a file made to its full size beforehand would be a hole of zeros, renamed into the cache under
    its digest, which nothing reads again."""
    rest = memoryview(block)
    while rest:
        written = os.pwrite(descriptor, rest, offset)
        rest, offset = rest[written:], offset + written


def connect_to(host):
    """The default connection to a store's host: TLS, verified against the system's authorities."""
    return http.client.HTTPSConnection(host, timeout=REQUEST_SECONDS)


def move(
    items,
    connections=64,
    *,
    temporary=None,
    renew=None,
    missing=None,
    cancelled=None,
    timeout=None,
    connect=connect_to,
):
    """Move files through their links, which is how every byte of compute moves (contract
    boundary 3): a client's upload, a machine's fill, a job's push and a fetch home. No API
    carries a file.

    An item is ``(path, file)``. ``file`` is a ``FILE`` of the contract as an API answers it,
    ``{"size", "upload_id", "parts"}``, each part ``{"url", "method", "offset", "length",
    "headers", "number"}``. ``path`` is the local file the item is moved to or from: a download
    (parts that are ``GET``s) writes it, an upload (``PUT``s) reads it. A link is ``https://`` or,
    at a local place, ``file://``: one code path for the two. Each part moves on a connection of
    its own, up to ``connections`` at once, a download with ``Range``.

    A download is written under a temporary name, in the folder ``temporary`` (the folder of the
    job that asked, which no other job may clear) or beside ``path``, and one rename makes it the
    file once every part is whole: ``path`` is whole or not there at all. A file whole at ``path``
    already is skipped, so a move repeated moves only what is missing. Nothing is hashed here:
    whoever made the bytes named them, and a store that is given the SHA-256 of an upload checks
    it. A multipart upload's whole-file CRC-32 is made as its parts are read.

    The store's answers are acted on as the contract says. 403, a link that has ended:
    ``renew((path, file))`` answers the file's new ``FILE``, from any of the mover's threads
    (never for a multipart upload, whose parts belong to its upload). 404 on a download:
    ``missing((path, file))`` is called once for those links, and may raise to say more, or answer
    the file's new ``FILE``, home's in place of a region's copy that went, and the move goes on;
    otherwise it fails with ``FileNotFoundError`` naming the path. 412 on an upload: the object is
    there, which is done.
    400, and every other answer under 500 but 409: ``Refused``, and nothing is tried again. 409,
    5xx and a broken connection: the part is tried again with a jittered backoff, for
    ``STALL_SECONDS``.

    On the first failure every connection is cut and the move raises it. ``cancelled``, a
    callable, is asked every 50 ms and stops the move with ``InterruptedError``; ``timeout``
    seconds in all stop it with ``TimeoutError``. ``connect(host)`` makes the connection to a
    store's host.

    Returns, for each item in order, ``None`` or, for a multipart upload, the document its second
    ``PUT /views`` carries as ``completed``: ``{"upload_id", "parts": [{"number", "etag"}],
    "crc32"}``."""
    return _Mover(items, connections, temporary, renew, missing, cancelled, timeout, connect).run()


def fetch_links(files, *, timeout=None):
    """Download each file of ``files``, ``{PATH: FILE}``, by the links another program asked for
    (``compute.client.links``), as ``fetch_view`` moves a file: one whole at its size already is
    left, and any other is written under a temporary name beside it and renamed whole once it is at
    its size. No byte is hashed, and an ended link is not asked again: the caller checks what landed
    and asks its giver again. It raises ``OSError`` for a store that does not answer, ``Refused``
    for an ended link and ``ValueError`` for a file not at its size."""
    move([(Path(path), file) for path, file in files.items()], timeout=timeout)


def digest_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()
