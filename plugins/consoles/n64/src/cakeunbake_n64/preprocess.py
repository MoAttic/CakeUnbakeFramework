"""Preprocess a unit and keep the text's date while its compile key holds."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from cakeunbake_n64.sweep import record


def _same(a: str, b: str) -> bool:
    """Both files exist and hold the same bytes."""
    return os.path.isfile(a) and os.path.isfile(b) and Path(a).read_bytes() == Path(b).read_bytes()


def _compile_key(hdrkey: str, text: str, out: str) -> bool:
    """Run `hdrkey text > out`; False when the tool is missing or fails."""
    if not hdrkey or not os.access(hdrkey, os.X_OK):
        return False
    with open(out, "wb") as handle:
        return subprocess.run([hdrkey, text], stdout=handle, check=False).returncode == 0


def _key_holds(text: str, new: str, hdrkey: str) -> bool:
    """Leave the key of `new` in `<text>.key.new` and say whether `text` has the same key."""
    key = text + ".key"
    if not _compile_key(hdrkey, new, key + ".new"):
        Path(key + ".new").unlink(missing_ok=True)
        return False
    if not os.path.isfile(text):
        return False
    fresh = os.path.isfile(key) and os.stat(key).st_mtime_ns > os.stat(text).st_mtime_ns
    return (fresh or _compile_key(hdrkey, text, key)) and _same(key + ".new", key)


def _settle(text: str, hdrkey: str) -> None:
    """Put the text `<text>.new` where `text` is, the key beside it (`<text>.key`).

    When it has the compile key the old text had (a header edit that moves no code changes nothing the compiler
    sees), `text` keeps the old date, so its object stands. The bytes always reflect the current source.
    """
    new, key = text + ".new", text + ".key"
    if _same(new, text):
        os.unlink(new)
        return
    if _key_holds(text, new, hdrkey):
        dated = os.stat(text)
        os.replace(new, text)
        os.utime(text, ns=(dated.st_atime_ns, dated.st_mtime_ns))
        Path(key + ".new").unlink(missing_ok=True)
        return
    os.replace(new, text)
    if os.path.exists(key + ".new") and os.path.getsize(key + ".new"):
        os.replace(key + ".new", key)
    else:
        Path(key).unlink(missing_ok=True)
        Path(key + ".new").unlink(missing_ok=True)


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
