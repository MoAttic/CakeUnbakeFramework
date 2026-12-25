"""The touched function ratchet: `cakeunbake lint --diff <ref>`.

A function a change touches may not gain a smell. The smells are every per-file lint rule (cheats, naming, style,
unit externs) and every placeholder name. The rule has no budget: a `[guard.budget]` exemption holds legacy
findings of the whole tree, and never excuses a new one in a function that a diff touches.

A function is touched when a changed line of the diff falls inside it. A function with the same name in the old
text of the file is judged by its count per rule: more than before is a failure. A function that is new, or a
file that is new, has every smell new. Smells outside any function (a struct, an extern, a file name) are judged
the same way under the scope `<file>`. The two cross file header rules are left to the repo wide lint.

`style.javadoc` is strict: a touched function must have canonical Javadoc now, whatever it lacked before.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections import Counter
from pathlib import Path

from cakeunbake.guard.cheats import TaintCache, type_names
from cakeunbake.guard.lint import FileScan, Finding, is_library_path, scan_file, tracked_sources, tree_cache
from cakeunbake.guard.source import line_of
from cakeunbake.language import is_header
from cakeunbake.plugin import ConsolePlugin
from cakeunbake.project import Project, ProjectError

FILE_SCOPE = "<file>"
STRICT = frozenset({"style.javadoc"})
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def _git(root: Path, *args: str, check: bool = True) -> str | None:
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=off", "-C", str(root), *args], capture_output=True, text=True, check=False
    )
    if proc.returncode != 0:
        if check:
            raise ProjectError(f"git {' '.join(args)}: {proc.stderr.strip() or 'failed'}")
        return None
    return proc.stdout


def changed_lines(root: Path, ref: str) -> dict[str, list[tuple[int, int]] | None]:
    """The files that differ from `ref` in the work tree, each with its changed line ranges of the new text.

    A new file, tracked or not, maps to None and counts as changed in full.
    """
    if ref.startswith("-") or _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False) is None:
        raise ProjectError(f"lint --diff: {ref} is not a commit of {root}")
    out: dict[str, list[tuple[int, int]] | None] = {}
    diff = _git(root, "diff", "--no-renames", "--unified=0", "--no-color", "--relative", ref, "--") or ""
    path: str | None = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            target = line[4:].split("\t")[0]
            path = target[2:] if target.startswith("b/") else None
            if path is not None:
                out.setdefault(path, [])
        elif path is not None and (hunk := _HUNK.match(line)):
            start, count = int(hunk.group(1)), int(hunk.group(2) or "1")
            ranges = out[path]
            assert ranges is not None
            ranges.append((start, start + 1 if count == 0 else start + count - 1))
    added = _git(root, "diff", "--no-renames", "--name-only", "--diff-filter=A", "--relative", ref, "--") or ""
    for fresh in [*added.splitlines(), *(_git(root, "ls-files", "--others", "--exclude-standard") or "").splitlines()]:
        out[fresh] = None
    return out


def _scopes(scan: FileScan) -> list[tuple[str, int, int]]:
    """Each function with a body of the file as (name, first line, last line)."""
    return [
        (d.name, line_of(scan.code, d.start), line_of(scan.code, max(d.start, d.end - 1))) for d in scan.defs if d.body
    ]


def type_homes(project: Project) -> dict[str, set[str]]:
    """Every struct, union, enum and typedef name of the tracked headers, with the headers that define it."""
    homes: dict[str, set[str]] = {}
    for path in tracked_sources(project):
        rel = os.path.relpath(path, project.root)
        if is_header(path.name) and not is_library_path(project, path):
            for name, _ in type_names(path.read_text(encoding="utf-8", errors="replace")):
                homes.setdefault(name, set()).add(rel)
    return homes


def smells(
    project: Project,
    plugin: ConsolePlugin,
    rel: str,
    text: str,
    library: bool,
    cache: TaintCache,
    homes: dict[str, set[str]] | None = None,
) -> list[tuple[str, Finding]]:
    """Every per-file smell of a file text with its scope: a function name or `<file>`."""
    scan = scan_file(project, plugin, rel, text, library, cache)
    found = list(scan.findings)
    for name, line in scan.types:
        elsewhere = sorted((homes or {}).get(name, set()) - {rel})
        if elsewhere:
            found.append(
                Finding(rel, line, "header.duplicate-type", f"{name} is also defined in {elsewhere[0]}, keep one home")
            )
    found += [Finding(rel, line, f"placeholder.{prefix}", f"{prefix} name") for prefix, line in scan.placeholders]
    spans = _scopes(scan)
    out: list[tuple[str, Finding]] = []
    for finding in found:
        scope = next((n for n, first, last in spans if first <= finding.line <= last), FILE_SCOPE)
        out.append((scope, finding))
    return out


def _spans(
    project: Project, plugin: ConsolePlugin, rel: str, text: str, library: bool, cache: TaintCache
) -> list[tuple[str, int, int]]:
    return _scopes(scan_file(project, plugin, rel, text, library, cache))


def ratchet(project: Project, plugin: ConsolePlugin, ref: str) -> list[Finding]:
    """The failures of the diff against `ref`: one per touched function and rule that gained smells."""
    changes = changed_lines(project.root, ref)
    sources = {os.path.relpath(p, project.root): p for p in tracked_sources(project)}
    homes = type_homes(project)
    cache = tree_cache(project)
    failures: list[Finding] = []
    for rel, ranges in sorted(changes.items()):
        path = sources.get(rel)
        if path is None or not path.is_file():
            continue
        library = is_library_path(project, path)
        text = path.read_text(encoding="utf-8", errors="replace")
        old_text = None if ranges is None else _git(project.root, "show", f"{ref}:./{rel}", check=False)
        new = smells(project, plugin, rel, text, library, cache, homes)
        old = (
            Counter((scope, f.rule) for scope, f in smells(project, plugin, rel, old_text, library, cache, homes))
            if old_text
            else Counter()
        )
        touched = _touched(_spans(project, plugin, rel, text, library, cache), ranges)
        now: Counter[tuple[str, str]] = Counter()
        first: dict[tuple[str, str], Finding] = {}
        for scope, finding in new:
            if scope != FILE_SCOPE and scope not in touched:
                continue
            key = (scope, finding.rule)
            now[key] += 1
            first.setdefault(key, finding)
        for key, count in sorted(now.items()):
            scope, rule = key
            allowed = 0 if rule in STRICT else old[key]
            if count > allowed:
                where = "file" if scope == FILE_SCOPE else f"function {scope}"
                gained = f"{where} gains {count - allowed} new {rule} (was {old[key]}, now {count})"
                if rule in STRICT:
                    gained = f"{where} is touched and still has {count} {rule}"
                failures.append(Finding(rel, first[key].line, f"ratchet.{rule}", f"{gained}: {first[key].message}"))
    return failures


def _touched(spans: list[tuple[str, int, int]], ranges: list[tuple[int, int]] | None) -> set[str]:
    if ranges is None:
        return {name for name, _, _ in spans}
    return {name for name, first, last in spans if any(lo <= last and first <= hi for lo, hi in ranges)}
