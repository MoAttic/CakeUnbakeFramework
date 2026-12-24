"""bin/hygiene allows a small PNG under docs/assets/ and refuses every other binary file."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "bin" / "hygiene"
PNG = b"\x89PNG\r\n\x1a\n"
REFUSED = "binary content is never tracked"


def run_hygiene(root: Path, name: str, content: bytes) -> subprocess.CompletedProcess[str]:
    """Run the real script over a tree that tracks one extra file. The Python check it ends with is a stub."""
    (root / "bin").mkdir()
    shutil.copy(SCRIPT, root / "bin" / "hygiene")
    (root / "README.md").write_text("# Title\n")
    (root / "pyproject.toml").write_text("[project]\n")
    stub = root / ".venv" / "bin" / "python"
    stub.parent.mkdir(parents=True)
    stub.write_text("#!/bin/sh\nexit 0\n")
    stub.chmod(0o755)
    digest = hashlib.sha256((root / "pyproject.toml").read_bytes()).hexdigest()
    (root / ".venv" / ".pyproject.sha256").write_text(f"{digest}  pyproject.toml\n")
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "README.md", "pyproject.toml", name], check=True)
    return subprocess.run(["bash", str(root / "bin" / "hygiene")], capture_output=True, text=True, check=False)


def test_a_small_png_under_docs_assets_passes(tmp_path: Path) -> None:
    done = run_hygiene(tmp_path, "docs/assets/banner.png", PNG + bytes(100))
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("docs/banner.png", PNG + bytes(100)),
        ("docs/assets/banner.dat", PNG + bytes(100)),
        ("docs/assets/fake.png", b"MZ" + bytes(100)),
        ("docs/assets/large.png", PNG + bytes(65536)),
    ],
)
def test_every_other_binary_is_refused(tmp_path: Path, name: str, content: bytes) -> None:
    done = run_hygiene(tmp_path, name, content)
    assert done.returncode == 1
    assert f"hygiene: {name}: {REFUSED}" in done.stdout
