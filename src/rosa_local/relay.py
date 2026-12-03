"""A session's frames by way of the relay, at ``relay.rosadelmar.com``, which both ends dial: a
process of our run's end by its own name (``campaign``), with the token our end's run holds, and the
computer of each of the run's people (those who joined it, its starter first) by its name for
itself, with the key the website gave that computer when its person paired it (``rosa_local.pair``),
which opens the relay alone. A person holds a run on one computer at a time, so our end names a
computer by its person.

One connection (``Relay``) carries every session of its end, each session's frames (``Frames``,
``rosa_local.remote``) tagged with the session our end names. A frame is one frame of the relay's
or, when its text is longer than ``WHOLE``, pieces of ``PIECE`` characters, since the relay keeps
each of its frames as one row of 2 MiB at most. Its sender counts what it sends on each process of
our run's end from 1, on from the count the relay says it has taken as the connection opens, keeps
each until the relay's receipt covers it, and sends again what it keeps, in order, each time the
connection opens. Its receiver says it has seen each frame as it comes (``seen``), by which the
relay paces what it sends, a window at a time; it hands each frame to its session once, however
often it comes, and says it has it (its receipt, after which the relay forgets it) once its session
has acted on it: when the session asks for its next frame, or ends. A frame of a session that has
ended, or that our end never opened, is taken and dropped. At the computer, a session begins with
its ``open`` (``rosa_local.remote``), and ``sessions`` yields each as it comes.

Our end makes each session for the person whose computer it runs on (``session``'s ``person``):
each frame it sends names that person (``computer``), and the relay names the person whose
computer sent each frame that comes, which our end takes only for a session of that person's. The
relay numbers each stream on its own, the frames of one process of our end to one computer and
those of every computer to one process, so that each end counts as though it had one peer. Our
end reads where each computer stands in ``computers``, by its person: ``there`` or ``away`` once it
has held the run, and ``there()`` lists those there, in the order they first held it.

A process that starts again goes on from where the relay stands. Its receipts go on from just
before the first frame of each process that comes to it. A computer that starts again holding
sessions makes each before it connects (``session``), so that what waits for it comes to it, and
learns the relay's count before it sends, though no frame has come: its first frame on each process
is of no session, which our end drops.

A process whose sessions each run on an event loop of their own, as our run's labs do, starts the
connection on a loop and thread of its own (``start``), and each session's frames cross to it.

A computer learns which runs want it from the relay too, with the same key (``runs``): the relay
asks the website, which answers from its runs, and the key opens nothing else there.

A computer dials the relay one of two ways, its dial's wire (``DIAL``): a connection for each run
it holds (``Relay``, wire 1), or one for every run (``Computer``, wire 2), on which it asks to hold
each run it serves, is told it holds it or why not, lets it go, and is sent the runs that want it
as they change, in place of asking for them. On it, each run's frames are as on wire 1 (``Relay``'s
of one run, ``Computer.relay``), each message naming its run, and the relay paces it with one window
across its runs. The frames a session's two ends say to each other are the same either way.

A computer says what setups it offers beside its presence (``rosa_local.setups.word``), one message,
``{"setups": [ROW, ...], "unready": {NAME: WHY}, "room": BOOL, "size": {"cores": N,
"memory_bytes": N}}``: the rows it offers, of those each it cannot run a lab on now with why,
whether it holds its labs in a room of ours, and, a person's, its logical CPUs and memory. It says
it as each connection opens and again as it changes (``say``): on wire 1 on each run's connection,
and on wire 2 once, up its one connection. The relay keeps its newest word while the computer holds
a run and tells our end each of its keys beside where the computer stands, by its person, which our
end reads in ``offered``, ``unready``, ``room`` and ``size``: a computer that has said none of a
key, a host before it, has no entry there, nor does any computer where the relay passes none of
it, as one before ``size`` does.

A computer beats on its one connection (``BEAT``), as it opens and every ``BEAT_SECONDS`` after:
a computer asleep closes nothing, so the relay learns it went by its silence alone, and takes one
that has beaten and then misses three beats as gone, telling each run it held that it is away and
when it last beat (``since``, in milliseconds). The
relay's answer to it says nothing this end reads.
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import AsyncIterator, Iterator, Mapping
from typing import Any
from urllib.parse import quote

from websockets.asyncio.client import ClientConnection, connect, process_exception
from websockets.exceptions import ConnectionClosed, InvalidStatus

from rosa_local import site
from runtime._json import json

# Where the relay is, and the website's page, where a person pairs a computer (`rosa_local.pair`),
# as this rosa-local was built; a computer reads both from the website's document
# (`rosa_local.site.read`).
ADDRESS = site.RELAY
SITE = site.ORIGIN
COMPUTER = "computer"
# The number of what the two ends of a run's frames speak, raised only by a change an older end
# cannot read: our end says it in each session's `open`, and a host
# serves an open of its number or an older one (`rosa_local.host`), one that says none being of an
# end before it, which speaks 1's frames. 2, a lab started the one way (`Session.one_launch`). 3, a
# lab on a person's computer runs its harness over ACP, whose record is what comes up of it
# (`rosa_local.acp`). Our end says it of a lab alone, saying one less of every other session, which
# neither changed, so that a host of 2 serves those.
WIRE = 3
# The number of how a computer dials the relay, which is the dial's own and not the open's: raised
# with ``WIRE``, every host of the number before would rest every lab of a run of this one. 1, a
# connection for each run (``Relay``); 2, one for every run (``Computer``). The relay tells the two
# by their routes and serves both; a computer dials the lower of this and the newest the website's
# document names (``rosa_local.site.Document.relay_wire``), so that it never dials a route its relay
# lacks.
DIAL = 2
# The longest text of a frame that goes as one of the relay's, and of each piece of a longer one,
# whose text is escaped again inside the relay's frame, which at most doubles it: both within the
# relay's 2 MiB.
WHOLE = 2**20
PIECE = 2**19
# What a computer sends on its one connection that the relay has not yet taken, at most: the
# relay's object of the computer holds each message in its memory until the run's object takes it,
# and nothing pauses the computer's socket meanwhile, as a connection of the run's own is paused by
# the relay's writing each message down. The relay's own window.
UP = 16 * 2**20


# Where a computer asks the relay for its person's runs that want it, and for the release it takes
# (``rosa_local.update``), and how long it waits.
RUNS = "/v1/computer/runs"
RELEASE = "/v1/computer/release"
_RUNS_SECONDS = 30
# Where a computer dials its one connection (wire 2), and how long it waits to ask again for a run
# the relay refused it for now (503), as one whose machine has not dialled yet.
SOCKET = "/v1/computer/socket"
HOLD_SECONDS = 5.0
# A computer's beat on its one connection, in exactly this text, which the relay answers by itself
# (``{"pong":true}``), and how often it says it. A computer asleep, a Mac with its lid closed,
# leaves its connection open, so the relay takes a computer that has beaten and goes three beats
# without as away. A relay before beats passes over it, as a document that names no run.
BEAT = '{"ping":true}'
BEAT_SECONDS = 30.0
# A wait of a frame's way past which it is written on stderr, what waited and for how long, so that
# a slow answer to a person's computer is placed at this end or this end ruled out.
SLOW_SECONDS = 5.0


@contextlib.contextmanager
def timed(what: str) -> Iterator[None]:
    """What runs inside, written on stderr with how long it took where that passes
    ``SLOW_SECONDS``: a reading for a person, which nothing acts on."""
    began = time.monotonic()
    try:
        yield
    finally:
        if (took := time.monotonic() - began) > SLOW_SECONDS:
            print(f"rosa-local relay: {what} took {took:.1f}s", file=sys.stderr, flush=True)


class Refused(Exception):
    """The relay refused a computer a run on its one connection (wire 2), as its dial of the run
    would be refused, said as ``refusal`` says that: ``STATUS: WHY``."""


class Unpaired(Exception):
    """The relay refused a computer (401): its key, its person having revoked it or being no longer
    on the website's people list, or its rosa-local, older than the website's ``min_version``
    (``outdated``), which its person updates and pairs nothing again for."""


def runs(url: str, token: str) -> dict[str, Any]:
    """What the relay at ``url`` lists for the computer whose key is ``token``: ``{"computer":
    {"id", "name"}, "login", "runs", "ended"}``, the computer as the website keeps it, its person's
    login, each run of theirs whose labs are on a person's computer, an organisation's for a member,
    that wants one now (``runs``), and each that ended in the last day (``ended``), each ``{"id",
    "label", "task", "by", "at", "standing"}``. The key refused raises ``Unpaired``; the relay out
    of reach, ``OSError``."""
    return _get(url, RUNS, token)


def release(url: str, token: str, platform: str) -> dict[str, Any] | None:
    """The release the relay at ``url`` names to the computer whose key is ``token``, for its
    ``platform``: its entry of the website's document's releases with its signature, ``{"version",
    "platform", "url", "sha256", "bytes", "signature"}``, else None, as a relay before the route
    answers (404). The key refused raises ``Unpaired``; the relay out of reach, ``OSError``."""
    try:
        answer = _get(url, f"{RELEASE}?platform={quote(platform)}", token)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise
    return answer.get("release") if isinstance(answer, dict) else None


def _get(url: str, path: str, token: str) -> dict[str, Any]:
    """The relay's answer at ``path`` to the computer whose key is ``token``."""
    # The relay's own address, by HTTP: wss://… is https://…, and ws://… http://….
    request = urllib.request.Request(
        f"http{url.removeprefix('ws')}{path}",
        headers={"Authorization": f"Bearer {token}", "User-Agent": site.USER_AGENT},
    )
    try:
        with site.KEYED.open(request, timeout=_RUNS_SECONDS) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        with error:
            if error.code == 401:
                raise Unpaired(error.read().decode(errors="replace")) from None
            raise


class _Dial(connect):
    """websockets' dial of the relay, which follows no redirect: it would send the key on to
    wherever one points. A redirect is the relay's refusal, as any other status."""

    def process_redirect(self, exc: Exception) -> Exception | str:
        return exc


def refusal(response: Any) -> str:
    """Why the relay turned a connection away, its status and its own words."""
    said = response.body.decode(errors="replace")
    with contextlib.suppress(ValueError, AttributeError, KeyError, TypeError):
        said = json.loads(said)["error"]
    return f"{response.status_code}: {said}"


def _text(document: Mapping[str, Any]) -> str:
    return json.dumps(document, separators=(",", ":"))


class _Session:
    """One session's frames on its end's connection to the relay (``rosa_local.frames.Frames``)."""

    def __init__(self, relay: _Run, end: str, name: str, person: str | None = None) -> None:
        # At our end, the person whose computer runs the session; at the computer, none.
        self.relay, self.end, self.name, self.person = relay, end, name, person
        self.inbox: asyncio.Queue[tuple[list[int], dict[str, Any]]] = asyncio.Queue()
        # The relay's counts of the frame it last handed out, which it has acted on once it asks
        # for the next.
        self.held: list[int] = []

    @property
    def there(self) -> bool:
        return self.relay.computers.get(str(self.person)) == "there"

    async def send(self, frame: Mapping[str, Any]) -> None:
        await self.relay._here(self.relay._send(self.end, self.name, frame, self.person))

    async def receive(self) -> dict[str, Any]:
        return await self.relay._here(self._receive())

    async def close(self) -> None:
        """No more frames: what it holds and what waits for it are acted on, and what comes for it
        from now on is dropped."""
        await self.relay._here(self._close())

    async def _receive(self) -> dict[str, Any]:
        held, self.held = self.held, []
        await self.relay._act(self.end, held)
        self.held, frame = await self.inbox.get()
        return frame

    async def _close(self) -> None:
        self.relay._sessions.pop((self.end, self.name), None)
        self.relay._ended.add((self.end, self.name))
        held, self.held = self.held, []
        while not self.inbox.empty():
            held += self.inbox.get_nowait()[0]
        await self.relay._act(self.end, held)


class _Run:
    """One run's frames at one end of the relay, on whichever connection carries them: the process
    of our run's end named ``end``, or, with none, a computer; on a computer's one connection, each
    message names its ``run``."""

    def __init__(self, end: str | None, run: str | None = None) -> None:
        self.end = end
        self._run = run
        # At our end, where each computer that has held the run stands, by its person; and, of each
        # that has said them, as it last said them, the setups it offers, which of those it cannot
        # run a lab on now with why, whether it holds its labs in a room of ours, and its size.
        self.computers: dict[str, str] = {}
        # Of each away by its silence, when it last beat, in milliseconds since the epoch.
        self.since: dict[str, int] = {}
        self.offered: dict[str, list[dict[str, Any]]] = {}
        self.unready: dict[str, dict[str, str]] = {}
        self.room: dict[str, bool] = {}
        self.size: dict[str, dict[str, int]] = {}
        # Why the relay last turned this connection away while it dials again by itself, as it does
        # a computer whose run's machine has not dialled yet (503); None once it is connected.
        self.waiting: str | None = None
        # Of each process of our run's end: what was sent on it last, and what the relay has not yet
        # said it has; what came on it last; the count just before the first that came to this
        # process; the last receipt it gave; what came and has been acted on, beyond that receipt.
        self._sent: dict[str, int] = {}
        self._unsent: dict[str, dict[int, str]] = {}
        self._seen: dict[str, int] = {}
        self._before: dict[str, int] = {}
        self._have: dict[str, int] = {}
        self._acted: dict[str, set[int]] = {}
        self._sessions: dict[tuple[str, str], _Session] = {}
        self._ended: set[tuple[str, str]] = set()
        self._pieces: dict[tuple[str, str], tuple[list[int], list[str]]] = {}
        self._opened: asyncio.Queue[_Session] = asyncio.Queue()
        self._socket: ClientConnection | None = None
        self._sending = asyncio.Lock()
        # Each session's frames go whole, their pieces in a row; each receipt the relay gives is
        # said to what waits for room under ``UP``.
        self._framing: dict[tuple[str, str], asyncio.Lock] = {}
        self._receipted = asyncio.Event()
        # The loop it runs on once started, else none: the caller's.
        self._loop: asyncio.AbstractEventLoop | None = None
        # Of each END, once this process counts its frames on it on from what the relay has taken
        # (`_counted`); whether a frame has come to this process, after all the relay says first;
        # and the ENDs the computer has asked the relay's count of.
        self._based: dict[str, asyncio.Event] = {}
        self._came = False
        self._asked: set[str] = set()

    def session(self, name: str, end: str | None = None, *, person: str | None = None) -> _Session:
        """Our end's frames of its session ``name`` on the computer of ``person``, or, at the
        computer, those of a session of the process ``end`` that it held before it started again,
        made before it connects so that what waits for that session at the relay comes to it."""
        end = str(self.end) if end is None else end
        made = self._sessions[(end, name)] = _Session(self, end, name, person)
        return made

    def there(self) -> list[str]:
        """At our end, the people whose computers are there now, in the order they first held the
        run."""
        return [person for person, state in self.computers.items() if state == "there"]

    @property
    def connected(self) -> bool:
        """Whether its connection to the relay is open."""
        return self._socket is not None

    async def sessions(self) -> AsyncIterator[_Session]:
        """At the computer, each session our run's end opens, as its ``open`` comes."""
        while True:
            yield await self._opened.get()

    async def _here(self, coroutine):
        """``coroutine`` on the relay's own loop, awaited from whichever loop the caller is on."""
        if self._loop is None or self._loop is asyncio.get_running_loop():
            return await coroutine
        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(coroutine, self._loop))

    def _said(self, document: Mapping[str, Any]) -> str:
        """A message of this run's, as its connection carries it."""
        return _text(document if self._run is None else {"run": self._run, **document})

    async def _connected(self, socket: ClientConnection) -> None:
        """What this end keeps sent again on ``socket``, in order, and its receipts, before
        anything new goes there."""
        kept_now = sum(len(kept) for kept in self._unsent.values())
        with timed(f"sending again the {kept_now} frames kept as the connection opened"):
            async with self._sending:
                for kept in self._unsent.values():
                    for count in sorted(kept):
                        await socket.send(kept[count])
                for end, have in self._have.items():
                    await socket.send(self._said({"have": have, "end": end}))
                self._socket, self.waiting = socket, None

    async def _send(
        self, end: str, session: str, frame: Mapping[str, Any], person: str | None = None
    ) -> None:
        text = _text(frame)
        bodies = (
            [{"frame": frame}]
            if len(text) <= WHOLE
            else [
                {"piece": text[at : at + PIECE], "pieces": -(-len(text) // PIECE)}
                for at in range(0, len(text), PIECE)
            ]
        )
        # Our end's frame names the person whose computer it goes to.
        to = {} if person is None else {"computer": person}
        with timed(f"a frame of {end} waiting for its count"):
            await self._counted(end)
        framing = self._framing.setdefault((end, session), asyncio.Lock())
        with timed(f"a frame of {end} waiting for its session's frames before it"):
            await framing.acquire()
        try:
            for body in bodies:
                with timed(f"a frame of {end} waiting for room under UP"):
                    await self._room()
                with timed(f"a frame of {end} waiting to be sent"):
                    async with self._sending:
                        await self._kept(end, {"session": session, **to, **body})
        finally:
            framing.release()

    async def _room(self) -> None:
        """On a computer's one connection, until what it has sent there and the relay has not taken
        is under ``UP``."""
        while self._run is not None:
            self._receipted.clear()
            if sum(len(text) for kept in self._unsent.values() for text in kept.values()) < UP:
                return
            await self._receipted.wait()

    async def _kept(self, end: str, body: Mapping[str, Any]) -> None:
        """``body`` as the next frame of this end's on ``end``, kept until the relay's receipt
        covers it."""
        count = self._sent[end] = self._sent.get(end, 0) + 1
        sent = self._said({"id": count, "end": end, **body})
        self._unsent.setdefault(end, {})[count] = sent
        await self._out(sent)

    def _base(self, end: str) -> asyncio.Event:
        based = self._based.setdefault(end, asyncio.Event())
        if self._came:
            based.set()
        return based

    async def _counted(self, end: str) -> None:
        """Once this process counts its frames on ``end`` on from what the relay has taken of them,
        which the relay says first as each connection opens: our end always hears it of its own,
        and the computer has it once any frame has come. A computer that started again sends before
        any has, so its first frame on ``end`` is of no session, and the relay's receipt of it says
        its count, whether it took that frame or had taken more."""
        based = self._base(end)
        if not based.is_set() and self.end is None and end not in self._asked:
            self._asked.add(end)
            async with self._sending:
                await self._kept(end, {"session": None, "frame": {}})
        await based.wait()

    async def _out(self, text: str) -> None:
        """To the relay now, if it is connected; what is kept goes again as it opens."""
        if self._socket is not None:
            with contextlib.suppress(ConnectionClosed):
                await self._socket.send(text)

    async def _take(self, message: str | bytes) -> None:
        await self._took(json.loads(message))

    async def _took(self, said: dict[str, Any]) -> None:
        if "computers" in said:
            self.computers = dict(said["computers"])
            self.since = dict(said.get("since", {}))
            self.offered = dict(said.get("setups", {}))
            self.unready = dict(said.get("unready", {}))
            self.room = dict(said.get("room", {}))
            self.size = dict(said.get("size", {}))
            return
        end = said["end"]
        if "id" not in said:
            # The relay's receipt for what this end sent on it.
            kept = self._unsent.get(end, {})
            for count in [count for count in kept if count <= said["have"]]:
                del kept[count]
            self._sent[end] = max(self._sent.get(end, 0), said["have"])
            self._base(end).set()
            self._receipted.set()
            return
        if not self._came:
            self._came = True
            for based in self._based.values():
                based.set()
        count = said["id"]
        # The relay sends more as this end says it has had what came, whatever it has done with it:
        # what it has had before too, which the relay sends again as the connection opens.
        async with self._sending:
            await self._out(self._said({"seen": count, "end": end}))
        if count <= self._seen.get(end, 0):
            return
        self._seen[end] = count
        # What the relay holds of ``end`` comes in order from just after its last receipt, so this
        # process's receipts go on from just before the first frame of it that comes.
        self._before.setdefault(end, count - 1)
        key = (end, said["session"])
        # At our end, the person whose computer sent it, as the relay says.
        sender = said.get("computer")
        if "pieces" in said:
            counts, pieces = self._pieces.setdefault((*key, sender), ([], []))
            counts.append(count)
            pieces.append(said["piece"])
            if len(pieces) < said["pieces"]:
                return
            del self._pieces[(*key, sender)]
            frame = json.loads("".join(pieces))
        else:
            counts, frame = [count], said["frame"]
        session = self._sessions.get(key)
        if session is not None and self.end is not None and session.person != sender:
            # Another computer's frame for a session not on it: taken, and dropped.
            session = None
        if session is None and self.end is None and key not in self._ended:
            if frame.get("kind") == "open":
                session = self._sessions[key] = _Session(self, *key)
                self._opened.put_nowait(session)
        if session is None:
            await self._act(end, counts)
        else:
            session.inbox.put_nowait((counts, frame))

    async def _act(self, end: str, counts: list[int]) -> None:
        """What came on ``end`` and has been acted on: a receipt once all before it has been."""
        if not counts:
            return
        acted = self._acted.setdefault(end, set())
        acted.update(counts)
        have = was = self._have.get(end, self._before[end])
        while have + 1 in acted:
            have += 1
            acted.discard(have)
        if have > was:
            self._have[end] = have
            async with self._sending:
                await self._out(self._said({"have": have, "end": end}))


class Relay(_Run):
    """One end's connection of its own to the relay at ``url`` for the run ``run`` (wire 1): the
    process of our run's end named ``end``, or, with ``computer``, the computer by that name."""

    def __init__(
        self, url: str, run: str, token: str, *, end: str | None = None, computer: str | None = None
    ) -> None:
        super().__init__(end)
        # Paced: the relay sends no more than its window of what this end has not said it has
        # seen (`_take`), so what waits for it fits in the relay's memory as it connects.
        self.address = f"{url}/v1/runs/{run}/" + (
            f"{COMPUTER}?id={quote(computer, safe='')}&paced=true"
            if computer is not None
            else f"{end}?paced=true"
        )
        self._token = token
        self._thread: threading.Thread | None = None
        # At a computer, what it says of its setups (``rosa_local.setups.word``), as it last said
        # it; None until its host says it, and at our end.
        self.word: dict[str, Any] | None = None

    async def say(self, word: Mapping[str, Any]) -> None:
        """What this computer says of its setups, said now and again as each connection opens."""
        await self._here(self._say(dict(word)))

    async def _say(self, word: dict[str, Any]) -> None:
        self.word = word
        async with self._sending:
            await self._out(_text(word))

    async def _connected(self, socket: ClientConnection) -> None:
        await super()._connected(socket)
        if self.word is not None:
            async with self._sending:
                await self._out(_text(self.word))

    def start(self) -> None:
        """The connection on a loop and thread of its own, until ``stop``."""
        loop = self._loop = asyncio.new_event_loop()
        running = loop.create_task(self.run())

        def connected() -> None:
            asyncio.set_event_loop(loop)
            with contextlib.suppress(asyncio.CancelledError):
                loop.run_until_complete(running)
            loop.close()

        self._stop = lambda: loop.call_soon_threadsafe(running.cancel)
        self._thread = threading.Thread(target=connected, name="rosa-local-relay", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """The connection ``start`` began, closed."""
        assert self._thread is not None
        self._stop()
        self._thread.join()

    async def run(self) -> None:
        """The connection, opened again whenever it drops, until the relay refuses it."""
        headers = {"Authorization": f"Bearer {self._token}"}

        def retried(failed: Exception) -> Exception | None:
            # Dialled again as websockets would (a network failure, the relay's 5xx), its why kept.
            if isinstance(failed, InvalidStatus):
                self.waiting = refusal(failed.response)
            return process_exception(failed)

        connections = _Dial(
            self.address,
            additional_headers=headers,
            user_agent_header=site.USER_AGENT,
            max_size=4 * WHOLE,
            process_exception=retried,
        )
        # Closed as this ends, however it ends, so that the connection is closed here and not by
        # the loop's own closing, which finds it still closing and fails (`aclose()`).
        async with contextlib.aclosing(aiter(connections)) as sockets:
            async for socket in sockets:
                try:
                    if self.end is not None:
                        await self._take(await socket.recv())
                    await self._connected(socket)
                    async for message in socket:
                        with timed("a message from the relay"):
                            await self._take(message)
                except ConnectionClosed as closed:
                    print(
                        f"rosa-local relay: connection closed: {closed}",
                        file=sys.stderr,
                        flush=True,
                    )
                finally:
                    self._socket = None


class _Held(_Run):
    """A run's frames on a computer's one connection (``Computer``, wire 2), held while it runs."""

    def __init__(self, computer: Computer, run: str) -> None:
        super().__init__(None, run)
        self._computer = computer
        # Set as the relay refuses the run, with its status and why, while this waits on it.
        self._refusal: asyncio.Future[tuple[int, str]] | None = None

    async def run(self) -> None:
        """The run held on its computer's connection, as that connects, and asked for again where
        the relay refuses it for now (503), until it refuses it otherwise (``Refused``); let go
        as this ends."""
        computer, run = self._computer, str(self._run)
        computer._runs[run] = self
        try:
            while True:
                self._refusal = asyncio.get_running_loop().create_future()
                await computer._send({"hold": run})
                status, why = await self._refusal
                if status != 503:
                    raise Refused(why)
                self.waiting = why
                await asyncio.sleep(HOLD_SECONDS)
        finally:
            if computer._runs.get(run) is self:
                del computer._runs[run]
            self._socket = None
            await computer._send({"let": run})


class Computer:
    """A computer's one connection to the relay at ``url`` (wire 2), with its key ``token``, for
    every run it holds: ``relay`` gives a run's frames on it, held while they run, and the relay
    sends down it the runs that want this computer, as ``runs`` answers them, as it connects and as
    they change (``listed``, ``changed``)."""

    def __init__(self, url: str, token: str) -> None:
        self.address = f"{url}{SOCKET}"
        self._token = token
        # The runs it serves, by their ids.
        self._runs: dict[str, _Held] = {}
        # The relay's last list of the runs that want this computer, None until one has come; set
        # each time one comes.
        self.listed: dict[str, Any] | None = None
        self.changed = asyncio.Event()
        # Why the relay last turned this connection away while it dials again by itself.
        self.waiting: str | None = None
        self._socket: ClientConnection | None = None
        # What this computer says of its setups, as it last said it; None until its host says it.
        self.word: dict[str, Any] | None = None

    def relay(self, run: str) -> _Held:
        """The frames of the run ``run`` on this connection."""
        return _Held(self, run)

    async def run(self) -> None:
        """The connection, opened again whenever it drops, holding again each run it serves, until
        the relay refuses the computer's key: ``Unpaired``, with the relay's reason, as ``runs``
        raises it. Whatever else the relay answers, it dials again as websockets waits, as each
        run's own connection is asked again at wire 1's next list."""
        headers = {"Authorization": f"Bearer {self._token}"}

        def retried(failed: Exception) -> Exception | None:
            if isinstance(failed, InvalidStatus):
                if failed.response.status_code == 401:
                    return Unpaired(failed.response.body.decode(errors="replace"))
                self.waiting = refusal(failed.response)
                return None
            return process_exception(failed)

        connections = _Dial(
            self.address,
            additional_headers=headers,
            user_agent_header=site.USER_AGENT,
            max_size=4 * WHOLE,
            process_exception=retried,
        )
        async with contextlib.aclosing(aiter(connections)) as sockets:
            async for socket in sockets:
                beating = asyncio.ensure_future(self._beat(socket))
                try:
                    self._socket, self.waiting = socket, None
                    print(
                        f"rosa-local relay: connected, holding {len(self._runs)} runs",
                        file=sys.stderr,
                        flush=True,
                    )
                    if self.word is not None:
                        await socket.send(_text(self.word))
                    for run in list(self._runs):
                        await socket.send(_text({"hold": run}))
                    async for message in socket:
                        # One message at a time for every run it holds: one that waits holds up
                        # the rest, receipts among them.
                        with timed("a message from the relay"):
                            await self._take(message)
                except ConnectionClosed as closed:
                    print(
                        f"rosa-local relay: connection closed: {closed}",
                        file=sys.stderr,
                        flush=True,
                    )
                finally:
                    beating.cancel()
                    self._socket = None
                    for held in self._runs.values():
                        held._socket = None

    @staticmethod
    async def _beat(socket: ClientConnection) -> None:
        """``socket``'s beat, as it opens and every ``BEAT_SECONDS`` until it closes."""
        with contextlib.suppress(ConnectionClosed):
            while True:
                await socket.send(BEAT)
                await asyncio.sleep(BEAT_SECONDS)

    async def say(self, word: Mapping[str, Any]) -> None:
        """What this computer says of its setups (``rosa_local.setups.word``), said up its
        connection now and again as it opens, before it holds any run."""
        self.word = dict(word)
        await self._send(self.word)

    async def _send(self, document: Mapping[str, Any]) -> None:
        """To the relay now, if it is connected; what it holds is asked for again as it opens."""
        if self._socket is not None:
            with contextlib.suppress(ConnectionClosed):
                await self._socket.send(_text(document))

    async def _take(self, message: str | bytes) -> None:
        said = json.loads(message)
        if "pong" in said:
            return
        if "runs" in said:
            self.listed = said
            self.changed.set()
            return
        if "held" in said:
            held = self._runs.get(said["held"])
            if held is not None and self._socket is not None:
                await held._connected(self._socket)
            return
        if "refused" in said:
            held = self._runs.get(said["refused"])
            if held is not None:
                held._socket = None
                if held._refusal is not None and not held._refusal.done():
                    held._refusal.set_result((said["status"], f"{said['status']}: {said['error']}"))
            return
        # A frame, a receipt or a `seen` of a run let go waits at the relay for its next holder.
        held = self._runs.get(said.pop("run", None))
        if held is not None:
            await held._took(said)


__all__ = [
    "ADDRESS",
    "COMPUTER",
    "DIAL",
    "PIECE",
    "RELEASE",
    "RUNS",
    "SITE",
    "SOCKET",
    "WHOLE",
    "timed",
    "Computer",
    "Refused",
    "Relay",
    "Unpaired",
    "refusal",
    "release",
    "runs",
]
