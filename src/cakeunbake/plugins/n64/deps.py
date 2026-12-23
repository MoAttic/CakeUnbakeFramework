"""Build bookkeeping that keeps make honest about file dates: assembly deps, kept dates, the stamp sweep, preprocess.

Make trusts file dates, and a date can lie: a tree copied, rebased or fast-forwarded gives a stamp that is newer than
the inputs it was made from. These passes run before make reads a directory of the build: make keeps the listing it
first read, so a stamp the sweep removes later would still look present.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

INCLUDE_LINE = re.compile(rb'INCLUDE_(ASM|RODATA|DATA)\(\s*"(\w+)"\s*,\s*(\w+)\s*[,)]')
FOLD = 2_000_000
LONG_AGO = 1_000_000_000


def asm_deps(asm_root: str, build: str, sources: list[str], out: str, versions: list[str]) -> int:
    """Write the make rules that tie each object to the extracted files its source names.

    The compiler's assembly for a unit holds only an `.include` line for each extracted file its INCLUDE_ASM,
    INCLUDE_RODATA and INCLUDE_DATA lines name: the assembler reads the file's content, so an edit in place (a symbol
    renamed by hand or by a tool, with the preprocessed text unchanged and the compile answered by the cache) is an
    input of the object that no other rule lists. Every source's object so depends on the files of each version that
    its lines name and that exist (a line another version does not extract adds nothing). Returns the rule count.
    """
    lines: list[str] = []
    for here, _, names in sorted(w for top in sources for w in os.walk(top)):
        for name in sorted(names):
            path = os.path.join(here, name)
            found = sorted(set(INCLUDE_LINE.findall(Path(path).read_bytes())))
            for version in versions:
                files = []
                for kind, segment, symbol in found:
                    folder = "nonmatchings" if kind == b"ASM" else "data"
                    asm = f"{asm_root}/{version}/{folder}/{segment.decode()}/{symbol.decode()}.s"
                    if os.path.exists(asm):
                        files.append(asm)
                if files:
                    lines.append(f"{build}/{version}/{path}.o: {' '.join(files)}\n")
    tmp = f"{out}.{os.getpid()}"
    Path(tmp).write_text("".join(lines), encoding="utf-8")
    os.replace(tmp, out)
    return len(lines)


def _scan(root: str, stamp: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for here, _, names in os.walk(root):
        for name in names:
            path = os.path.join(here, name)
            if path != stamp:
                found[path] = hashlib.sha1(Path(path).read_bytes()).hexdigest()
    return found


def keep_dates(asm_root: str, build: str, mode: str, version: str) -> None:
    """Give a file whose bytes are unchanged its old date back after the extraction wrote every file again.

    A changed or added file reaches exactly the objects whose lines name it (the assembly deps), so the stamp keeps
    its date unless the shared include folder of the version changed. An object that named a file the extraction no
    longer makes (the deps as make read them before the extraction) is dated long ago, so make compiles it and says
    what it lacks. `save` records the dates before the extraction and `restore` puts them back after it.
    """
    root = asm_root + "/" + version
    keep = build + "/.extract-dates-" + version + ".json"
    stamp = root + "/.extracted"
    if mode == "save":
        os.makedirs(build, exist_ok=True)
        files = {path: [digest, os.stat(path).st_mtime_ns] for path, digest in _scan(root, stamp).items()}
        when = os.stat(stamp).st_mtime_ns if os.path.exists(stamp) else None
        Path(keep).write_text(json.dumps({"files": files, "stamp": when}), encoding="utf-8")
        return
    old = json.loads(Path(keep).read_text(encoding="utf-8"))
    files_now = _scan(root, stamp)
    for path, digest in files_now.items():
        if old["files"].get(path, [None])[0] == digest:
            os.utime(path, ns=(old["files"][path][1], old["files"][path][1]))
    moved = set(files_now) ^ set(old["files"]) | {
        path for path in files_now if old["files"].get(path, [None])[0] != files_now[path]
    }
    if old["stamp"] is not None and not any(path.startswith(root + "/include/") for path in moved):
        os.utime(stamp, ns=(old["stamp"], old["stamp"]))
    gone = set(old["files"]) - set(files_now)
    deps = build + "/asm.deps"
    if gone and os.path.exists(deps):
        for line in Path(deps).read_text(encoding="utf-8").splitlines():
            target, _, named = line.partition(": ")
            if gone.intersection(named.split()) and os.path.exists(target):
                os.utime(target, ns=(LONG_AGO, LONG_AGO))
    os.remove(keep)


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


def _dependencies(dfile: str) -> list[str] | None:
    try:
        text = Path(dfile).read_text(encoding="utf-8")
    except OSError:
        return None
    names: list[str] = []
    for line in text.replace("\\\n", " ").splitlines():
        _target, colon, named = line.partition(": ")
        if colon and named.strip():
            names += named.split()
    return names


def _stamp_key(stamp: str, digests: _Digests) -> str | None:
    deps = _dependencies(stamp[: -len(".i.ok")] + ".d")
    return None if deps is None else hashlib.sha1(" ".join(digests.digest(d) for d in deps).encode()).hexdigest()


def _object_key(extracted: list[str], digests: _Digests) -> str:
    return hashlib.sha1(" ".join(digests.digest(a) for a in sorted(set(extracted))).encode()).hexdigest()


def _replay(state: dict[str, list[Any]], path: str) -> None:
    try:
        handle = open(path, encoding="utf-8")  # noqa: SIM115
    except OSError:
        return
    with handle:
        for line in handle:
            try:
                name, when, key = json.loads(line)
            except ValueError:
                continue
            state[name] = [when, key]


def _save_json(path: str, doc: Any) -> None:
    tmp = f"{path}.{os.getpid()}"
    Path(tmp).write_text(json.dumps(doc), encoding="utf-8")
    os.replace(tmp, path)


def record(build: str, path: str, extracted: list[str]) -> None:
    """Append the inputs' key of a stamp (`.i.ok`) or an object to the log the next sweep folds in."""
    digests = _Digests()
    key = _stamp_key(path, digests) if path.endswith(".i.ok") else _object_key(extracted, digests)
    if key is None:
        return
    line = (json.dumps([path, os.stat(path).st_mtime_ns, key]) + "\n").encode()
    os.makedirs(build, exist_ok=True)
    fd = os.open(build + "/.inputs.log", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)


def _moved_outputs(outs: dict[str, int]) -> bool:
    for path, when in outs.items():
        try:
            if os.stat(path).st_mtime_ns != when:
                return True
        except OSError:
            return True
    return False


def stamp_sweep(build: str, versions: list[str]) -> int:
    """Drop every output made from other bytes than its inputs now hold. Returns the count dropped.

    For each `.i.ok` stamp it hashes the inputs the preprocess read (the source and every header in its `.d`); for
    each object it hashes the extracted files the object assembles (the assembly deps). The hashes seen at the last
    sweep are kept beside the stamp's date. A stamp whose date did not move but whose inputs' bytes did was made from
    other bytes: it is dated long ago (make skips a missing stamp when the object is newer than the source), so make
    makes it again, and an object is removed. A stamp that was rebuilt since records the bytes it now has.

    No output's key can have changed while every file a key was made from still has the date, change time and size
    the last sweep saw: then only the outputs recorded since matter and the full walk is skipped.
    """
    state_path = build + "/.inputs.json"
    cache_path = build + "/.dep-stat.json"
    log_path = build + "/.inputs.log"
    digests = _Digests()
    deps_text = ""
    if os.path.exists(build + "/asm.deps"):
        deps_text = Path(build + "/asm.deps").read_text(encoding="utf-8")
    asm = {}
    for line in deps_text.splitlines():
        target, _, named = line.partition(": ")
        asm[target] = named.split()
    known_versions = set(versions)

    def twin(obj: str) -> str:
        parts = obj.split("/")
        return obj if parts[1] in known_versions else "/".join(parts[:1] + parts[2:])

    sig = [sorted(known_versions), hashlib.sha1(deps_text.encode()).hexdigest()]
    try:
        doc = json.loads(Path(cache_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    if (
        doc.get("sig") == sig
        and time.time() - doc.get("at", 0) < 600
        and "outs" in doc
        and all(digests.fingerprint(p) == v[:3] for p, v in doc.get("files", {}).items())
        and not _moved_outputs(doc["outs"])
    ):
        digests.known.update(doc["files"])
        try:
            size = os.stat(log_path).st_size
        except OSError:
            size = 0
        if size <= FOLD:
            done = doc.get("log", 0) if doc.get("log", 0) <= size else 0
            if size <= done:
                return 0
            fresh: dict[str, int] = {}
            with open(log_path, "rb") as handle:
                handle.seek(done)
                data = handle.read(size - done)
            data = data[: data.rfind(b"\n") + 1]  # a record being appended is read at the next sweep
            size = done + len(data)
            for line in data.decode(errors="replace").splitlines():
                try:
                    name, when, _ = json.loads(line)
                    fresh[name] = when
                except (ValueError, TypeError):
                    continue
            if all(os.path.exists(n) and os.stat(n).st_mtime_ns == w for n, w in fresh.items()):
                for name in fresh:
                    if name.endswith(".i.ok"):
                        for dep in _dependencies(name[: -len(".i.ok")] + ".d") or []:
                            digests.digest(dep)
                    else:
                        for dep in asm.get(twin(name), []):
                            digests.digest(dep)
                doc["outs"].update(fresh)
                _save_json(
                    cache_path, {"sig": sig, "files": digests.known, "log": size, "outs": doc["outs"], "at": doc["at"]}
                )
                return 0
    digests.known.clear()
    digests.known.update(doc.get("files", {}) if doc.get("sig") == sig else {})
    pending: str | None = f"{log_path}.{os.getpid()}"
    try:
        os.replace(log_path, str(pending))
    except OSError:
        pending = None
    state: dict[str, list[Any]] = {}
    try:
        state = json.loads(Path(state_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    _replay(state, log_path)
    if pending:
        _replay(state, pending)
    removed = 0
    visited: dict[str, int] = {}

    def check(path: str, key: str | None) -> None:
        nonlocal removed
        if key is None:
            return
        try:
            when = os.stat(path).st_mtime_ns
        except OSError:
            state.pop(path, None)
            return
        visited[path] = when
        old = state.get(path)
        if old and old[0] == when and old[1] != key:
            if path.endswith(".o"):
                os.unlink(path)
            else:
                os.utime(path, ns=(LONG_AGO, LONG_AGO))
            state.pop(path, None)
            removed += 1
        else:
            state[path] = [when, key]

    for here, _, names in os.walk(build):
        for name in names:
            if name.endswith(".i.ok"):
                stamp = os.path.join(here, name)
                check(stamp, _stamp_key(stamp, digests))
                obj = stamp[: -len(".i.ok")] + ".o"
                check(obj, _object_key(asm.get(twin(obj), []), digests))
    os.makedirs(build, exist_ok=True)
    _save_json(state_path, state)
    _save_json(
        cache_path,
        {
            "sig": sig,
            "files": {p: digests.known[p] for p in digests.seen},
            "log": 0,
            "outs": visited,
            "at": time.time(),
        },
    )
    if pending:
        os.unlink(pending)
    return removed


def _same(a: str, b: str) -> bool:
    """Both files exist and hold the same bytes."""
    try:
        return Path(a).read_bytes() == Path(b).read_bytes()
    except OSError:
        return False


def _newer(a: str, b: str) -> bool:
    """`a` exists and `b` is older or missing."""
    try:
        return not os.path.exists(b) or os.stat(a).st_mtime_ns > os.stat(b).st_mtime_ns
    except OSError:
        return False


def _remove(path: str) -> None:
    with contextlib.suppress(FileNotFoundError):
        os.unlink(path)


def _compile_key(hdrkey: str, text: str, out: str) -> bool:
    """Run `hdrkey text > out`; False when the tool is missing or fails."""
    if not hdrkey or not os.access(hdrkey, os.X_OK):
        return False
    with open(out, "wb") as handle:
        return subprocess.run([hdrkey, text], stdout=handle, check=False).returncode == 0


def _settle(i: str, hdrkey: str) -> None:
    """Put the text `i.new` where `i` is, the key beside it (`i.key`).

    When it has the compile key the old text had (a header edit that moves no code changes nothing the compiler
    sees), `i` keeps the old date, so its object stands. The bytes always reflect the current source.
    """
    new, key_file = i + ".new", i + ".key"
    if _same(new, i):
        os.unlink(new)
        return
    kept = False
    if _compile_key(hdrkey, new, key_file + ".new"):
        kept = (
            os.path.isfile(i)
            and (_newer(key_file, i) or _compile_key(hdrkey, i, key_file))
            and _same(key_file + ".new", key_file)
        )
    else:
        _remove(key_file + ".new")
    if kept:
        dated = os.stat(i)
        os.replace(new, i)
        os.utime(i, ns=(dated.st_atime_ns, dated.st_mtime_ns))
        _remove(key_file + ".new")
        return
    os.replace(new, i)
    if os.path.exists(key_file + ".new") and os.path.getsize(key_file + ".new"):
        os.replace(key_file + ".new", key_file)
    else:
        _remove(key_file)
        _remove(key_file + ".new")


def preprocess(build: str, stamp: str, flags: str, hdrkey: str, preprocessor: str, args: list[str]) -> int:
    """Preprocess a unit to the text beside its `.i.ok` stamp, keeping the text's date when its compile key holds.

    Runs `preprocessor args` and puts its output where the stamp's text is. `hdrkey` is an optional tool that prints
    the compile key of a text. Then it writes the flags beside the stamp, touches the stamp and records the stamp's
    inputs for the next sweep. Returns the preprocessor's exit code.
    """
    path = Path(stamp)
    path.parent.mkdir(parents=True, exist_ok=True)
    made = subprocess.run([preprocessor, *args], stdout=subprocess.PIPE, check=False)
    if made.returncode:
        return made.returncode
    text = stamp.removesuffix(".ok")
    Path(text + ".new").write_bytes(made.stdout)
    _settle(text, hdrkey)
    Path(stamp + ".flags").write_bytes((flags + "\n").encode(errors="surrogateescape"))
    path.touch()
    record(build, stamp, [])
    return 0
