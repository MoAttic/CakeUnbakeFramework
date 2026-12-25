"""Old dates for unchanged files after an extraction wrote every file again.

Make trusts file dates. A changed or added file reaches exactly the objects whose lines name it (the assembly deps),
so the extraction stamp keeps its date unless the shared include folder of the version changed. An object that named a
file the extraction no longer makes (the deps as make read them before the extraction) is dated long ago, so make
compiles it and says what it lacks.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

from cakeunbake_n64.deps import LONG_AGO, parse_rules, rules_text


@dataclass(frozen=True)
class Extraction:
    """The extracted files of one version and the file that holds their dates across an extraction."""

    root: str
    build: str
    keep: str

    @property
    def stamp(self) -> str:
        return self.root + "/.extracted"

    def digests(self) -> dict[str, str]:
        paths = (os.path.join(here, name) for here, _, names in os.walk(self.root) for name in names)
        return {p: hashlib.sha1(Path(p).read_bytes()).hexdigest() for p in paths if p != self.stamp}

    def save(self) -> None:
        os.makedirs(self.build, exist_ok=True)
        files = {path: [digest, os.stat(path).st_mtime_ns] for path, digest in self.digests().items()}
        when = os.stat(self.stamp).st_mtime_ns if os.path.exists(self.stamp) else None
        Path(self.keep).write_text(json.dumps({"files": files, "stamp": when}), encoding="utf-8")

    def restore(self) -> None:
        saved = json.loads(Path(self.keep).read_text(encoding="utf-8"))
        old, now = saved["files"], self.digests()
        same = {path for path, digest in now.items() if path in old and old[path][0] == digest}
        for path in same:
            os.utime(path, ns=(old[path][1], old[path][1]))
        moved = (set(now) | set(old)) - same
        if saved["stamp"] is not None and not any(path.startswith(self.root + "/include/") for path in moved):
            os.utime(self.stamp, ns=(saved["stamp"], saved["stamp"]))
        self._date_orphans(set(old) - set(now))
        os.remove(self.keep)

    def _date_orphans(self, gone: set[str]) -> None:
        if not gone:
            return
        for target, named in parse_rules(rules_text(self.build)).items():
            if gone.intersection(named) and os.path.exists(target):
                os.utime(target, ns=(LONG_AGO, LONG_AGO))


def keep_dates(asm_root: str, build: str, mode: str, version: str) -> None:
    """`save` records the dates before the extraction and `restore` puts them back after it."""
    extraction = Extraction(f"{asm_root}/{version}", build, f"{build}/.extract-dates-{version}.json")
    if mode == "save":
        extraction.save()
    else:
        extraction.restore()
