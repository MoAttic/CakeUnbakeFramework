"""The spec command: Markdown pages from the docblocks of the game code, ready for one way GitHub Wiki mirroring.

Every C or C++ unit outside `lib/` gives one page. Each function definition on it shows its signature, its intent
summary, its `@param` and `@return` tags and its `@note` quirks, read by the same parser the `style.javadoc` rule
uses. `Home.md` lists the pages and `_Sidebar.md` links them, so the folder mirrors to a wiki as it stands.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from cakeunbake.guard.lint import PARAM_TAG, doc_parts, docblock, is_library_path, tracked_sources
from cakeunbake.guard.source import definitions, language, strip
from cakeunbake.project import Project

SKIPPED_DIRS = frozenset({"lib", "sdk", "Sdk"})
SOURCE_DIRS = ("src", "Source")


@dataclass
class Entry:
    name: str
    line: int
    signature: str
    summary: str = ""
    params: list[tuple[str, str]] = field(default_factory=list)
    returns: str = ""
    notes: list[str] = field(default_factory=list)


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def entries(text: str) -> list[Entry]:
    """One entry per function definition of a source text, with whatever its docblock says."""
    out: list[Entry] = []
    for d in definitions(strip(text)):
        if not d.body:
            continue
        head = _flat(d.header_text)
        entry = Entry(d.name, d.line, f"{head}{'' if head.endswith('*') else ' '}{d.name}({_flat(d.params)})")
        body = docblock(text, d.start)
        if body is not None:
            summary, tags = doc_parts(body)
            entry.summary = _flat(summary)
            for tag in tags:
                if m := PARAM_TAG.match(tag):
                    entry.params.append((m.group(1), _flat(m.group(2))))
                elif m := re.match(r"@returns?\b\s*(.*)$", tag, re.S):
                    entry.returns = _flat(m.group(1))
                elif m := re.match(r"@note\b\s*(.*)$", tag, re.S):
                    entry.notes.append(_flat(m.group(1)))
        out.append(entry)
    return out


def slug(rel: str) -> str:
    """The wiki page name of a unit: its path with every separator and dot a dash."""
    return re.sub(r"[^A-Za-z0-9]+", "-", rel).strip("-")


def page(rel: str, found: list[Entry]) -> str:
    lines = [f"# {rel}", ""]
    for e in found:
        lines += [f"## {e.name}", "", "```c", f"{e.signature};", "```", ""]
        lines += [e.summary or "No docblock yet.", ""]
        if e.params:
            lines += ["Parameters:", ""] + [f"- `{n}`: {d}" for n, d in e.params] + [""]
        if e.returns:
            lines += [f"Returns: {e.returns}", ""]
        for note in e.notes:
            lines += [f"Note: {note}", ""]
    return "\n".join(lines).rstrip() + "\n"


def project_sources(project: Project) -> list[Path]:
    """The units a `cakeunbake.toml` project names, minus its `lib/` code."""
    return [p for p in tracked_sources(project) if not is_library_path(project, p)]


def standalone_sources(root: Path, source: Path | None = None) -> list[Path]:
    """The units of a decomp with no `cakeunbake.toml`: `source`, else `src/` or `Source/` under `root`.

    Any folder named `lib`, `sdk` or `Sdk` is skipped, which also covers `src/sdk/`.
    """
    base = source if source is not None else next((root / d for d in SOURCE_DIRS if (root / d).is_dir()), None)
    if base is None or not base.is_dir():
        return []
    return [
        p
        for p in sorted(base.rglob("*"))
        if p.is_file() and language(p.name) and not SKIPPED_DIRS & set(p.relative_to(base).parts[:-1])
    ]


def write_spec(project: Project, out: Path) -> list[str]:
    """Write the pages of a `cakeunbake.toml` project into `out`."""
    return write_pages(project.root, project_sources(project), out)


def write_pages(root: Path, sources: list[Path], out: Path) -> list[str]:
    """Write the pages, `Home.md` and `_Sidebar.md` into `out`. Returns one report line per page."""
    out.mkdir(parents=True, exist_ok=True)
    pages: list[tuple[str, str, list[Entry]]] = []
    for path in sources:
        rel = os.path.relpath(path, root)
        found = entries(path.read_text(encoding="utf-8", errors="replace"))
        if found:
            pages.append((slug(rel), rel, found))
    for name, rel, found in pages:
        (out / f"{name}.md").write_text(page(rel, found), encoding="utf-8")
    home = ["# Code Specification", "", "Generated from the docblocks of the game code. Do not edit by hand.", ""]
    home += [f"- [{rel}]({name}): {len(found)} functions" for name, rel, found in pages]
    (out / "Home.md").write_text("\n".join(home) + "\n", encoding="utf-8")
    side = ["- [Home](Home)"] + [f"- [{rel}]({name})" for name, rel, _ in pages]
    (out / "_Sidebar.md").write_text("\n".join(side) + "\n", encoding="utf-8")
    return [f"spec: {rel}: {len(found)} functions" for _, rel, found in pages] + [f"spec: {len(pages)} pages in {out}"]
