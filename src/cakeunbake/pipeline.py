"""The steps run over every version of a project, as the commands and the recipe proof use them."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from cakeunbake import host
from cakeunbake.guard.lint import tree_cache
from cakeunbake.phase1.load import load_program
from cakeunbake.phase1.model import MEASURED_COLUMNS, read_table
from cakeunbake.phase1.report import MeasureCache, measure, write_reports
from cakeunbake.phase1.verify import Verdict, verify_version
from cakeunbake.plugin import ConsolePlugin
from cakeunbake.project import Project, ProjectError


@dataclass(frozen=True)
class Proof:
    """What a rebuild proves for one version: the image digest and the exact functions by address."""

    version: str
    digest: str
    match: bool
    exact: frozenset[int]


def dig_dir(project: Project, version: str) -> Path:
    return project.state_dir / "dig" / version


def run_verify(project: Project, plugin: ConsolePlugin, version: str | None = None) -> list[Verdict]:
    out = []
    for v in project.version(version):
        program = load_program(plugin, v)
        image = project.build / v.name / plugin.image_name(v, program)
        out.append(verify_version(plugin, v, program, image))
    return out


def run_report(project: Project, plugin: ConsolePlugin) -> list[str]:
    cache = MeasureCache(project.root, tree_cache(project))
    measured = [measure(project, plugin, v, load_program(plugin, v), cache) for v in project.versions]
    return write_reports(project, plugin, measured)


def prove(project: Project, plugin: ConsolePlugin) -> list[Proof]:
    """Run the tree's own rebuild (`[proof] command`) from its root, then read each version's image and judged
    functions where the tree writes them: `build/<v>/<image>` and `build/<v>/functions.tsv`.
    Both are removed first, so a file an earlier run left behind never stands as this run's proof."""
    if not project.proof:
        raise ProjectError("the project names no build: set [proof] command in cakeunbake.toml")
    outputs = [
        (v, project.build / v.name / plugin.image_name(v, load_program(plugin, v)), project.build / v.name)
        for v in project.versions
    ]
    for _v, image, folder in outputs:
        image.unlink(missing_ok=True)
        (folder / "functions.tsv").unlink(missing_ok=True)
    host.run(project.proof, project.runner, cwd=project.root)
    out = []
    for v, image, folder in outputs:
        table = folder / "functions.tsv"
        for path in (image, table):
            if not path.is_file():
                raise ProjectError(f"{path} is not there after {' '.join(project.proof)}: the proof command writes it")
        digest = plugin.digest(image.read_bytes())
        rows = read_table(table, MEASURED_COLUMNS)[1]
        exact = frozenset(int(r["address"], 16) for r in rows if r["state"] == "exact")
        out.append(Proof(v.name, digest, digest == v.hash, exact))
    return out
