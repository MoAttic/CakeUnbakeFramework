"""Hygiene reads a checkout owned by another user: git must be told the folder is safe."""

from __future__ import annotations

import subprocess
from pathlib import Path

from cakeunbake.guard import hygiene


def test_git_passes_safe_directory(tmp_path: Path, monkeypatch) -> None:
    seen: list[list[str]] = []

    def fake_run(command, **kwargs):
        seen.append(command)
        return subprocess.CompletedProcess(command, 0, stdout=b"ok", stderr=b"")

    monkeypatch.setattr(hygiene.subprocess, "run", fake_run)
    assert hygiene.git(tmp_path, "rev-parse", "--git-dir") == "ok"
    assert seen[0][:3] == ["git", "-c", f"safe.directory={tmp_path.resolve()}"]


def test_untrusted_owner_never_scans_venv(tmp_path: Path, monkeypatch) -> None:
    """A git that refuses unless safe.directory is set must still list tracked files, never rglob the venv."""
    (tmp_path / "a.txt").write_text("a\n")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "junk.txt").write_text("x\n")
    real = subprocess.run
    safe = f"safe.directory={tmp_path.resolve()}"

    def strict_run(command, **kwargs):
        if safe not in command:
            return subprocess.CompletedProcess(command, 128, stdout=b"", stderr=b"dubious ownership")
        return real(command, **kwargs)

    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "add", "a.txt"], check=True)
    monkeypatch.setattr(hygiene.subprocess, "run", strict_run)
    assert hygiene.tracked_files(tmp_path) == [tmp_path / "a.txt"]
