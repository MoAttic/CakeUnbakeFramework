"""Repository hygiene: what a tree and its commits may never hold.

Rules, each with a finding id:

- hygiene.rom: no ROM, disc image or dump is tracked, by file name or by the magic bytes at the top of the file.
- hygiene.game-binary: no executable, library or object file is tracked, and no binary file over 1 MiB.
- hygiene.private-host: no private host name, private address or absolute host path in a text file.
- hygiene.banned-word: one banned word is never written in any tracked text file.
- hygiene.internal-ruling: the word for an internal decision, in any case, is never followed by digits in a tracked
  text file or in a commit message. No waiver exists, and no configuration turns the rule off.
- hygiene.ai-trailer: no commit carries an AI attribution trailer.
- hygiene.commit-format: each commit is one `type(scope): subject` line of at most 100 characters, with no body.
- hygiene.stray-language: a C or C++ port or library repository holds no Python, JavaScript, Ruby, Perl, Lua, PHP,
  PowerShell or batch file. Shell and CMake stay.

Commits are read from `origin/main..HEAD`, else `main..HEAD`, else the last commit alone.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from cakeunbake.guard.cache import Finding

ROM_SUFFIXES = frozenset(
    {
        ".z64", ".n64", ".v64", ".iso", ".bin", ".cue", ".chd", ".nes", ".sfc", ".smc", ".gba", ".gbc", ".gb",
        ".nds", ".3ds", ".cia", ".xci", ".nsp", ".wbfs", ".gcm", ".rvz", ".cso", ".ecm", ".mdf", ".nrg",
    }
)  # fmt: skip
BINARY_SUFFIXES = frozenset(
    {".exe", ".dll", ".so", ".dylib", ".apk", ".elf", ".o", ".obj", ".a", ".lib", ".sym", ".lnk", ".zip", ".7z", ".gz"}
)
TEXT_BINARY_EXCEPTIONS = frozenset({"COPYING.LIB"})
SCRIPT_SUFFIXES = frozenset({".py", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".lua", ".php", ".ps1", ".bat", ".cmd"})
SOURCE_SUFFIXES = frozenset({".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx"})
N64_MAGIC = frozenset({bytes.fromhex("80371240"), bytes.fromhex("37804012"), bytes.fromhex("40123780")})
OTHER_MAGIC = (b"NES\x1a", b"\x7fELF", b"MZ")
LARGE_BINARY = 1024 * 1024
SNIFF = 0x8006

PRIVATE_HOST = re.compile(
    r"\b[\w-]+[.](?:internal|lan|home[.]arpa|corp)(?![\w-])"
    r"|\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b"
    r"|\b192\.168\.\d{1,3}\.\d{1,3}\b"
    r"|\b172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}\b"
)
_ROOTS = "|".join(("home", "mnt", "Users", "opt", "srv"))
HOST_PATH = re.compile(rf"(?:^|[^A-Za-z0-9_.-])/(?:{_ROOTS})/")
_AI_PARTS = (("cla", "ude"), ("cod", "ex"), ("copi", "lot"), ("gem", "ini"), ("anthro", "pic"), ("open", "ai"))
_AI = "|".join("".join(p) for p in _AI_PARTS)
AI_TRAILER = re.compile(rf"^(?:co-authored-by:.*(?:{_AI})|generated (?:with|by)\b.*)", re.I | re.M)
BANNED_WORD = re.compile(r"\b" + "".join(("exca", "vat")) + r"\w*", re.I)
INTERNAL_RULING = re.compile("ruling" + r"[\s#:.-]{0,3}\d+", re.I)
RULING_MESSAGE = "an internal ruling number is never written, state the rule in words"
COMMIT_FORMAT = re.compile(r"^[a-z]+\([^\s()]+\)!?: \S.*$")
COMMIT_MAX = 100


def git(root: Path, *args: str) -> str | None:
    """The output of a git command in a tree, or None when git fails or the tree is no repository."""
    try:
        command = ["git", "-c", f"safe.directory={root.resolve()}", "-C", str(root), *args]
        done = subprocess.run(command, capture_output=True, check=False, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.decode(errors="replace") if done.returncode == 0 else None


def is_repository(root: Path) -> bool:
    """True when `root` is the top folder of a git repository, not a folder inside one."""
    top = git(root, "rev-parse", "--show-toplevel")
    return top is not None and Path(top.strip()).resolve() == root.resolve()


def tracked_files(root: Path) -> list[Path]:
    """The files git tracks, or every file outside `.git` when the tree is no repository."""
    listed = git(root, "ls-files", "-z", "--cached") if is_repository(root) else None
    if listed is not None:
        return [root / p for p in listed.split("\0") if p and (root / p).is_file()]
    return sorted(p for p in root.rglob("*") if p.is_file() and ".git" not in p.relative_to(root).parts)


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _head(path: Path) -> bytes:
    with path.open("rb") as handle:
        return handle.read(SNIFF)


def file_findings(root: Path, files: list[Path]) -> list[Finding]:
    """The rom, binary and private host rules over a list of files."""
    out: list[Finding] = []
    for path in files:
        rel = _rel(root, path)
        suffix = path.suffix.lower()
        head = _head(path)
        size = path.stat().st_size
        binary = b"\0" in head
        if suffix in ROM_SUFFIXES:
            out.append(Finding("hygiene.rom", rel, "a ROM, a disc image or a dump is never tracked"))
        elif (
            head[:4] in N64_MAGIC
            or head.startswith(b"NES\x1a")
            or (len(head) >= SNIFF and head[0x8001:0x8006] == b"CD001")
        ):
            out.append(Finding("hygiene.rom", rel, "the first bytes are a game image, not source"))
        elif (suffix in BINARY_SUFFIXES and (binary or path.name.upper() not in TEXT_BINARY_EXCEPTIONS)) or (
            binary and head.startswith(OTHER_MAGIC[1:])
        ):
            out.append(Finding("hygiene.game-binary", rel, "an executable, a library or an archive is never tracked"))
        elif binary and size > LARGE_BINARY:
            out.append(Finding("hygiene.game-binary", rel, f"a binary of {size} bytes is over the 1 MiB bound"))
        if binary or size > LARGE_BINARY:
            continue
        text = path.read_text(errors="replace")
        for pattern, what in ((PRIVATE_HOST, "a private host name or address"), (HOST_PATH, "an absolute host path")):
            hit = pattern.search(text)
            if hit and not _self_description(rel):
                line = text.count("\n", 0, hit.start()) + 1
                out.append(Finding("hygiene.private-host", f"{rel}:{line}", f"{what} is tracked"))
        ruling = INTERNAL_RULING.search(text)
        if ruling:
            line = text.count("\n", 0, ruling.start()) + 1
            out.append(Finding("hygiene.internal-ruling", f"{rel}:{line}", RULING_MESSAGE))
        word = BANNED_WORD.search(text)
        if word:
            line = text.count("\n", 0, word.start()) + 1
            out.append(Finding("hygiene.banned-word", f"{rel}:{line}", "the word is never written, name the action"))
    return out


def _self_description(rel: str) -> bool:
    """The guard source and the hygiene script name the patterns they refuse, so they are not read for them."""
    return rel in ("bin/hygiene", "src/cakeunbake/guard/hygiene.py")


def script_findings(root: Path, files: list[Path]) -> list[Finding]:
    """`hygiene.stray-language`: scripting language files in a C or C++ port or library repository."""
    return [
        Finding(
            "hygiene.stray-language",
            _rel(root, p),
            f"a {p.suffix} file has no place in a C or C++ port or library repository",
        )
        for p in files
        if p.suffix.lower() in SCRIPT_SUFFIXES
    ]


def has_c_family(files: list[Path]) -> bool:
    return any(p.suffix.lower() in SOURCE_SUFFIXES for p in files)


def commit_range(root: Path) -> list[str]:
    """The git arguments that list the commits to read."""
    for base in ("origin/main", "main"):
        if git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}") is not None:
            return [f"{base}..HEAD"]
    return ["-n", "1", "HEAD"]


def message_findings(sha: str, message: str) -> list[Finding]:
    """The commit rules over one commit message."""
    out: list[Finding] = []
    lines = message.strip("\n").splitlines()
    subject = lines[0] if lines else ""
    short = sha[:10]
    if not COMMIT_FORMAT.match(subject) or len(subject) > COMMIT_MAX:
        out.append(Finding("hygiene.commit-format", short, f"not type(scope): subject within {COMMIT_MAX} characters"))
    if any(line.strip() for line in lines[1:]):
        out.append(Finding("hygiene.commit-format", short, "a commit is one subject line with no body"))
    if INTERNAL_RULING.search(message):
        out.append(Finding("hygiene.internal-ruling", short, RULING_MESSAGE))
    if AI_TRAILER.search(message):
        out.append(Finding("hygiene.ai-trailer", short, "an AI attribution trailer is never written"))
    return out


def commit_findings(root: Path) -> list[Finding]:
    """The commit rules over every commit in the range. A tree with no repository has none to read."""
    if not is_repository(root):
        return []
    listed = git(root, "rev-list", "--no-merges", *commit_range(root))
    if listed is None:
        return []
    out: list[Finding] = []
    for sha in listed.split():
        message = git(root, "show", "-s", "--format=%B", sha)
        out += message_findings(sha, message or "")
    return out


def check(root: Path, port: bool = False) -> list[Finding]:
    """Check a tree and its commits.

    @param root the repository folder
    @param port true for a C or C++ port or library repository, which also refuses scripting language files
    @return one finding per broken rule, empty when every rule holds
    """
    files = tracked_files(root)
    findings = file_findings(root, files)
    if port:
        findings += script_findings(root, files)
    findings += commit_findings(root)
    return findings
