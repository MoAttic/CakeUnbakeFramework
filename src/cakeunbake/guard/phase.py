"""The phase command: where a tree stands in the five vertical phases, read from its files.

- Phase 0 hints: every version has a dig with table one and table two.
- Phase 1 map: every version has a map and no unit is unmapped. One hundred percent of the functions and one
  hundred percent of the code bytes compile as fuzzy or exact C. This phase unlocks Recomp, and the gate refuses
  partial code.
- Phase 2 recreate: the source is recreated. No recipe step is pending. There is no raw address filename, no
  placeholder name, no decompiler temporary, no raw pointer offset, no local pad struct stub, no unit extern, no
  pad field access, no unit without its owning header include, no duplicate type across headers and no lint
  error or budgeted finding of any rule.
- Phase 3 proof: one hundred percent of the functions are exact, every version rebuilds to its hash of record and
  no cheat is left, budgeted or not. This phase unlocks the Exact Native Port.
- Phase 4 port: cutover readiness. It reports Recomp unlocked against Exact Native Port unlocked, and is done
  when both are.

A phase is done only when the phases before it are done.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from cakeunbake.guard.cheats import raw_file_name
from cakeunbake.guard.lint import lint
from cakeunbake.phase1.model import MEASURED_COLUMNS, read_symbols, read_table, read_units
from cakeunbake.pipeline import dig_dir
from cakeunbake.plugin import Plugin
from cakeunbake.project import Project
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
)


@dataclass(frozen=True)
class PhaseState:
    number: int
    name: str
    done: bool
    detail: str

    def line(self) -> str:
        return f"phase {self.number} {self.name}: {'done' if self.done else 'open'}, {self.detail}"


def _functions(project: Project, version: str) -> list[dict[str, str]]:
    return read_table(project.build / version / "functions.tsv", MEASURED_COLUMNS)[1]


def _pct(part: int, total: int) -> float:
    return 100.0 * part / total if total else 0.0


def phases(project: Project, plugin: Plugin, recipes: list[Path]) -> list[PhaseState]:
    versions = [v.name for v in project.versions]
    dug = [v for v in versions if (dig_dir(project, v) / "table2-files.tsv").is_file()]
    out = [PhaseState(0, "hints", len(dug) == len(versions), f"{len(dug)} of {len(versions)} versions dug")]

    mapped = unmapped = functions = compiled = 0
    code_total = code_compiled = exact = raw_units = 0
    placeholder_symbols = 0
    for v in versions:
        units = read_units(project.version_dir(v))
        if units:
            mapped += 1
        unmapped += sum(1 for u in units if u.path.startswith("unmapped/"))
        raw_units += sum(1 for u in units if raw_file_name(Path(u.path).stem))
        unit_bytes = sum(u.end - u.start for u in units if u.kind == "code")
        rows = _functions(project, v)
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
            and code_compiled == code_total,
            f"{mapped} of {len(versions)} versions mapped, {unmapped} unmapped units, "
            f"{_pct(compiled, functions):.2f}% of {functions} functions and "
            f"{_pct(code_compiled, code_total):.2f}% of {code_total} code bytes compile as fuzzy or exact C",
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
        if verdict_path.is_file() and json.loads(verdict_path.read_text()).get("match"):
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
