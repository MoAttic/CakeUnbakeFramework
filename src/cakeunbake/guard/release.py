"""Release standard: every game ships an Installer and a Portable release, and its first run extracts through Shimmy.

Rules, each with a finding id:

- release.installer: the release workflows publish the Installer files, an exe, a run and an apk.
- release.portable: they also publish the Portable archives, a Windows zip and a Linux tar.gz.
- release.checksums: SHA256SUMS covers every published file.
- release.scan: a YARA-X scan runs over the release files.
- release.attest: build provenance attestations cover the release files.
- release.marker: the packaging writes portable.txt beside the game, through ShimmyPortableArchive or by hand.
- release.first-run: the game calls `shimmy_firstrun_ensure`, and no source keeps its own staging folder names.
- release.markdown: a Markdown file keeps under 150 lines and 8 KiB, the README under 80 lines and 4 KiB with no
  pipe table, and no file holds a middle dot.
"""

from __future__ import annotations

import re
from pathlib import Path

from cakeunbake.guard.cache import Finding

WORKFLOW_DIR = ".github/workflows"
FIRST_RUN_CALL = "shimmy_firstrun_ensure"
HAND_ROLLED = (".extracting", ".previous-")
SOURCE_SUFFIXES = frozenset({".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp"})
MARKER_FILES = frozenset({".cmake", ".txt", ".sh", ".yml"})
MD_LINES = 150
MD_BYTES = 8 * 1024
README_LINES = 80
README_BYTES = 4 * 1024
MIDDLE_DOT = "\u00b7"

INSTALLER_FILES = (("installer.exe", "an exe"), ("installer.run", "a run"), ("installer.apk", "an apk"))
PORTABLE_FILES = (("portable.zip", "a Windows zip"), ("portable.tar.gz", "a Linux tar.gz"))


def _walk(root: Path) -> list[Path]:
    """The files of a tree, skipping hidden folders, build folders and virtual environments."""
    found: list[Path] = []
    for path in sorted(root.rglob("*")):
        parts = path.relative_to(root).parts
        if any(p.startswith((".", "build")) or p in ("node_modules", "__pycache__") for p in parts[:-1]):
            continue
        if path.is_file() and not parts[-1].startswith(".git"):
            found.append(path)
    return found


def _workflow_text(root: Path) -> str:
    folder = root / WORKFLOW_DIR
    if not folder.is_dir():
        return ""
    return "\n".join(p.read_text(errors="replace") for p in sorted(folder.glob("*.yml")))


def _markdown_findings(root: Path, files: list[Path]) -> list[Finding]:
    out: list[Finding] = []
    for path in files:
        if path.suffix != ".md":
            continue
        rel = path.relative_to(root).as_posix()
        data = path.read_bytes()
        text = data.decode(errors="replace")
        readme = rel == "README.md"
        max_lines, max_bytes = (README_LINES, README_BYTES) if readme else (MD_LINES, MD_BYTES)
        lines = len(text.splitlines())
        if lines > max_lines:
            out.append(Finding("release.markdown", rel, f"{lines} lines, the bound is {max_lines}"))
        if len(data) > max_bytes:
            out.append(Finding("release.markdown", rel, f"{len(data)} bytes, the bound is {max_bytes}"))
        if readme and re.search(r"^\s*\|", text, re.M):
            out.append(Finding("release.markdown", rel, "the README holds a pipe table"))
        if MIDDLE_DOT in text:
            out.append(Finding("release.markdown", rel, "a middle dot is never written"))
    return out


def check(root: Path) -> list[Finding]:
    """Check a project against the release standard.

    @param root the project folder
    @return one finding per broken rule, empty when every rule holds
    """
    findings: list[Finding] = []
    files = _walk(root)
    flows = _workflow_text(root)
    lowered = flows.lower()
    if not flows:
        findings.append(Finding("release.installer", WORKFLOW_DIR, "no release workflow found"))

    def need(ok: bool, rule: str, message: str) -> None:
        if not ok:
            findings.append(Finding(rule, WORKFLOW_DIR, message))

    for suffix, label in INSTALLER_FILES:
        need(suffix in lowered, "release.installer", f"publish the Installer file, {label} ending in {suffix}")
    for suffix, label in PORTABLE_FILES:
        need(suffix in lowered, "release.portable", f"publish the Portable archive, {label} ending in {suffix}")
    need("sha256sums" in lowered, "release.checksums", "publish SHA256SUMS for every release file")
    need(
        re.search(r"yara-x|\byr\s+scan|release scan", lowered) is not None, "release.scan", "scan the files with YARA-X"
    )
    need("attest-build-provenance" in lowered, "release.attest", "attest the build provenance of every file")

    packaging = "\n".join(
        p.read_text(errors="replace")
        for p in files
        if p.suffix in MARKER_FILES and p.relative_to(root).parts[0] in ("packaging", "cmake", "tools")
    )
    if "portable.txt" not in packaging and "ShimmyPortableArchive" not in packaging:
        findings.append(
            Finding("release.marker", "packaging", "the Portable archive needs portable.txt beside the game")
        )

    sources = [p for p in files if p.suffix in SOURCE_SUFFIXES]
    texts = {p.relative_to(root).as_posix(): p.read_text(errors="replace") for p in sources}
    if texts and not any(FIRST_RUN_CALL in t for t in texts.values()):
        findings.append(Finding("release.first-run", "shim", f"the game must call {FIRST_RUN_CALL} before it boots"))
    for rel, text in texts.items():
        for literal in HAND_ROLLED:
            if literal in text:
                findings.append(
                    Finding("release.first-run", rel, f"hand rolled staging name {literal}, extract through Shimmy")
                )
    findings.extend(_markdown_findings(root, files))
    return findings
