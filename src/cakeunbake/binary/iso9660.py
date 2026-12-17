"""An ISO 9660 volume in 2048 byte sectors or in raw 2352 byte sectors (mode 1, or mode 2 form 1)."""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

SYNC = b"\x00" + b"\xff" * 10 + b"\x00"
SECTOR = 2048


class IsoError(ValueError):
    """The bytes hold no ISO 9660 volume."""


@dataclass(frozen=True)
class Entry:
    path: str
    lba: int
    size: int
    folder: bool


class Iso9660:
    """A volume read from bytes. Paths use forward slashes and drop the `;1` version suffix."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        if data[:12] == SYNC:
            self.sector_size = 2352
            self.user_offset = 16 if data[15] == 1 else 24
        else:
            self.sector_size = SECTOR
            self.user_offset = 0
        pvd = self.sector(16)
        if pvd[1:6] != b"CD001" or pvd[0] != 1:
            raise IsoError("no primary volume descriptor at sector 16")
        self.system_id = pvd[8:40].decode("latin-1").strip()
        self.volume_id = pvd[40:72].decode("latin-1").strip()
        root = pvd[156:190]
        self.entries: list[Entry] = []
        self._walk(struct.unpack_from("<I", root, 2)[0], struct.unpack_from("<I", root, 10)[0], "", 0)

    def sector(self, lba: int) -> bytes:
        start = lba * self.sector_size + self.user_offset
        return self.data[start : start + SECTOR]

    def extent(self, lba: int, size: int) -> bytes:
        if self.sector_size == SECTOR:
            return self.data[lba * SECTOR : lba * SECTOR + size]
        out = bytearray()
        for i in range((size + SECTOR - 1) // SECTOR):
            out += self.sector(lba + i)
        return bytes(out[:size])

    def _walk(self, lba: int, size: int, prefix: str, depth: int) -> None:
        if depth > 32:
            raise IsoError("folders nest deeper than 32")
        data = self.extent(lba, size)
        i = 0
        while i < len(data):
            length = data[i]
            if length == 0:
                i = (i // SECTOR + 1) * SECTOR
                continue
            record = data[i : i + length]
            name = record[33 : 33 + record[32]]
            i += length
            if name in (b"\x00", b"\x01"):
                continue
            text = name.decode("latin-1").split(";")[0]
            extent = struct.unpack_from("<I", record, 2)[0]
            data_length = struct.unpack_from("<I", record, 10)[0]
            folder = bool(record[25] & 2)
            self.entries.append(Entry(prefix + text, extent, data_length, folder))
            if folder:
                self._walk(extent, data_length, prefix + text + "/", depth + 1)

    def files(self) -> list[Entry]:
        return [e for e in self.entries if not e.folder]

    def read(self, path: str) -> bytes:
        wanted = path.lstrip("/").upper()
        for entry in self.files():
            if entry.path.upper() == wanted:
                return self.extent(entry.lba, entry.size)
        raise FileNotFoundError(path)

    def sha256(self, entry: Entry) -> str:
        return hashlib.sha256(self.extent(entry.lba, entry.size)).hexdigest()
