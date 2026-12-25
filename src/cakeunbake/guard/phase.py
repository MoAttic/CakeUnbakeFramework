"""The phase command: where a tree stands in the five vertical phases, read from its files.

- Phase 0 hints: every version has a dig with table one and table two. A version that keeps `blobs.tsv` maps every
  byte of the image: contiguous named spans with no gap, no overlap and no unnamed span, which hash back to the hash
  of record. A verify receipt must carry a match verdict, and with a blob table it must say the rebuild matches.
  Asset and media blobs live here until Phase 3.
- Phase 1 map: every version has a map and no unit is unmapped. One hundred percent of the functions and one
  hundred percent of the code bytes compile as fuzzy or exact C. The program data units (data, rodata, sdata, bss)
  are tracked next to the code units: none unmapped, every data symbol in a mapped unit, and with a blob table the
  data bytes of the loaded regions all covered. This phase unlocks Recomp, and the gate refuses partial code.
- Phase 2 recreate: the source is recreated. No recipe step is pending. There is no raw address filename, no
  placeholder name, no decompiler temporary, no raw pointer offset, no local pad struct stub, no unit extern, no
  pad field access, no unit without its owning header include, no duplicate type across headers, no View struct,
  no header pad struct, no placeholder field and no lint error or budgeted finding of any rule.
- Phase 3 proof: one hundred percent of the functions are exact as `cakeunbake report` grades them, every version
  rebuilds to its hash of record and no cheat is left, budgeted or not. This phase unlocks the Exact Native Port.
- Phase 4 port: cutover readiness. It reports Recomp unlocked against Exact Native Port unlocked, and is done
  when both are.

A phase is done only when the phases before it are done.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from cakeunbake.guard.cache import Finding
from cakeunbake.guard.cheats import TaintCache, raw_file_name
from cakeunbake.guard.lint import lint, tree_cache
from cakeunbake.phase1.coverage import (
    BlobCheck,
    blobs_path,
    check_blobs,
    data_coverage,
    external_spans,
    load_if_dumped,
    read_blobs,
    receipt_match,
)
from cakeunbake.phase1.grade import grade
from cakeunbake.phase1.model import MEASURED_COLUMNS, read_symbols, read_table, read_units
from cakeunbake.pipeline import dig_dir
from cakeunbake.plugin import ConsolePlugin, PluginError
from cakeunbake.program import Program
from cakeunbake.project import Project, ProjectError, Version
from cakeunbake.recipe.steps import load, status

NAMES = ("hints", "map", "recreate", "proof", "port")
COMPILED = ("exact", "fuzzy")
TARGETS = {"recomp": 1, "native": 3}
"""The gates: Recomp opens when phase 1 is done, the Exact Native Port when phase 3 is done."""
RECREATE_RULES = (
    ("raw filenames", "naming.raw-file"),
    ("decompiler temps", "style.decompiler-temp"),
    ("raw pointer offsets", "cheat.pointer-offset"),
    ("int pointer offsets", "cheat.int-pointer"),
    ("local pad structs", "style.local-pad-struct"),
    ("unit externs", "header.unit-extern"),
    ("pad accesses", "style.pad-access"),
    ("missing owner includes", "header.owner-include"),
    ("duplicate types", "header.duplicate-type"),
    ("machine names", "style.machine-name"),
    ("stub files", "structure.stub-file"),
    ("byte index casts", "cheat.byte-index"),
    ("hex address casts", "cheat.hex-address"),
    ("void arithmetic casts", "cheat.void-arithmetic"),
    ("view structs", "structure.view-struct"),
    ("header pad structs", "structure.header-pad-struct"),
    ("placeholder fields", "naming.placeholder-field"),
)
ROOT_SOURCE_SUFFIXES = frozenset({".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".s", ".asm", ".inc"})
PHASE_FOLDER = re.compile(r"^(?:phase|stage|step)[-_ ]?\d", re.I)


@dataclass(frozen=True)
class PhaseState:
    number: int
    name: str
    done: bool
    detail: str

    def line(self) -> str:
        return f"phase {self.number} {self.name}: {'done' if self.done else 'open'}, {self.detail}"


def _functions(project: Project, version: str, taints: TaintCache) -> list[dict[str, str]]:
    return grade(project, read_table(project.build / version / "functions.tsv", MEASURED_COLUMNS)[1], taints)


def _pct(part: int, total: int) -> float:
    return 100.0 * part / total if total else 0.0


def _blob_detail(checks: list[BlobCheck]) -> str:
    """The blob tables a tree keeps: bytes mapped of the image, then every problem by version."""
    tables = [c for c in checks if c.tracked]
    text = ""
    if tables:
        known = [c.size for c in tables if c.size is not None]
        total = f"{sum(known)}" if len(known) == len(tables) else "an unknown number of"
        text += f", {len(tables)} blob tables map {sum(c.covered for c in tables)} of {total} bytes"
    for c in checks:
        text += "".join(f", {c.version} {p}" for p in c.problems)
    return text


def _data_detail(units: int, unmapped: int, unplaced: int, mapped: int, total: int) -> str:
    """The program data next to the code: units, unmapped ones, data symbols with no unit, and the data bytes of the
    loaded regions the units cover once the tree keeps a blob table."""
    text = f"{units} data units, {unmapped} unmapped, {unplaced} data symbols with no unit"
    if total:
        text += f", {_pct(mapped, total):.2f}% of {total} data bytes mapped"
    return text


def phases(project: Project, plugin: ConsolePlugin, recipes: list[Path]) -> list[PhaseState]:
    versions = [v.name for v in project.versions]
    by_name = {v.name: v for v in project.versions}
    # A checkout without the dump cannot dig: its tracked blob table stands for the dig there.
    dug = [
        v
        for v in versions
        if (dig_dir(project, v) / "table2-files.tsv").is_file()
        or (not by_name[v].dump.is_file() and blobs_path(project.version_dir(v)).is_file())
    ]
    programs: dict[str, Program | None] = {}

    def program_of(version: Version) -> Program | None:
        if version.name not in programs:
            try:
                programs[version.name] = load_if_dumped(plugin, version)
            except (ValueError, OSError, PluginError):
                programs[version.name] = None
        return programs[version.name]

    tracked_versions = {v.name for v in project.versions if blobs_path(project.version_dir(v.name)).is_file()}
    checks = [
        check_blobs(project, plugin, v, program_of(v) if v.name in tracked_versions else None) for v in project.versions
    ]
    out = [
        PhaseState(
            0,
            "hints",
            len(dug) == len(versions) and all(c.ok for c in checks),
            f"{len(dug)} of {len(versions)} versions dug" + _blob_detail(checks),
        )
    ]

    mapped = unmapped = functions = compiled = 0
    code_total = code_compiled = exact = raw_units = 0
    placeholder_symbols = 0
    data_units = data_unmapped = data_unplaced = data_gaps = 0
    data_mapped = data_total = 0
    taints = tree_cache(project)
    for v in versions:
        units = read_units(project.version_dir(v))
        symbols = read_symbols(project.version_dir(v))
        strict = v in tracked_versions
        external = external_spans(read_blobs(project.version_dir(v))) if strict else []
        coverage = data_coverage(units, symbols, program_of(by_name[v]) if strict else None, strict, external)
        data_units += coverage.units
        data_unmapped += coverage.unmapped
        data_unplaced += coverage.unplaced_symbols
        if coverage.total is not None and coverage.mapped is not None:
            data_mapped += coverage.mapped
            data_total += coverage.total
            data_gaps += coverage.total - coverage.mapped
        if units:
            mapped += 1
        unmapped += sum(1 for u in units if u.path.startswith("unmapped/"))
        raw_units += sum(1 for u in units if raw_file_name(Path(u.path).stem))
        unit_bytes = sum(u.end - u.start for u in units if u.kind == "code")
        rows = _functions(project, v, taints)
        functions += len(rows)
        compiled += sum(1 for r in rows if r["state"] in COMPILED)
        exact += sum(1 for r in rows if r["state"] == "exact")
        function_bytes = sum(int(r["size"]) for r in rows)
        code_total += max(unit_bytes, function_bytes)
        code_compiled += sum(int(r["size"]) for r in rows if r["state"] in COMPILED)
        placeholder_symbols += sum(
            1
            for s in read_symbols(project.version_dir(v))
            if s.name.startswith(("func_", "D_")) and s.kind in ("func", "data")
        )
    out.append(
        PhaseState(
            1,
            "map",
            mapped == len(versions)
            and unmapped == 0
            and functions > 0
            and compiled == functions
            and code_total > 0
            and code_compiled == code_total
            and data_unplaced == 0
            and data_gaps == 0,
            f"{mapped} of {len(versions)} versions mapped, {unmapped} unmapped units, "
            f"{_pct(compiled, functions):.2f}% of {functions} functions and "
            f"{_pct(code_compiled, code_total):.2f}% of {code_total} code bytes compile as fuzzy or exact C, "
            + _data_detail(data_units, data_unmapped, data_unplaced, data_mapped, data_total),
        )
    )

    pending = sum(1 for r in recipes for s in load(r) if status(project, s) == "pending")
    report = lint(project, plugin)
    by_rule = Counter(f.rule for f in report.findings)
    names = sum(report.counts.values()) + placeholder_symbols
    raw_files = by_rule["naming.raw-file"] + raw_units
    counted = {"placeholders": names, "raw filenames": raw_files}
    counted |= {label: by_rule[rule] for label, rule in RECREATE_RULES if rule != "naming.raw-file"}
    held = len(report.findings) - len(report.errors)
    out.append(
        PhaseState(
            2,
            "recreate",
            report.files > 0 and pending == 0 and not report.findings and not any(counted.values()) and raw_units == 0,
            f"{report.files} source files, {pending} steps pending, "
            + ", ".join(f"{n} {label}" for label, n in counted.items())
            + f", {len(report.errors)} lint errors and {held} findings under budget",
        )
    )

    matched = 0
    for v in versions:
        verdict_path = project.build / v / "verify.json"
        if verdict_path.is_file() and receipt_match(verdict_path):
            matched += 1
    cheats = sum(1 for f in report.findings if f.rule.startswith(("cheat.", "budget.cheat.")))
    out.append(
        PhaseState(
            3,
            "proof",
            matched == len(versions) and functions > 0 and exact == functions and cheats == 0,
            f"{matched} of {len(versions)} versions match their hash, "
            f"{_pct(exact, functions):.2f}% of {functions} functions exact, {cheats} cheats",
        )
    )

    chained = []
    done_so_far = True
    for state in out:
        done_so_far = done_so_far and state.done
        chained.append(PhaseState(state.number, state.name, done_so_far, state.detail))
    recomp = chained[1].done
    native = chained[3].done
    chained.append(
        PhaseState(
            4,
            "port",
            recomp and native,
            f"Recomp unlocked {'yes' if recomp else 'no'}, Exact Native Port unlocked {'yes' if native else 'no'}",
        )
    )
    return chained


def claimed_phase(project: Project) -> int | None:
    """The phase `[guard] phase = N` claims the tree works in, or None when it claims none."""
    if "phase" not in project.guard:
        return None
    value = project.guard["phase"]
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= len(NAMES) - 1:
        raise ProjectError(f"cakeunbake.toml: guard.phase must be a whole number from 0 to {len(NAMES) - 1}")
    return value


def structure_findings(project: Project, states: list[PhaseState]) -> list[Finding]:
    """The folder layout and phase claim rules.

    - structure.root-source: no source file sits in the repository root.
    - structure.layout: `versions/` exists with one folder per version, recipes live under `recipes/`, and no
      folder is named for a phase (`phase2`, `stage-3`): the phase lives in the files, not the folder name.
    - phase.out-of-order: a tree that claims phase N has every earlier phase done.
    """
    root = project.root
    out: list[Finding] = []
    for path in sorted(root.iterdir()):
        if path.is_file() and path.suffix.lower() in ROOT_SOURCE_SUFFIXES:
            out.append(Finding("structure.root-source", path.name, "a source file is never dumped in the root"))
        elif path.is_file() and path.suffix == ".toml" and path.name != "cakeunbake.toml":
            out.append(Finding("structure.layout", path.name, "recipes live under recipes/, not in the root"))
        elif path.is_dir() and PHASE_FOLDER.match(path.name):
            out.append(Finding("structure.layout", path.name, "no folder is named for a phase"))
    if not (root / "versions").is_dir():
        out.append(Finding("structure.layout", "versions", "the versions folder is missing"))
    else:
        out += [
            Finding("structure.layout", f"versions/{v.name}", "the folder of a declared version is missing")
            for v in project.versions
            if not project.version_dir(v.name).is_dir()
        ]
    claim = claimed_phase(project)
    if claim is not None:
        # states chain, so an open earlier phase leaves every later one open too
        open_before = [s for s in states if s.number < claim and not s.done]
        if open_before:
            first = open_before[0]
            out.append(
                Finding(
                    "phase.out-of-order",
                    "cakeunbake.toml",
                    f"claims phase {claim} while phase {first.number} {first.name} is open",
                )
            )
    return out


def blockers(states: list[PhaseState], target: str) -> list[str]:
    """Why a gate stays shut: each open phase up to the gate, with what it measured. Empty means unlocked."""
    last = TARGETS[target]
    return [s.line() for s in states if s.number <= last and not s.done]


def gate_lines(states: list[PhaseState], target: str) -> list[str]:
    label = "Recomp" if target == "recomp" else "Exact Native Port"
    refused = blockers(states, target)
    if not refused:
        return [f"{label}: unlocked"]
    return [f"{label}: refused, the code is partial or unproven", *(f"  {line}" for line in refused)]
