"""The lint command: every guardrail over the tracked source of a tree, per language.

Rules, by family:

- placeholder: counts of `func_`, `D_`, `unk`, `sub_`, `LAB_` and `code_` names and of INCLUDE_ASM stand ins.
  A count is an error only above its budget in `[guard.budget]`, so a tree ratchets them down.
- budget: `[guard.budget]` may also name a rule below, such as `"cheat.inline-asm" = 120`. While its findings
  number no more than the budget they are listed and do not fail, and above it every one is an error.
- cheat: inline assembly, assembler macros, FAKEMATCH, NON_MATCHING, raw words and `.incbin` in tracked assembly,
  and raw pointer offset casts.
- header: a prototype declared by more than one header, a function another unit calls that no header declares,
  and an `extern` written inside a source file instead of the owning header. `header.owner-include`: a unit that
  defines a non static function includes the header of its own stem. `header.duplicate-type`: a struct, union,
  enum or typedef name defined in more than one header.
- naming: function, type and file names against the coding scheme of the project, reserved identifiers, and
  `naming.raw-file` for a file named `code_800*`, `data_800*` or `sub_*`.
- style: `style.decompiler-temp` for `spXX`, `temp_*`, `var_*`, `argN` and `phi_*`, and `style.local-pad-struct`
  for an inline struct in a `.c` or `.cpp` file that holds a `pad`, `gap` or `unk` array (a complete private
  helper struct without them is fine), and `style.pad-access` for any `.pad`, `->pad`, `.gap` or `->gap` field
  use, so a header splits a pad into real fields without breaking a caller.

Units under `lib/` hold SDK code and keep their own names, so the case rules leave them alone.
The ratchet in `guard/ratchet.py` reads the same per-file scan, so a touched function is judged by these rules.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from cakeunbake.dig.proposal import CASES
from cakeunbake.guard.cheats import (
    INCLUDE_ASM,
    asm_hits,
    c_hits,
    pad_access_hits,
    pad_struct_hits,
    raw_file_name,
    temp_hits,
    type_names,
)
from cakeunbake.guard.source import HEADER_SUFFIXES, Definition, definitions, language, line_of, strip
from cakeunbake.plugin import Plugin
from cakeunbake.project import Project, ProjectError

PLACEHOLDERS = {
    "func_": re.compile(r"\bfunc_[0-9A-Fa-f]{6,8}\b"),
    "D_": re.compile(r"\bD_[0-9A-Fa-f]{6,8}\b"),
    "unk": re.compile(r"\bunk(?:_?[0-9A-Fa-f]{1,8}|[A-Z_]\w*)\b"),
    "sub_": re.compile(r"\bsub_[0-9A-Fa-f]{4,8}\b"),
    "LAB_": re.compile(r"\bLAB_[0-9A-Fa-f]{4,8}\b"),
    "code_": re.compile(r"\bcode_[0-9A-Fa-f]{4,8}\b"),
}
EXTERN = re.compile(r"^[ \t]*extern\b(?!\s*\"C\")[^;{]*;", re.M)
TYPEDEF_STRUCT = re.compile(
    r"\btypedef\s+(?:struct|union|enum)\s*(?P<tag>\w+)?\s*\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}\s*(?P<name>\w+)\s*;"
)
RESERVED = re.compile(r"^(__|_[A-Z])")
CHEATS = ("inline-asm", "pointer-offset", "int-pointer", "fakematch", "non-matching", "macro", "raw-word", "incbin")
RULES = frozenset(
    {
        *(f"cheat.{c}" for c in CHEATS),
        "header.duplicate",
        "header.duplicate-type",
        "header.owner",
        "header.owner-include",
        "header.unit-extern",
        "naming.file",
        "naming.function",
        "naming.raw-file",
        "naming.reserved",
        "naming.type",
        "style.decompiler-temp",
        "style.local-pad-struct",
        "style.pad-access",
    }
)
COUNTED = frozenset({*PLACEHOLDERS, "INCLUDE_ASM"})


def budget_table(raw: dict[str, Any]) -> dict[str, int]:
    """`[guard.budget]` by key: a placeholder prefix or a rule name, written quoted or as a dotted key."""
    flat: dict[str, Any] = {}
    for key, value in raw.items():
        if isinstance(value, dict):
            flat.update({f"{key}.{inner}": v for inner, v in value.items()})
        else:
            flat[key] = value
    unknown = sorted(set(flat) - RULES - COUNTED)
    if unknown:
        raise ProjectError(
            f"cakeunbake.toml: guard.budget keys {', '.join(unknown)} are not known. "
            f"Use a placeholder prefix ({', '.join(sorted(COUNTED))}) or a rule ({', '.join(sorted(RULES))})"
        )
    wrong = sorted(k for k, v in flat.items() if not isinstance(v, int) or isinstance(v, bool) or v < 0)
    if wrong:
        raise ProjectError(f"cakeunbake.toml: guard.budget {', '.join(wrong)} must be a count of zero or more")
    return {k: int(v) for k, v in flat.items()}


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str
    message: str
    error: bool = True

    def text(self) -> str:
        held = "" if self.error else " (under budget)"
        return f"{self.path}:{self.line}: {self.rule}: {self.message}{held}"


@dataclass
class LintReport:
    findings: list[Finding] = field(default_factory=list)
    counts: Counter[str] = field(default_factory=Counter)
    files: int = 0

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.error]

    def lines(self) -> list[str]:
        out = [f.text() for f in self.findings]
        counts = ", ".join(f"{k} {self.counts[k]}" for k in sorted(self.counts)) or "none"
        held = len(self.findings) - len(self.errors)
        out.append(f"lint: {self.files} files, {len(self.errors)} errors, {held} under budget, placeholders {counts}")
        return out


def matches_case(name: str, case: str) -> bool:
    if case in ("any", ""):
        return True
    pattern = dict(CASES).get(case)
    if pattern is None:
        return True
    if pattern.match(name):
        return True
    lower_ok = case in ("snake_case", "camelCase", "lower")
    return lower_ok and bool(dict(CASES)["lower"].match(name))


def tracked_sources(project: Project) -> list[Path]:
    roots = [project.src, *project.include]
    seen: set[Path] = set()
    out: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            if path.is_file() and language(path.name) and path not in seen:
                seen.add(path)
                out.append(path)
    return out


def _is_library(rel: str) -> bool:
    parts = rel.replace("\\", "/").split("/")
    return "lib" in parts[:2]


def is_library_path(project: Project, path: Path) -> bool:
    roots = [r for r in (project.src, *project.include) if path.is_relative_to(r)]
    return bool(roots) and _is_library(os.path.relpath(path, roots[0]))


def _placeholder_name(name: str) -> bool:
    return any(p.fullmatch(name) or p.match(name) for p in PLACEHOLDERS.values())


@dataclass
class FileScan:
    """What one file says by itself: its per-file findings, its placeholder names and its definitions."""

    findings: list[Finding] = field(default_factory=list)
    placeholders: list[tuple[str, int]] = field(default_factory=list)
    code: str = ""
    defs: list[Definition] = field(default_factory=list)
    is_header: bool = False
    types: list[tuple[str, int]] = field(default_factory=list)


def scan_file(project: Project, plugin: Plugin, rel: str, text: str, library: bool) -> FileScan:
    """Every rule that needs only this file. The cross file header rules are left to `lint`."""
    name = os.path.basename(rel)
    scan = FileScan()
    stem = os.path.splitext(name)[0]
    if raw_file_name(stem):
        scan.findings.append(Finding(rel, 1, "naming.raw-file", f"file name {name} is an address or decompiler label"))
    lang = language(name)
    if lang == "ASM":
        scan.findings += [Finding(rel, h.line, h.rule, h.text) for h in asm_hits(text)]
        return scan
    scheme = project.scheme
    code = strip(text)
    scan.code = code
    scan.is_header = name.endswith(HEADER_SUFFIXES)
    for prefix, pattern in PLACEHOLDERS.items():
        scan.placeholders += [(prefix, line_of(code, m.start())) for m in pattern.finditer(code)]
    scan.placeholders += [("INCLUDE_ASM", line_of(code, m.start())) for m in INCLUDE_ASM.finditer(code)]
    scan.findings += [Finding(rel, h.line, h.rule, h.text) for h in c_hits(text)]
    scan.findings += [
        Finding(rel, h.line, h.rule, f"the pad field {h.text} is never named, split the pad in the header instead")
        for h in pad_access_hits(text)
    ]
    if scan.is_header and not library:
        scan.types = type_names(text)
    scan.findings += [
        Finding(rel, h.line, h.rule, f"{h.text} is a decompiler temporary, name what it holds") for h in temp_hits(text)
    ]
    if not scan.is_header:
        scan.findings += [
            Finding(rel, h.line, h.rule, f"inline struct with a placeholder array: {h.text}")
            for h in pad_struct_hits(text)
        ]
        for match in EXTERN.finditer(code):
            scan.findings.append(
                Finding(
                    rel,
                    line_of(code, match.start()),
                    "header.unit-extern",
                    f"declare in the owning header: {match.group(0).strip()}",
                )
            )
    scan.defs = definitions(code)
    if not scan.is_header and not library:
        scan.findings += _owner_include(project, rel, text, stem, scan.defs)
    for definition in scan.defs:
        if definition.body:
            _name_checks(scan.findings, rel, definition.name, definition.line, scheme.functions, plugin, library)
    for match in TYPEDEF_STRUCT.finditer(code):
        type_name = match.group("name")
        if not library and not _placeholder_name(type_name) and not matches_case(type_name, scheme.types):
            scan.findings.append(
                Finding(rel, line_of(code, match.start("name")), "naming.type", f"{type_name} is not {scheme.types}")
            )
    if (
        not library
        and not raw_file_name(stem)
        and not matches_case(stem, scheme.files)
        and not stem.startswith(("func_", "unmapped"))
    ):
        scan.findings.append(Finding(rel, 1, "naming.file", f"file name {name} is not {scheme.files}"))
    return scan


INCLUDE = re.compile(r'^[ \t]*#[ \t]*include[ \t]*[<"]([^>"\n]+)[>"]', re.M)


def _owner_include(project: Project, rel: str, text: str, stem: str, defs: list[Definition]) -> list[Finding]:
    """A unit that defines a non static function includes its owning header: the header of its own stem."""
    exported = [d for d in defs if d.body and not d.static and d.name != "main"]
    if not exported:
        return []
    included = {os.path.splitext(os.path.basename(m.group(1)))[0] for m in INCLUDE.finditer(text)}
    if stem in included:
        return []
    owned = any(
        (root / f"{stem}{suffix}").is_file() or any(root.rglob(f"{stem}{suffix}"))
        for root in (*project.include, project.root / os.path.dirname(rel))
        if root.is_dir()
        for suffix in HEADER_SUFFIXES
    )
    why = f"include {stem}.h" if owned else f"no owning header {stem}.h exists, add it under include"
    return [
        Finding(rel, d.line, "header.owner-include", f"{d.name} is defined without its owning header, {why}")
        for d in exported
    ]


def lint(project: Project, plugin: Plugin, paths: list[Path] | None = None) -> LintReport:
    files = paths if paths is not None else tracked_sources(project)
    report = LintReport(files=len(files))
    prototypes: dict[str, list[tuple[str, int]]] = {}
    defined: dict[str, tuple[str, int, bool]] = {}
    calls: dict[str, set[str]] = {}
    homes: dict[str, list[tuple[str, int]]] = {}
    for path in files:
        rel = os.path.relpath(path, project.root)
        text = path.read_text(encoding="utf-8", errors="replace")
        scan = scan_file(project, plugin, rel, text, is_library_path(project, path))
        report.findings += scan.findings
        for prefix, _ in scan.placeholders:
            report.counts[prefix] += 1
        for definition in scan.defs:
            if definition.body:
                defined.setdefault(definition.name, (rel, definition.line, definition.static))
                body = scan.code[definition.start : definition.end]
                for call in re.finditer(r"\b([A-Za-z_]\w*)\s*\(", body):
                    calls.setdefault(call.group(1), set()).add(rel)
            elif scan.is_header:
                prototypes.setdefault(definition.name, []).append((rel, definition.line))
        for type_name, type_line in scan.types:
            homes.setdefault(type_name, []).append((rel, type_line))
    for type_name, places in sorted(homes.items()):
        for other, other_line in sorted(places)[1:]:
            report.findings.append(
                Finding(
                    other,
                    other_line,
                    "header.duplicate-type",
                    f"{type_name} is also defined in {sorted(places)[0][0]}, keep one canonical home",
                )
            )
    for name, places in sorted(prototypes.items()):
        headers = sorted({p for p, _ in places})
        if len(headers) > 1:
            report.findings.append(
                Finding(headers[1], places[1][1], "header.duplicate", f"{name} is also declared in {headers[0]}")
            )
    for name, (rel, line, static) in sorted(defined.items()):
        if static or name in prototypes or name == "main":
            continue
        callers = calls.get(name, set()) - {rel}
        if callers:
            report.findings.append(
                Finding(
                    rel, line, "header.owner", f"{name} is called from {sorted(callers)[0]} and no header declares it"
                )
            )
    budgets = budget_table(project.guard.get("budget", {}))
    by_rule = Counter(f.rule for f in report.findings)
    for rule in sorted(RULES & budgets.keys()):
        count, budget = by_rule[rule], budgets[rule]
        if count <= budget:
            report.findings = [replace(f, error=False) if f.rule == rule else f for f in report.findings]
        else:
            report.findings.append(
                Finding("cakeunbake.toml", 1, f"budget.{rule}", f"{count} {rule} findings, over the budget of {budget}")
            )
    for prefix, count in sorted(report.counts.items()):
        limit = budgets.get(prefix)
        if limit is not None and count > limit:
            report.findings.append(
                Finding(
                    "cakeunbake.toml", 1, f"placeholder.{prefix}", f"{count} {prefix} names, over the budget of {limit}"
                )
            )
    report.findings.sort(key=lambda f: (f.path, f.line, f.rule))
    return report


def _name_checks(out: list[Finding], rel: str, name: str, line: int, case: str, plugin: Plugin, library: bool) -> None:
    if library or _placeholder_name(name) or plugin.library_of_name(name) is not None or name == "main":
        return
    if RESERVED.match(name):
        out.append(Finding(rel, line, "naming.reserved", f"{name} takes a reserved prefix"))
    elif not matches_case(name, case):
        out.append(Finding(rel, line, "naming.function", f"{name} is not {case}"))
