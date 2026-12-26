"""The lint command: every guardrail over the tracked source of a tree, per language.

Rules, by family:

- placeholder: counts of `func_`, `D_`, `unk`, `sub_`, `LAB_` and `code_` names and of INCLUDE_ASM stand ins.
  A count is an error only above its budget in `[guard.budget]`, so a tree ratchets them down.
- budget: `[guard.budget]` may also name a rule below, such as `"style.javadoc" = 120`. While its findings
  number no more than the budget they are listed and do not fail, and above it every one is an error. A cheat rule,
  `style.machine-name` and `structure.stub-file` are unwaivable: a budget above zero for them is refused.
- cheat: inline assembly, written out or through a macro of the file or of a header it includes, assembler
  macros, FAKEMATCH, NON_MATCHING, raw words and `.incbin` in tracked assembly, raw pointer offset casts, byte array
  indexing (`((u8 *)p)[0x10]`), raw hex address casts (`*(s32 *)0x80001234`)
  and void or byte pointer arithmetic.
- structure: `structure.stub-file` for a C, C++ or header file with fewer than two lines of code.
- machine names: `style.machine-name` for Ghidra and m2c names (`uVar1`, `local_20`, `param_1`, `unaff_`,
  `extraout_`, `in_a0`, `field_0x10`, `off_10`, `FUN_`, `DAT_`) and a bare MIPS register as a local name.
- header: a prototype declared by more than one header, a function another unit calls that no header declares,
  and an `extern` written inside a source file instead of the owning header. `header.owner-include`: a unit that
  defines a non static function includes the header of its own stem. `header.duplicate-type`: a struct, union,
  enum or typedef name defined in more than one header.
- naming: function, type and file names against the coding scheme of the project, reserved identifiers, and
  `naming.raw-file` for a file named `code_800*`, `data_800*` or `sub_*`.
- style: `style.decompiler-temp` for `spXX`, `temp_*`, `var_*`, `argN` and `phi_*`, and `style.local-pad-struct`
  for an inline struct in a `.c` or `.cpp` file that holds a `pad`, `gap`, `unk` or `reserved` array (a complete private
  helper struct without them is fine), `style.javadoc` for a function definition outside `lib/` without a
  `/** ... */` docblock holding a summary, an `@param` per named parameter and an `@return` for a value, and
  `style.pad-access` for any `.pad`, `->pad`, `.gap` or `->gap` field
  use, so a header splits a pad into real fields without breaking a caller.
- clean: `structure.view-struct` for a struct or typedef named `...View` that wraps offsets and for a View type in a
  C function, `structure.header-pad-struct` for a header struct field that hides a pad (an array or scalar
  named `pad`, `gap`, `unk`, `unknown`, `unused`, `unread`, `reserved`, `dummy`, `spacer` or `filler`, behind any
  prefix such as `m_`), for a `sizeof` arithmetic size, and for a byte array that no code reads once the tree is all
  source, unless its comment lists what touches it (`@readers Player_Save`), and
  `naming.placeholder-field` for `value0`, `field_0x10`, `unk4`, `reserved0`, `reserved_0x10` and
  `reserved0c` style fields and raw scalar `__builtin_memcpy` type puns. These three take a budget, so a
  legacy tree ratchets them down. The build reads the same detectors: a function that builds exact but is dirty
  counts fuzzy.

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
    TaintCache,
    asm_hits,
    c_hits,
    header_pad_hits,
    included_macros,
    machine_hits,
    pad_access_hits,
    pad_struct_hits,
    placeholder_field_hits,
    raw_file_name,
    stub_reason,
    temp_hits,
    type_names,
    unread_field_hits,
    view_struct_hits,
)
from cakeunbake.guard.fields import Readers
from cakeunbake.guard.source import Definition, definitions, in_library, language, line_of, strip
from cakeunbake.language import for_path, header_suffixes, is_header
from cakeunbake.plugin import ConsolePlugin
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
CHEATS = (
    "inline-asm",
    "pointer-offset",
    "int-pointer",
    "byte-index",
    "hex-address",
    "void-arithmetic",
    "fakematch",
    "non-matching",
    "macro",
    "raw-word",
    "incbin",
)
UNWAIVABLE_PREFIXES = ("cheat.", "structure.stub-file", "style.machine-name")
"""A rule that starts with one of these takes no budget above zero: a cheat is never waived. The view struct, header
pad struct and placeholder field rules take a budget, so a legacy tree ratchets them down."""
RULES = frozenset(
    {
        *(f"cheat.{c}" for c in CHEATS),
        "structure.header-pad-struct",
        "structure.stub-file",
        "structure.view-struct",
        "style.machine-name",
        "header.duplicate",
        "header.duplicate-type",
        "header.owner",
        "header.owner-include",
        "header.unit-extern",
        "naming.file",
        "naming.function",
        "naming.placeholder-field",
        "naming.raw-file",
        "naming.reserved",
        "naming.type",
        "style.decompiler-temp",
        "style.javadoc",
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
    waived = sorted(k for k, v in flat.items() if v > 0 and k.startswith(UNWAIVABLE_PREFIXES))
    if waived:
        raise ProjectError(
            f"cakeunbake.toml: guard.budget {', '.join(waived)} cannot be above zero, "
            "a cheat, a machine name and a stub file are never waived"
        )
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


def _sources_under(folder: Path) -> list[Path]:
    """Every source and header file of a folder and its sub folders."""
    return [p for p in sorted(folder.rglob("*")) if p.is_file() and language(p.name)]


def tracked_sources(project: Project) -> list[Path]:
    roots = [r for r in (project.src, *project.include) if r.is_dir()]
    return list(dict.fromkeys(p for root in roots for p in _sources_under(root)))


def named_sources(paths: list[Path]) -> list[Path]:
    """The files that a list of paths names, each once: a file as it is and a folder as the sources under it."""
    return list(dict.fromkeys(p for path in paths for p in (_sources_under(path) if path.is_dir() else [path])))


def tree_cache(project: Project) -> TaintCache:
    """What the files of a tree tell each other: includes, macros, and what the tracked source reads.

    What it reads holds once every version is mapped with no unmapped unit left:
    until then a reader may be a function that is not written yet."""
    maps = [project.version_dir(v.name) / "units.tsv" for v in project.versions]
    complete = bool(maps) and all(m.is_file() and "unmapped/" not in m.read_text(encoding="utf-8") for m in maps)
    return TaintCache(Readers(tracked_sources(project), complete))


def is_library_path(project: Project, path: Path) -> bool:
    roots = [r for r in (project.src, *project.include) if path.is_relative_to(r)]
    return bool(roots) and in_library(os.path.relpath(path, roots[0]))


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


def scan_file(
    project: Project, plugin: ConsolePlugin, rel: str, text: str, library: bool, cache: TaintCache
) -> FileScan:
    """Every rule that judges this file alone, plus the macros its headers give it and the fields that no
    code of the tree reads. The cross file header rules are left to `lint`."""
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
    scan.is_header = is_header(name)
    for prefix, pattern in PLACEHOLDERS.items():
        scan.placeholders += [(prefix, line_of(code, m.start())) for m in pattern.finditer(code)]
    scan.placeholders += [("INCLUDE_ASM", line_of(code, m.start())) for m in INCLUDE_ASM.finditer(code)]
    path = project.root / rel
    given = included_macros(project.root, path, project.include, cache) if path.is_file() else []
    scan.findings += [Finding(rel, h.line, h.rule, h.text) for h in c_hits(text, given)]
    scan.findings += [
        Finding(rel, h.line, h.rule, f"{h.text} is a machine generated name, name what it holds")
        for h in machine_hits(text)
    ]
    scan.findings += [
        Finding(rel, h.line, h.rule, f"the pad field {h.text} is never named, split the pad in the header instead")
        for h in pad_access_hits(text)
    ]
    if not library:
        scan.findings += [
            Finding(rel, h.line, h.rule, f"{h.text} is a generic placeholder, name what the field holds")
            for h in placeholder_field_hits(text)
        ]
        scan.findings += [
            Finding(rel, h.line, h.rule, f"{h.text}: use the real struct from its header, not a view of offsets")
            for h in view_struct_hits(text, scan.is_header)
        ]
    if scan.is_header and not library:
        scan.types = type_names(text)
        scan.findings += [
            Finding(rel, h.line, h.rule, f"a pad stands in for fields not found yet: {h.text}")
            for h in header_pad_hits(text)
        ]
        scan.findings += [
            Finding(
                rel,
                h.line,
                h.rule,
                f"no code reads {h.text}: split it into real fields, or list the functions that touch it as @readers",
            )
            for h in (unread_field_hits(text, cache.readers) if cache.readers is not None else [])
        ]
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
    if not library:
        scan.findings += javadoc_findings(rel, text, scan.defs)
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


PARAM_TAG = re.compile(r"^@param(?:\[\s*(?:in|out|in\s*,\s*out)\s*\])?\s*(\w*)\s*(.*)$", re.S)
QUALIFIERS = frozenset({"const", "volatile", "register", "struct", "union", "enum"})
MAX_SUMMARY_LINES = 4
MAX_SUMMARY_CHARS = 400
MAX_PARAGRAPHS = 1
MAX_NOTE_CHARS = 600
NON_TYPE = frozenset({"static", "inline", "extern", "const", "volatile", "register", "__inline__", "__inline"})


def docblock(text: str, start: int) -> str | None:
    """The body of the `/** ... */` block that ends right before `start`, or None when another thing precedes."""
    before = text[:start].rstrip()
    if not before.endswith("*/"):
        return None
    open_at = before.rfind("/*")
    if open_at < 0 or not before.startswith("/**", open_at) or before.startswith("/**/", open_at):
        return None
    return before[open_at + 3 : -2]


def doc_parts(body: str) -> tuple[str, list[str]]:
    """The summary text and the list of tag texts (each starting with `@`) of a docblock body."""
    lines = [re.sub(r"^\s*\*+ ?", "", line).strip() for line in body.splitlines()]
    summary: list[str] = []
    tags: list[str] = []
    for line in lines:
        if line.startswith("@"):
            tags.append(line)
        elif tags:
            tags[-1] += " " + line
        else:
            summary.append(line)
    return "\n".join(summary).strip(), [t.strip() for t in tags]


def rambling(summary: str) -> str:
    """Why a summary is not a concise statement of intent, or an empty string when it is."""
    lines = summary.splitlines()
    if len([line for line in lines if line.strip()]) > MAX_SUMMARY_LINES:
        return f"a summary over {MAX_SUMMARY_LINES} lines"
    if len([p for p in re.split(r"\n\s*\n", summary) if p.strip()]) > MAX_PARAGRAPHS:
        return "a summary of more than one paragraph, put quirk context in an @note"
    if len(" ".join(lines)) > MAX_SUMMARY_CHARS:
        return f"a summary over {MAX_SUMMARY_CHARS} characters"
    return ""


def param_names(params: str) -> list[str]:
    """The names of the named parameters of a parameter list text. `(void)`, `()` and `...` give none."""
    depth, pieces, current = 0, [], ""
    for ch in params:
        depth += ch in "([{"
        depth -= ch in ")]}"
        if ch == "," and depth == 0:
            pieces.append(current)
            current = ""
        else:
            current += ch
    pieces.append(current)
    names: list[str] = []
    for piece in (p.strip() for p in pieces):
        if piece in ("", "void", "..."):
            continue
        pointer = re.search(r"\(\s*\*+\s*(\w+)", piece)
        if pointer:
            names.append(pointer.group(1))
            continue
        flat = re.sub(r"\[[^\]]*\]", "", piece).strip()
        last = re.search(r"(\w+)\s*$", flat)
        if last is None:
            continue
        head = flat[: last.start()]
        if not [w for w in re.findall(r"\w+", head) if w not in QUALIFIERS]:
            continue
        names.append(last.group(1))
    return names


def returns_value(definition: Definition) -> bool:
    if "*" in definition.header_text:
        return True
    return [w for w in definition.header_text.split() if w not in NON_TYPE] != ["void"]


def javadoc_findings(rel: str, text: str, defs: list[Definition]) -> list[Finding]:
    """`style.javadoc`: each function definition has a `/** */` docblock with a summary, `@param` and `@return`."""
    out: list[Finding] = []
    for d in defs:
        if not d.body:
            continue
        body = docblock(text, d.start)
        if body is None:
            out.append(Finding(rel, d.line, "style.javadoc", f"{d.name} has no /** ... */ docblock right above it"))
            continue
        summary, tags = doc_parts(body)
        problems: list[str] = []
        if not summary:
            problems.append("an empty summary")
        elif long_prose := rambling(summary):
            problems.append(long_prose)
        if any(t.startswith("@note") and len(t) > MAX_NOTE_CHARS for t in tags):
            problems.append(f"an @note over {MAX_NOTE_CHARS} characters")
        documented: dict[str, str] = {}
        for tag in tags:
            m = PARAM_TAG.match(tag)
            if m:
                documented[m.group(1)] = m.group(2).strip()
        names = param_names(d.params)
        problems += [f"no @param {n} description" for n in names if not documented.get(n)]
        problems += [f"@param {n} names no parameter" for n in documented if n not in names]
        if returns_value(d):
            returns = [t for t in tags if re.match(r"@returns?\b", t)]
            if not any(re.sub(r"^@returns?\b", "", t).strip() for t in returns):
                problems.append("no @return description")
        if problems:
            out.append(Finding(rel, d.line, "style.javadoc", f"{d.name} docblock has {', '.join(problems)}"))
    return out


INCLUDE = re.compile(r'^[ \t]*#[ \t]*include[ \t]*[<"]([^>"\n]+)[>"]', re.M)


def _owner_include(project: Project, rel: str, text: str, stem: str, defs: list[Definition]) -> list[Finding]:
    """A unit that defines a non static function includes its owning header: the header of its own stem."""
    exported = [d for d in defs if d.body and not d.static and d.name != "main"]
    if not exported:
        return []
    included = {os.path.splitext(os.path.basename(m.group(1)))[0] for m in INCLUDE.finditer(text)}
    if stem in included:
        return []
    owner = next(
        (
            f"{stem}{suffix}"
            for root in (*project.include, project.root / os.path.dirname(rel))
            if root.is_dir()
            for suffix in header_suffixes()
            for p in root.rglob(f"{stem}{suffix}", case_sensitive=False)
            if p.stem == stem
        ),
        None,
    )
    if owner:
        why = f"include {owner}"
    else:
        unit = for_path(rel)
        wanted = " or ".join(f"{stem}{suffix}" for suffix in (unit.headers if unit else header_suffixes()))
        why = f"no owning header {wanted} exists, add it under include"
    return [
        Finding(rel, d.line, "header.owner-include", f"{d.name} is defined without its owning header, {why}")
        for d in exported
    ]


def lint(project: Project, plugin: ConsolePlugin, paths: list[Path] | None = None) -> LintReport:
    files = named_sources(paths) if paths is not None else tracked_sources(project)
    report = LintReport(files=len(files))
    prototypes: dict[str, list[tuple[str, int]]] = {}
    defined: dict[str, tuple[str, int, bool]] = {}
    calls: dict[str, set[str]] = {}
    homes: dict[str, list[tuple[str, int]]] = {}
    cache = tree_cache(project)
    for path in files:
        rel = os.path.relpath(path, project.root)
        text = path.read_text(encoding="utf-8", errors="replace")
        scan = scan_file(project, plugin, rel, text, is_library_path(project, path), cache)
        report.findings += scan.findings
        reason = stub_reason(text) if language(path.name) != "ASM" else ""
        if reason:
            report.findings.append(
                Finding(rel, 1, "structure.stub-file", f"{os.path.basename(rel)} is a stub: {reason}")
            )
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


def _name_checks(
    out: list[Finding], rel: str, name: str, line: int, case: str, plugin: ConsolePlugin, library: bool
) -> None:
    if library or _placeholder_name(name) or plugin.library_of_name(name) is not None or name == "main":
        return
    if RESERVED.match(name):
        out.append(Finding(rel, line, "naming.reserved", f"{name} takes a reserved prefix"))
    elif not matches_case(name, case):
        out.append(Finding(rel, line, "naming.function", f"{name} is not {case}"))
