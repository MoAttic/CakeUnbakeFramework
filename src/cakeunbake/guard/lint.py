"""The lint command: every guardrail over the tracked source of a tree, per language.

Rules, by family:

- placeholder: counts of `func_`, `D_`, `unk`, `sub_`, `LAB_` and `code_` names and of INCLUDE_ASM stand ins.
  A count is an error only above its budget in `[guard.budget]`, so a tree ratchets them down.
- budget: `[guard.budget]` may also name a rule below, such as `"cheat.inline-asm" = 120`. While its findings
  number no more than the budget they are listed and do not fail, and above it every one is an error.
- cheat: inline assembly, assembler macros, FAKEMATCH, NON_MATCHING, raw words and `.incbin` in tracked assembly,
  and raw pointer offset casts.
- header: a prototype declared by more than one header, a function another unit calls that no header declares,
  and an `extern` written inside a source file instead of the owning header.
- naming: function, type and file names against the coding scheme of the project, and reserved identifiers.

Units under `lib/` hold SDK code and keep their own names, so the naming rules leave them alone.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from cakeunbake.dig.proposal import CASES
from cakeunbake.guard.cheats import INCLUDE_ASM, asm_hits, c_hits
from cakeunbake.guard.source import HEADER_SUFFIXES, definitions, language, line_of, strip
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
        "header.owner",
        "header.unit-extern",
        "naming.file",
        "naming.function",
        "naming.reserved",
        "naming.type",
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


def _placeholder_name(name: str) -> bool:
    return any(p.fullmatch(name) or p.match(name) for p in PLACEHOLDERS.values())


def lint(project: Project, plugin: Plugin, paths: list[Path] | None = None) -> LintReport:
    files = paths if paths is not None else tracked_sources(project)
    report = LintReport(files=len(files))
    scheme = project.scheme
    prototypes: dict[str, list[tuple[str, int]]] = {}
    defined: dict[str, tuple[str, int, bool]] = {}
    calls: dict[str, set[str]] = {}
    for path in files:
        rel = os.path.relpath(path, project.root)
        text = path.read_text(encoding="utf-8", errors="replace")
        lang = language(path.name)
        roots = [r for r in (project.src, *project.include) if path.is_relative_to(r)]
        library = bool(roots) and _is_library(os.path.relpath(path, roots[0]))
        if lang == "ASM":
            for hit in asm_hits(text):
                report.findings.append(Finding(rel, hit.line, hit.rule, hit.text))
            continue
        code = strip(text)
        for prefix, pattern in PLACEHOLDERS.items():
            report.counts[prefix] += len(pattern.findall(code))
        report.counts["INCLUDE_ASM"] += len(INCLUDE_ASM.findall(code))
        for hit in c_hits(text):
            report.findings.append(Finding(rel, hit.line, hit.rule, hit.text))
        is_header = path.name.endswith(HEADER_SUFFIXES)
        for definition in definitions(code):
            if definition.body:
                defined.setdefault(definition.name, (rel, definition.line, definition.static))
                body = code[definition.start : definition.end]
                for call in re.finditer(r"\b([A-Za-z_]\w*)\s*\(", body):
                    calls.setdefault(call.group(1), set()).add(rel)
                _name_checks(report, rel, definition.name, definition.line, scheme.functions, plugin, library)
            elif is_header:
                prototypes.setdefault(definition.name, []).append((rel, definition.line))
        if not is_header:
            for match in EXTERN.finditer(code):
                line = line_of(code, match.start())
                report.findings.append(
                    Finding(rel, line, "header.unit-extern", f"declare in the owning header: {match.group(0).strip()}")
                )
        for match in TYPEDEF_STRUCT.finditer(code):
            name = match.group("name")
            if not library and not _placeholder_name(name) and not matches_case(name, scheme.types):
                report.findings.append(
                    Finding(rel, line_of(code, match.start("name")), "naming.type", f"{name} is not {scheme.types}")
                )
        stem = os.path.splitext(path.name)[0]
        if not library and not matches_case(stem, scheme.files) and not stem.startswith(("func_", "unmapped")):
            report.findings.append(Finding(rel, 1, "naming.file", f"file name {path.name} is not {scheme.files}"))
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


def _name_checks(report: LintReport, rel: str, name: str, line: int, case: str, plugin: Plugin, library: bool) -> None:
    if library or _placeholder_name(name) or plugin.library_of_name(name) is not None or name == "main":
        return
    if RESERVED.match(name):
        report.findings.append(Finding(rel, line, "naming.reserved", f"{name} takes a reserved prefix"))
    elif not matches_case(name, case):
        report.findings.append(Finding(rel, line, "naming.function", f"{name} is not {case}"))
