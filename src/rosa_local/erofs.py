"""A task's image as a tree, extracted with the standard library alone, since a person's computer
mounts nothing (``rosa_local.host.Cache.image``).

An image is EROFS as a task's data job makes it (``mkfs.erofs --all-root``, no compression): each
file's data flat in its blocks, its tail packed after its inode or not. An image that says it uses
any other feature of the format (its superblock's ``feature_incompat``) is refused, so a builder
that starts compressing is told so here and nothing is extracted wrong. What it lays is what
``fsck.erofs --extract --preserve-perms`` laid: each folder, file and symbolic link, a hard link as
a hard link, with its mode, less any setuid, setgid or sticky bit, and its time.
"""

from __future__ import annotations

import os
import stat
import struct
from collections.abc import Iterator
from dataclasses import dataclass

MAGIC = 0xE0F5E1E2
# Where the superblock is, and the size of the slots an inode's number counts from the metadata.
_SUPER, _SLOT = 1024, 32
# A folder's entry: its inode's number, where its name starts in its block, its kind and a pad.
_ENTRY = struct.Struct("<QHBx")
# The two layouts of flat data: all in blocks, or its last block's part after the inode.
_PLAIN, _INLINE = 0, 2
_READ = 1 << 20


@dataclass(frozen=True)
class _Inode:
    mode: int
    links: int
    size: int
    mtime_ns: int
    layout: int
    block: int
    inline: int


def extract(image: str | os.PathLike[str], tree: str | os.PathLike[str]) -> None:
    """Lay the tree of the EROFS image ``image`` at ``tree``, which must not exist."""
    fd = os.open(image, os.O_RDONLY)
    try:
        _Image(fd).lay(os.fsencode(tree))
    finally:
        os.close(fd)


class _Image:
    def __init__(self, fd: int) -> None:
        self.fd = fd
        sb = os.pread(fd, 128, _SUPER)
        if len(sb) < 128 or struct.unpack_from("<I", sb)[0] != MAGIC:
            raise ValueError("the file is not an EROFS image")
        self.bits = sb[0x0C]
        (self.root,) = struct.unpack_from("<H", sb, 0x0E)
        self.epoch, self.nsec, _, meta = struct.unpack_from("<QIII", sb, 0x18)
        (incompat,) = struct.unpack_from("<I", sb, 0x50)
        if incompat:
            raise ValueError(
                f"the image uses EROFS features {incompat:#x}, which rosa-local does not extract"
            )
        self.meta = meta << self.bits
        self.folder_block = 1 << (self.bits + sb[0x5A])
        # The path each inode with more than one name was first laid at.
        self.laid: dict[int, bytes] = {}

    def inode(self, nid: int) -> _Inode:
        at = self.meta + nid * _SLOT
        head = os.pread(self.fd, 64, at)
        form, xattrs, mode = struct.unpack_from("<HHH", head)
        if form & 1:
            size, block = struct.unpack_from("<QI", head, 0x08)
            seconds, nsec, links = struct.unpack_from("<QII", head, 0x20)
            length = 64
        else:
            links, size, since, block = struct.unpack_from("<HIII", head, 0x06)
            seconds, nsec, length = self.epoch + since, self.nsec, 32
        inline = at + length + (12 + 4 * (xattrs - 1) if xattrs else 0)
        return _Inode(mode, links, size, seconds * 10**9 + nsec, form >> 1 & 7, block, inline)

    def data(self, node: _Inode) -> Iterator[bytes]:
        """The inode's data, in reads of at most a MiB."""
        if node.layout == _PLAIN:
            tail = node.size
        elif node.layout == _INLINE:
            tail = (node.size - 1) >> self.bits << self.bits if node.size else 0
        else:
            raise ValueError(
                f"the image holds data of layout {node.layout}, which rosa-local does not extract"
            )
        for at, length in ((node.block << self.bits, tail), (node.inline, node.size - tail)):
            while length:
                read = os.pread(self.fd, min(length, _READ), at)
                if not read:
                    raise ValueError("the image ends before a file's data")
                yield read
                at, length = at + len(read), length - len(read)

    def entries(self, node: _Inode) -> Iterator[tuple[bytes, int]]:
        """A folder's names and their inodes' numbers, less ``.`` and ``..``: a name that is empty
        or holds a ``/`` or a NUL refused, with ``ValueError``."""
        data = b"".join(self.data(node))
        for start in range(0, len(data), self.folder_block):
            block = data[start : start + self.folder_block]
            count = _ENTRY.unpack_from(block)[1] // _ENTRY.size
            entries = [_ENTRY.unpack_from(block, i * _ENTRY.size) for i in range(count)]
            ends = [offset for _, offset, _ in entries[1:]] + [len(block)]
            for (nid, offset, _), end in zip(entries, ends):
                # The last name of a block is padded with NULs to its end.
                name = block[offset:end].rstrip(b"\0")
                if not name or b"/" in name or b"\0" in name:
                    raise ValueError(f"the image holds a folder's entry named {name!r}")
                if name not in (b".", b".."):
                    yield name, nid

    def lay(self, path: bytes, nid: int | None = None) -> None:
        nid = self.root if nid is None else nid
        node = self.inode(nid)
        kind = stat.S_IFMT(node.mode)
        if kind == stat.S_IFDIR:
            os.mkdir(path, 0o700)
            for name, child in self.entries(node):
                self.lay(os.path.join(path, name), child)
        elif kind == stat.S_IFREG:
            if nid in self.laid:
                os.link(self.laid[nid], path)
                return
            with open(path, "xb") as file:
                for read in self.data(node):
                    file.write(read)
            if node.links > 1:
                self.laid[nid] = path
        elif kind == stat.S_IFLNK:
            os.symlink(b"".join(self.data(node)), path)
        else:
            raise ValueError(
                f"the image holds {os.fsdecode(path)}, of a kind rosa-local does not extract"
            )
        if kind != stat.S_IFLNK:
            # No setuid, setgid or sticky bit.
            os.chmod(path, node.mode & 0o777)
        os.utime(path, ns=(node.mtime_ns, node.mtime_ns), follow_symlinks=False)
