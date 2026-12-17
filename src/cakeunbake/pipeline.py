"""The Phase 1 steps run over every version of a project, as the commands and the recipe proof use them."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from cakeunbake import host
from cakeunbake.phase1.build import BuildResult, build_version
from cakeunbake.phase1.load import load_program
from cakeunbake.phase1.mapping import map_version
from cakeunbake.phase1.model import MEASURED_COLUMNS, read_symbols, read_table, read_units
from cakeunbake.phase1.report import measure, write_reports
from cakeunbake.phase1.split import split_version
from cakeunbake.phase1.verify import Verdict, verify_version
from cakeunbake.plugin import Plugin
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


def run_map(project: Project, plugin: Plugin, version: str | None = None) -> list[str]:
    lines: list[str] = []
    for v in project.version(version):
        program = load_program(plugin, v)
        dig = dig_dir(project, v.name)
        report = map_version(plugin, program, v.name, project.version_dir(v.name), dig if dig.is_dir() else None)
        lines += report.lines()
    return lines


def run_split(project: Project, plugin: Plugin, version: str | None = None) -> list[str]:
    lines = []
    for v in project.version(version):
        program = load_program(plugin, v)
        folder = project.version_dir(v.name)
        written = split_version(program, read_units(folder), read_symbols(folder), project.asm, v.name)
        lines.append(f"split {v.name}: {written} files written under {project.asm.name}/{v.name}")
    return lines


def run_build(project: Project, plugin: Plugin, version: str | None = None) -> list[BuildResult]:
    return [build_version(project, plugin, v, load_program(plugin, v)) for v in project.version(version)]


def run_verify(project: Project, plugin: Plugin, version: str | None = None) -> list[Verdict]:
    out = []
    for v in project.version(version):
        program = load_program(plugin, v)
        image = project.build / v.name / plugin.image_name(v, program)
        out.append(verify_version(plugin, v, program, image))
    return out


def run_report(project: Project, plugin: Plugin) -> list[str]:
    measured = [measure(project, plugin, v, load_program(plugin, v)) for v in project.versions]
    return write_reports(project, plugin, measured)


def prove_by_command(project: Project, plugin: Plugin) -> list[Proof]:
    """Run the tree's own rebuild (`[proof] command`) from its root, then read each version's image and judged
    functions where the framework's own build writes them: `build/<v>/<image>` and `build/<v>/functions.tsv`.
    Both are removed first, so a file an earlier run left behind never stands as this run's proof."""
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


def prove(project: Project, plugin: Plugin) -> list[Proof]:
    """Rebuild every version and read what the rebuild proves: through `[proof] command` when the tree names its
    own build, else by the framework's split, build and verify."""
    if project.proof:
        return prove_by_command(project, plugin)
    run_split(project, plugin)
    builds = run_build(project, plugin)
    verdicts = run_verify(project, plugin)
    return [
        Proof(b.version, v.built, v.match, frozenset(f.address for f in b.functions if f.state == "exact"))
        for b, v in zip(builds, verdicts, strict=True)
    ]
