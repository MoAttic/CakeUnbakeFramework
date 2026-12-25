"""The check umbrella: read what a repository is, then run every guardrail that applies to it.

Traits, read from the files:

- decomp: `cakeunbake.toml` exists. Runs lint, the phase structure and claim rules, and the
  canonical README rules.
- library: the root `CMakeLists.txt` declares a library target named after its `project()`, `include/<target>/` holds
  its public headers, and no executable target has that name. Runs quality, the scripting language rule and the wiki
  rules. The rules of a game port (release, cache, spec and the ROM anatomy pages) are named as skipped.
- port: any other `CMakeLists.txt` in the root. Runs release, quality, cache and the scripting language rule.
- decomp or port: the wiki rules, and the spec rules (fresh generated handbook, `@behavior` on every public function
  and struct).
- every repository: hygiene.

A decomp is never a library, and a library is never a port.

A guard that does not apply is named as skipped with its reason, so nothing passes by silence.
"""

from __future__ import annotations

import re
import stat
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from cakeunbake import plugin as plugins
from cakeunbake.guard import cache, hygiene, quality, readme, release, spec, wiki
from cakeunbake.guard.cache import Finding
from cakeunbake.guard.lint import lint
from cakeunbake.guard.phase import phases, structure_findings
from cakeunbake.language import is_header
from cakeunbake.project import FILE_NAME, ProjectError, load

HOOK_MARKER = "# cakeunbake pre-push hook"
CMAKE_FILE = "CMakeLists.txt"
CMAKE_COMMENT = re.compile(r"#\[(=*)\[.*?\]\1\]|#[^\n]*", re.S)
CMAKE_PROJECT = re.compile(r"\bproject\s*\(\s*\"?([\w.+-]+)", re.I)
CMAKE_TARGET = re.compile(r"\badd_(library|executable)\s*\(\s*\"?([^\s\")]+)\"?([^)]*)\)", re.I)
UNLINKED_KINDS = frozenset({"IMPORTED", "MODULE"})
"""An imported library is built elsewhere and a module is loaded at run time, so neither is what a project ships."""
NOT_A_DECOMP = f"no {FILE_NAME}, not a decomp repository"
NOT_A_PORT = f"no root {CMAKE_FILE}, not a port repository"
NEITHER = "neither a decomp nor a port repository"
LIBRARY = "a library repository, not a game port"


@dataclass(frozen=True)
class Traits:
    decomp: bool
    port: bool
    library: bool


@dataclass
class Outcome:
    name: str
    findings: list[Finding] = field(default_factory=list)
    skipped: str = ""

    def lines(self) -> list[str]:
        if self.skipped:
            return [f"{self.name}: skipped, {self.skipped}"]
        return [f.text() for f in self.findings] + [f"{self.name}: {len(self.findings)} findings"]


def detect(root: Path) -> Traits:
    """What a repository is: a decomp by its cakeunbake.toml, a library or a port by its root CMakeLists.txt."""
    decomp = (root / FILE_NAME).is_file()
    cmake = (root / CMAKE_FILE).is_file()
    library = cmake and not decomp and _is_library(root)
    return Traits(decomp=decomp, port=cmake and not library, library=library)


def _is_library(root: Path) -> bool:
    """True when the root CMake file ships its project as a library with public headers, and not as a program."""
    text = CMAKE_COMMENT.sub("", (root / CMAKE_FILE).read_text(encoding="utf-8", errors="replace"))
    project = CMAKE_PROJECT.search(text)
    if project is None:
        return False
    name = project.group(1).lower()
    kinds = {
        kind.lower()
        for kind, target, rest in CMAKE_TARGET.findall(text.replace("${PROJECT_NAME}", project.group(1)))
        if target.lower() == name and not UNLINKED_KINDS & set(rest.split())
    }
    return kinds == {"library"} and _has_public_headers(root / "include", name)


def _has_public_headers(include: Path, name: str) -> bool:
    if not include.is_dir():
        return False
    folders = [p for p in include.iterdir() if p.is_dir() and p.name.lower() == name]
    return any(p.is_file() and is_header(p.name) for folder in folders for p in folder.rglob("*"))


def _map_link(root: Path, traits: Traits) -> str:
    return load(root).map_link if traits.decomp else ""


def _spec_sources(root: Path, traits: Traits) -> list[Path]:
    """The units the handbook is built from: the project units of a decomp, else `src/` or `Source/` of a port."""
    return spec.project_sources(load(root)) if traits.decomp else spec.standalone_sources(root)


def _lint(root: Path) -> list[Finding]:
    project = load(root)
    report = lint(project, plugins.load(project.console))
    return [Finding(f.rule, f"{f.path}:{f.line}", f.message) for f in report.errors]


def _structure(root: Path) -> list[Finding]:
    project = load(root)
    recipes = sorted((root / "recipes").glob("*.toml")) if (root / "recipes").is_dir() else []
    try:
        states = phases(project, plugins.load(project.console), recipes)
    except FileNotFoundError as error:
        return [Finding("phase.state", str(error.filename or "build"), "the phase state cannot be read, build first")]
    return structure_findings(project, states)


def run(root: Path) -> list[Outcome]:
    """Every guard that applies to a repository, in a fixed order."""
    traits = detect(root)
    native = traits.port or traits.library
    not_a_port = LIBRARY if traits.library else NOT_A_PORT
    plan: list[tuple[str, bool, str, Callable[[], list[Finding]]]] = [
        ("hygiene", True, "", lambda: hygiene.check(root, port=native and not traits.decomp)),
        ("lint", traits.decomp, NOT_A_DECOMP, lambda: _lint(root)),
        ("phase", traits.decomp, NOT_A_DECOMP, lambda: _structure(root)),
        ("readme", traits.decomp, NOT_A_DECOMP, lambda: readme.check(root)),
        ("release", traits.port, not_a_port, lambda: release.check(root)),
        ("quality", native, NOT_A_PORT, lambda: quality.check(root)),
        ("cache", traits.port, not_a_port, lambda: cache.check(root)),
        (
            "wiki",
            traits.decomp or native,
            NEITHER,
            lambda: wiki.check(root, _map_link(root, traits), anatomy=not traits.library),
        ),
        (
            "spec",
            traits.decomp or traits.port,
            LIBRARY if traits.library else NEITHER,
            lambda: spec.check(
                root, _spec_sources(root, traits), overview=spec.overview_of(load(root)) if traits.decomp else None
            ),
        ),
    ]
    out: list[Outcome] = []
    for name, applies, why, guard in plan:
        out.append(Outcome(name, guard()) if applies else Outcome(name, skipped=why))
        if name == "wiki" and traits.library:
            out.append(Outcome("wiki.anatomy", skipped=LIBRARY))
    return out


def report(root: Path) -> tuple[list[str], int]:
    """The lines to print and the exit code: 1 when any guard that ran found anything."""
    traits = detect(root)
    outcomes = run(root)
    named = (("decomp", traits.decomp), ("port", traits.port), ("library", traits.library))
    lines = ["check: " + ", ".join(f"{name} {'yes' if held else 'no'}" for name, held in named)]
    for outcome in outcomes:
        lines += outcome.lines()
    total = sum(len(o.findings) for o in outcomes)
    lines.append(f"check: {total} findings")
    return lines, 1 if total else 0


def hook_text(python: str) -> str:
    """The pre-push hook: it runs `cakeunbake check` for the repository being pushed and blocks on any finding."""
    return (
        "#!/bin/sh\n"
        f"{HOOK_MARKER}\n"
        "set -e\n"
        "root=$(git rev-parse --show-toplevel)\n"
        f'exec "{python}" -m cakeunbake --project "$root" check\n'
    )


def install_hook(root: Path, python: str | None = None) -> Path:
    """Write the pre-push hook of a repository. A hook that is not ours is refused, never replaced."""
    if not hygiene.is_repository(root):
        raise ProjectError(f"{root} is not the top folder of a git repository, so there is no hook to install")
    done = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--git-path", "hooks"], capture_output=True, text=True, check=True
    )
    folder = Path(done.stdout.strip())
    folder = folder if folder.is_absolute() else root / folder
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "pre-push"
    if path.exists() and HOOK_MARKER not in path.read_text(errors="replace"):
        raise ProjectError(f"{path} is a hook this tool did not write, move it away first")
    path.write_text(hook_text(python or sys.executable))
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path
