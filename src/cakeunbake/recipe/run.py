"""Run a recipe: read its status, apply its pending steps, or apply them under the rename proof."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from cakeunbake.pipeline import Proof, prove
from cakeunbake.plugin import ConsolePlugin
from cakeunbake.project import Project
from cakeunbake.recipe.steps import RecipeError, Step, apply, load, status


def status_lines(project: Project, recipe: Path) -> list[str]:
    steps = load(recipe)
    lines = [f"{i}: {status(project, step)}: {step.describe()}" for i, step in enumerate(steps)]
    pending = sum(1 for line in lines if ": pending:" in line)
    lines.append(f"recipe {recipe.name}: {len(steps)} steps, {pending} pending")
    return lines


def apply_all(project: Project, recipe: Path) -> list[str]:
    lines = []
    for i, step in enumerate(load(recipe)):
        state = status(project, step)
        if state == "pending":
            touched = apply(project, step)
            lines.append(f"{i}: applied: {step.describe()} ({len(set(touched))} files)")
        elif state.startswith("blocked"):
            raise RecipeError(f"step {i} is {state}: {step.describe()}")
    lines.append(f"recipe {recipe.name}: {len(lines)} steps applied")
    return lines


def _tracked_roots(project: Project) -> list[Path]:
    return [p for p in (project.src, *project.include, project.root / "versions") if p.is_dir()]


def renameproof(project: Project, plugin: ConsolePlugin, recipe: Path) -> list[str]:
    """Apply the pending steps only when every version proves the same bytes and exact functions after them."""
    steps: list[Step] = [s for s in load(recipe) if status(project, s) == "pending"]
    if not steps:
        return [f"recipe {recipe.name}: nothing pending"]
    before = prove(project, plugin)
    with tempfile.TemporaryDirectory(dir=project.state_dir if project.state_dir.is_dir() else None) as temp:
        saved = Path(temp)
        roots = _tracked_roots(project)
        for i, root in enumerate(roots):
            shutil.copytree(root, saved / str(i))
        try:
            lines = apply_all(project, recipe)
            after = prove(project, plugin)
            problems = _compare(before, after)
        except Exception:
            _restore(roots, saved)
            raise
        if problems:
            _restore(roots, saved)
            raise RecipeError("rename proof failed, every file put back: " + "; ".join(problems))
    return [*lines, *(f"renameproof {p.version}: {p.digest} unchanged, {len(p.exact)} exact functions" for p in after)]


def _compare(before: list[Proof], after: list[Proof]) -> list[str]:
    problems = []
    for b, a in zip(before, after, strict=True):
        if a.digest != b.digest:
            problems.append(f"{a.version} image digest changed from {b.digest} to {a.digest}")
        lost = b.exact - a.exact
        if lost:
            problems.append(f"{a.version} lost {len(lost)} exact functions, first at 0x{min(lost):08x}")
    return problems


def _restore(roots: list[Path], saved: Path) -> None:
    for i, root in enumerate(roots):
        shutil.rmtree(root)
        shutil.copytree(saved / str(i), root)
