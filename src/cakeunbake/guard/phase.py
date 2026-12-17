"""The phase command: where a tree stands in the phases, read from its files.

- Phase 0 hints: every version has a dig with table one and table two.
- Phase 1 map: every version has a map, no code is unmapped, and every function has source (exact or fuzzy).
- Phase 2 recipe: no recipe step is pending and no `func_` or `D_` placeholder name is left in the maps.
- Phase 3 guard: the lint finds nothing, an error or a finding a rule budget holds.
- Phase 4 proof: every version rebuilds to its hash of record with every function exact.

A phase is done only when the phases before it are done.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from cakeunbake.guard.lint import lint
from cakeunbake.phase1.model import MEASURED_COLUMNS, read_symbols, read_table, read_units
from cakeunbake.pipeline import dig_dir
from cakeunbake.plugin import Plugin
from cakeunbake.project import Project
from cakeunbake.recipe.steps import load, status

NAMES = ("hints", "map", "recipe", "guard", "proof")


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


def phases(project: Project, plugin: Plugin, recipes: list[Path]) -> list[PhaseState]:
    versions = [v.name for v in project.versions]
    dug = [v for v in versions if (dig_dir(project, v) / "table2-files.tsv").is_file()]
    out = [PhaseState(0, "hints", len(dug) == len(versions), f"{len(dug)} of {len(versions)} versions dug")]

    mapped = unmapped = functions = sourced = 0
    for v in versions:
        units = read_units(project.version_dir(v))
        if units:
            mapped += 1
        unmapped += sum(1 for u in units if u.path.startswith("unmapped/"))
        rows = _functions(project, v)
        functions += len(rows)
        sourced += sum(1 for r in rows if r["state"] in ("exact", "fuzzy"))
    fuzzy_share = 100.0 * sourced / functions if functions else 0.0
    out.append(
        PhaseState(
            1,
            "map",
            mapped == len(versions) and unmapped == 0 and functions > 0 and sourced == functions,
            f"{mapped} of {len(versions)} versions mapped, {unmapped} unmapped units, "
            f"{fuzzy_share:.2f}% of {functions} functions have source",
        )
    )

    pending = sum(1 for r in recipes for s in load(r) if status(project, s) == "pending")
    placeholders = sum(
        1
        for v in versions
        for s in read_symbols(project.version_dir(v))
        if s.name.startswith(("func_", "D_")) and s.kind in ("func", "data")
    )
    out.append(
        PhaseState(
            2,
            "recipe",
            pending == 0 and placeholders == 0,
            f"{pending} steps pending, {placeholders} placeholder names",
        )
    )

    report = lint(project, plugin)
    budgeted = len(report.findings) - len(report.errors)
    out.append(
        PhaseState(
            3,
            "guard",
            not report.findings,
            f"{len(report.errors)} lint errors and {budgeted} findings under budget in {report.files} files",
        )
    )

    matched = exact = 0
    for v in versions:
        verdict_path = project.build / v / "verify.json"
        if verdict_path.is_file() and json.loads(verdict_path.read_text()).get("match"):
            matched += 1
        exact += sum(1 for r in _functions(project, v) if r["state"] == "exact")
    out.append(
        PhaseState(
            4,
            "proof",
            matched == len(versions) and functions > 0 and exact == functions,
            f"{matched} of {len(versions)} versions match their hash, {exact} of {functions} functions exact",
        )
    )
    done_so_far = True
    chained = []
    for state in out:
        done_so_far = done_so_far and state.done
        chained.append(PhaseState(state.number, state.name, done_so_far, state.detail))
    return chained
