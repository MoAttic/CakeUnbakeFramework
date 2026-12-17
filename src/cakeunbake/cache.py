"""The one content addressed cache of the framework.

A key is the SHA-256 of a canonical JSON list of its parts: the input bytes, the exact argv and the hashes of the
tool files. A value is stored once under its key and read back byte for byte. The cache lives in the project's
`.cakeunbake/cache`, or in the folder `CAKEUNBAKE_CACHE` names so several trees share one store.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path


def key(*parts: object) -> str:
    def norm(part: object) -> object:
        if isinstance(part, bytes):
            return {"sha256": hashlib.sha256(part).hexdigest()}
        if isinstance(part, Path):
            return str(part)
        if isinstance(part, (list, tuple)):
            return [norm(p) for p in part]
        if isinstance(part, dict):
            return {str(k): norm(v) for k, v in sorted(part.items())}
        return part

    text = json.dumps([norm(p) for p in parts], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class Stats:
    entries: int
    bytes: int


class Store:
    def __init__(self, root: Path) -> None:
        self.root = root

    @classmethod
    def for_project(cls, state_dir: Path) -> Store:
        shared = os.environ.get("CAKEUNBAKE_CACHE")
        return cls(Path(shared) if shared else state_dir / "cache")

    def _path(self, name: str) -> Path:
        return self.root / name[:2] / name

    def get(self, name: str) -> bytes | None:
        path = self._path(name)
        return path.read_bytes() if path.is_file() else None

    def put(self, name: str, value: bytes) -> None:
        path = self._path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temp = tempfile.mkstemp(dir=path.parent, prefix=".put-")
        with os.fdopen(handle, "wb") as out:
            out.write(value)
        os.replace(temp, path)

    def stats(self) -> Stats:
        entries = 0
        size = 0
        if self.root.is_dir():
            for folder in self.root.iterdir():
                if folder.is_dir():
                    for item in folder.iterdir():
                        if item.is_file() and not item.name.startswith("."):
                            entries += 1
                            size += item.stat().st_size
        return Stats(entries, size)

    def clear(self) -> None:
        if self.root.is_dir():
            shutil.rmtree(self.root)
