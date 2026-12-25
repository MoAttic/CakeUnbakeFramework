"""The stamp sweep: drop every output made from other bytes than its inputs now hold.

A date can lie: a tree copied, rebased or fast-forwarded gives a stamp that is newer than the inputs it was made
from. The sweep runs before make reads a directory of the build: make keeps the listing it first read, so a stamp
removed later would still look present.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

from cakeunbake_n64.deps import LONG_AGO, parse_rules, rules_text

FOLD = 2_000_000
"""A record log above this size is folded by a full walk."""
TRUSTED_SECONDS = 600
STAMP = ".i.ok"


class _Digests:
    """File digests, remembered by date, change time and size so an untouched file is never read twice."""

    def __init__(self) -> None:
        self.seen: dict[str, str] = {}
        self.known: dict[str, list[Any]] = {}

    @staticmethod
    def fingerprint(path: str) -> list[int]:
        try:
            info = os.stat(path)
        except OSError:
            return [0, 0, -1]
        return [info.st_mtime_ns, info.st_ctime_ns, info.st_size]

    def digest(self, path: str) -> str:
        if path not in self.seen:
            fp, old = self.fingerprint(path), self.known.get(path)
            if old and old[:3] == fp:
                self.seen[path] = old[3]
            else:
                try:
                    self.seen[path] = hashlib.sha1(Path(path).read_bytes()).hexdigest()
                except OSError:
                    self.seen[path] = "-"
            self.known[path] = [*fp, self.seen[path]]
        return self.seen[path]

    def key(self, paths: list[str]) -> str:
        """One digest over the digests of these files."""
        return hashlib.sha1(" ".join(self.digest(p) for p in paths).encode()).hexdigest()


def _dependencies(stamp: str) -> list[str] | None:
    """The files the preprocess of a stamp read, from the `.d` beside it, or None without one."""
    try:
        text = Path(stamp.removesuffix(STAMP) + ".d").read_text(encoding="utf-8")
    except OSError:
        return None
    lines = (line.partition(": ") for line in text.replace("\\\n", " ").splitlines())
    return [name for _, colon, named in lines if colon for name in named.split()]


def _stamp_key(stamp: str, digests: _Digests) -> str | None:
    deps = _dependencies(stamp)
    return None if deps is None else digests.key(deps)


def _save_json(path: str, doc: Any) -> None:
    tmp = f"{path}.{os.getpid()}"
    Path(tmp).write_text(json.dumps(doc), encoding="utf-8")
    os.replace(tmp, path)


def _load_json(path: str) -> dict[str, Any]:
    """A cache file of the sweep, or nothing when it is absent or was cut short: a full walk rebuilds it."""
    try:
        found: dict[str, Any] = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found


def record(build: str, path: str, extracted: list[str]) -> None:
    """Append the inputs' key of a stamp (`.i.ok`) or an object to the log the next sweep folds in."""
    digests = _Digests()
    key = _stamp_key(path, digests) if path.endswith(STAMP) else digests.key(sorted(set(extracted)))
    if key is None:
        return
    line = (json.dumps([path, os.stat(path).st_mtime_ns, key]) + "\n").encode()
    os.makedirs(build, exist_ok=True)
    fd = os.open(build + "/.inputs.log", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)


class _Sweep:
    """One sweep of a build folder.

    The hashes seen at the last sweep are kept beside each output's date. A stamp whose date did not move but whose
    inputs' bytes did was made from other bytes: it is dated long ago (make skips a missing stamp when the object is
    newer than the source), so make makes it again, and an object is removed. An output rebuilt since records the bytes
    it now has.
    """

    def __init__(self, build: str, versions: list[str]) -> None:
        self.build = build
        self.versions = set(versions)
        rules = rules_text(build)
        self.asm = parse_rules(rules)
        self.signature = [sorted(self.versions), hashlib.sha1(rules.encode()).hexdigest()]
        self.state_path = build + "/.inputs.json"
        self.cache_path = build + "/.dep-stat.json"
        self.log_path = build + "/.inputs.log"
        self.digests = _Digests()
        self.cache = _load_json(self.cache_path)
        self.state: dict[str, list[Any]] = {}
        self.visited: dict[str, int] = {}
        self.removed = 0

    def extracted(self, obj: str) -> list[str]:
        """The files an object assembles. An object outside a version folder is named with one in the rules."""
        parts = obj.split("/")
        twin = obj if parts[1] in self.versions else "/".join(parts[:1] + parts[2:])
        return self.asm.get(twin, [])

    def _unchanged(self) -> bool:
        """No output's key can have changed: every input and output is as the last sweep saw it."""
        cache = self.cache
        if cache.get("sig") != self.signature or time.time() - cache.get("at", 0) >= TRUSTED_SECONDS:
            return False
        if "outs" not in cache:
            return False
        if not all(self.digests.fingerprint(p) == v[:3] for p, v in cache.get("files", {}).items()):
            return False
        return all(os.path.exists(p) and os.stat(p).st_mtime_ns == when for p, when in cache["outs"].items())

    def fold_log(self) -> bool:
        """Take in only the outputs recorded since the last sweep. False when a full walk is needed."""
        if not self._unchanged():
            return False
        self.digests.known.update(self.cache["files"])
        size = os.stat(self.log_path).st_size if os.path.exists(self.log_path) else 0
        if size > FOLD:
            return False
        done = self.cache.get("log", 0) if self.cache.get("log", 0) <= size else 0
        if size <= done:
            return True
        with open(self.log_path, "rb") as handle:
            handle.seek(done)
            data = handle.read(size - done)
        data = data[: data.rfind(b"\n") + 1]  # a record being appended is read at the next sweep
        fresh = {name: when for name, when, _ in self._records(data.decode(errors="replace").splitlines())}
        if not all(os.path.exists(n) and os.stat(n).st_mtime_ns == w for n, w in fresh.items()):
            return False
        for name in fresh:
            inputs = (_dependencies(name) or []) if name.endswith(STAMP) else self.extracted(name)
            for path in inputs:
                self.digests.digest(path)
        self.cache["outs"].update(fresh)
        self._save_cache(self.digests.known, done + len(data), self.cache["outs"], self.cache["at"])
        return True

    @staticmethod
    def _records(lines: list[str]) -> list[tuple[str, int, str]]:
        found = []
        for line in lines:
            try:
                name, when, key = json.loads(line)
            except (ValueError, TypeError):
                continue
            found.append((name, when, key))
        return found

    def _save_cache(self, files: dict[str, list[Any]], log: int, outs: dict[str, int], at: float) -> None:
        _save_json(self.cache_path, {"sig": self.signature, "files": files, "log": log, "outs": outs, "at": at})

    def _replay(self, path: str) -> None:
        if os.path.exists(path):
            with open(path, encoding="utf-8") as handle:
                for name, when, key in self._records(handle.readlines()):
                    self.state[name] = [when, key]

    def check(self, path: str, key: str | None) -> None:
        if key is None:
            return
        try:
            when = os.stat(path).st_mtime_ns
        except OSError:
            self.state.pop(path, None)
            return
        self.visited[path] = when
        old = self.state.get(path)
        if old and old[0] == when and old[1] != key:
            if path.endswith(".o"):
                os.unlink(path)
            else:
                os.utime(path, ns=(LONG_AGO, LONG_AGO))
            self.state.pop(path, None)
            self.removed += 1
        else:
            self.state[path] = [when, key]

    def walk(self) -> None:
        self.digests.known.clear()
        self.digests.known.update(self.cache.get("files", {}) if self.cache.get("sig") == self.signature else {})
        pending = f"{self.log_path}.{os.getpid()}"
        if os.path.exists(self.log_path):
            os.replace(self.log_path, pending)
        self.state = _load_json(self.state_path)
        self._replay(self.log_path)
        self._replay(pending)
        for here, _, names in os.walk(self.build):
            for name in names:
                if name.endswith(STAMP):
                    stamp = os.path.join(here, name)
                    self.check(stamp, _stamp_key(stamp, self.digests))
                    obj = stamp.removesuffix(STAMP) + ".o"
                    self.check(obj, self.digests.key(sorted(set(self.extracted(obj)))))
        os.makedirs(self.build, exist_ok=True)
        _save_json(self.state_path, self.state)
        files = {p: self.digests.known[p] for p in self.digests.seen}
        self._save_cache(files, 0, self.visited, time.time())
        if os.path.exists(pending):
            os.unlink(pending)


def stamp_sweep(build: str, versions: list[str]) -> int:
    """Sweep a build folder. Returns the count of outputs dropped.

    For each `.i.ok` stamp it hashes the inputs the preprocess read (the source and every header in its `.d`); for
    each object it hashes the extracted files the object assembles (the assembly deps).
    """
    sweep = _Sweep(build, versions)
    if not sweep.fold_log():
        sweep.walk()
    return sweep.removed
