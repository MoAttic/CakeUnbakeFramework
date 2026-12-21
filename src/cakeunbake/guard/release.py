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
- release.install-manifest: a tree with packs has an install-manifest that sets `pack_schema_version`, and the game
  sources read it.
- release.pack-edition: each pack under `packs/` has a manifest with an `edition` key.
- release.user-bucket: the install manifest names the `user_bucket` and no script removes it.
- release.legacy-fallback: no source or packaging text about packs holds a legacy, fallback or compat path.
- release.hotkey: no source binds the F1 key or the L1 plus R1 pair as a host hotkey.
- release.ui-leak: no user facing string names an internal toolkit (Shimmy, CakeUnbake, TestBench, ButlerMaster).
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

INSTALL_MANIFESTS = ("install-manifest.json", "install-manifest.toml", "install-manifest.yml")
PACK_MANIFESTS = ("pack.toml", "pack.json", "manifest.toml", "manifest.json")
SCHEMA_KEY = re.compile(r"[\"']?pack_schema_version[\"']?\s*[:=]\s*\d+")
BUCKET_KEY = re.compile(r"[\"']?user_bucket[\"']?\s*[:=]\s*[\"']?\S")
EDITION_KEY = re.compile(r"^\s*[\"']?edition[\"']?\s*[:=]\s*[\"']?\w", re.M)
DESTROYS_USER = re.compile(
    r"(?:rm\s+-\w*[rf]\w*|remove_all|rmtree|REMOVE_RECURSE|RemoveDir|Remove-Item)[^\n]*user", re.I
)
LEGACY = re.compile(r"\b(?:legacy|fallback|compat|compatibility|deprecated)\b", re.I)
BANNED_HOTKEY = re.compile(
    r"\b(?:SDLK_F1|SDL_SCANCODE_F1|GLFW_KEY_F1|VK_F1|KEY_F1|XK_F1)\b|\"F1\"|\bL1\s*(?:\+|&|and)\s*R1\b"
)
STRING_LITERAL = re.compile(r'"((?:\\.|[^"\\\n])*)"')
PATH_LIKE = re.compile(r"[\w./-]*[_/.\-][\w./-]*")
INTERNAL_NAMES = re.compile(r"shimmy|cakeunbake|testbench|butlermaster", re.I)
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
    findings.extend(pack_findings(root, files, texts, packaging))
    findings.extend(ui_findings(texts))
    return findings


def _line(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _manifests(root: Path) -> list[Path]:
    return [p for folder in (root, root / "packaging") for name in INSTALL_MANIFESTS if (p := folder / name).is_file()]


def pack_findings(root: Path, files: list[Path], texts: dict[str, str], packaging: str) -> list[Finding]:
    """The packs rules. They apply to a tree that has a `packs/` folder, an install manifest or a pack schema.

    - release.install-manifest: an install manifest with `pack_schema_version`, read by the game sources.
    - release.pack-edition: every pack under `packs/` has a manifest with an `edition` key.
    - release.user-bucket: the install manifest names the `user_bucket`, and nothing deletes it.
    - release.legacy-fallback: no source or packaging line about packs falls back to an older layout.
    """
    manifests = _manifests(root)
    sources = "\n".join(texts.values())
    packs = root / "packs"
    if not (packs.is_dir() or manifests or "pack_schema_version" in sources + packaging):
        return []
    out: list[Finding] = []
    manifest_text = "\n".join(p.read_text(errors="replace") for p in manifests)
    if not manifests:
        out.append(Finding("release.install-manifest", "packaging", "no install-manifest file"))
    elif not SCHEMA_KEY.search(manifest_text):
        out.append(Finding("release.install-manifest", "install-manifest", "pack_schema_version is not set"))
    if "pack_schema_version" not in sources:
        out.append(Finding("release.install-manifest", "src", "no source reads pack_schema_version"))
    if manifests and not BUCKET_KEY.search(manifest_text):
        out.append(Finding("release.user-bucket", "install-manifest", "the manifest does not name the user_bucket"))
    for rel, text in (*texts.items(), ("packaging", packaging)):
        for match in DESTROYS_USER.finditer(text):
            out.append(
                Finding(
                    "release.user-bucket", f"{rel}:{_line(text, match.start())}", "the user bucket is never removed"
                )
            )
    if packs.is_dir():
        for folder in sorted(p for p in packs.iterdir() if p.is_dir()):
            found = [folder / n for n in PACK_MANIFESTS if (folder / n).is_file()]
            if not found:
                out.append(Finding("release.pack-edition", f"packs/{folder.name}", "the pack has no manifest"))
            elif not any(EDITION_KEY.search(p.read_text(errors="replace")) for p in found):
                out.append(Finding("release.pack-edition", f"packs/{folder.name}", "the manifest has no edition key"))
    for rel, text in (*texts.items(), ("packaging", packaging)):
        if not re.search(r"\bpacks?\b|\bedition\b|pack_schema_version", text, re.I):
            continue
        for match in LEGACY.finditer(text):
            out.append(
                Finding(
                    "release.legacy-fallback",
                    f"{rel}:{_line(text, match.start())}",
                    f"{match.group(0)} is a legacy path, a pack has one format and no fallback",
                )
            )
    return out


def ui_findings(texts: dict[str, str]) -> list[Finding]:
    """`release.hotkey`: no F1 or L1 plus R1 host hotkey. `release.ui-leak`: no toolkit name in a user string."""
    out: list[Finding] = []
    for rel, text in texts.items():
        for match in BANNED_HOTKEY.finditer(text):
            out.append(
                Finding(
                    "release.hotkey", f"{rel}:{_line(text, match.start())}", f"{match.group(0)} is a banned host hotkey"
                )
            )
        for match in STRING_LITERAL.finditer(text):
            literal = match.group(1)
            line_start = text.rfind("\n", 0, match.start()) + 1
            if text[line_start : match.start()].lstrip().startswith("#"):
                continue
            if PATH_LIKE.fullmatch(literal):
                continue
            name = INTERNAL_NAMES.search(literal)
            if name:
                out.append(
                    Finding(
                        "release.ui-leak",
                        f"{rel}:{_line(text, match.start())}",
                        f"the internal name {name.group(0)} is in a user facing string",
                    )
                )
    return out
