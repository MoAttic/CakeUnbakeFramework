"""The Phase 1 steps run over every version of a project, as the commands and the recipe proof use them."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from cakeunbake.phase1.build import BuildResult, build_version
from cakeunbake.phase1.load import load_program
from cakeunbake.phase1.mapping import map_version
from cakeunbake.phase1.model import read_symbols, read_units
from cakeunbake.phase1.report import measure, write_reports
from cakeunbake.phase1.split import split_version
from cakeunbake.phase1.verify import Verdict, verify_version
from cakeunbake.plugin import Plugin
from cakeunbake.project import Project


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


def prove(project: Project, plugin: Plugin) -> list[Proof]:
    """Split, build and verify every version, and read what the rebuild proves."""
    run_split(project, plugin)
    builds = run_build(project, plugin)
    verdicts = run_verify(project, plugin)
    return [
        Proof(b.version, v.built, v.match, frozenset(f.address for f in b.functions if f.state == "exact"))
        for b, v in zip(builds, verdicts, strict=True)
    ]
