"""The project file `cakeunbake.toml` at the root of a decomp tree.

Every game fact lives here and in the tree beside it: the dumps of each version, their hashes, the segments of a
cartridge, the toolchain path and the coding scheme. The framework core and the plugins hold none of them.
"""

from __future__ import annotations

import os
import re
import shlex
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cakeunbake import language

FILE_NAME = "cakeunbake.toml"
VERSION_KEYS = ("name", "dump", "hash", "program", "segment", "image")
BLOBS_TARGET = re.compile(r"^blobs-decoded[ \t]*::?(?!=)", re.M)


class ProjectError(ValueError):
    """The project file is missing or names a value the framework refuses."""


@dataclass(frozen=True)
class Segment:
    name: str
    rom: int
    end: int
    vram: int
    code: bool = True


@dataclass(frozen=True)
class PackedSegment:
    """A code or data segment that exists only unpacked: `size` bytes from byte `at` of the RNC block at ROM offset
    `rnc`."""

    name: str
    rnc: int
    at: int
    size: int
    vram: int
    code: bool = False


@dataclass(frozen=True)
class Version:
    name: str
    dump: Path
    hash: str = ""
    program: str = ""
    segments: tuple[Segment, ...] = ()
    facts: tuple[tuple[str, str], ...] = ()
    image: str = ""
    packed: tuple[PackedSegment, ...] = ()

    def fact(self, key: str) -> str:
        """A text fact of the version from its `[[version]]` table, such as its country or release."""
        found = dict(self.facts).get(key)
        if found is None:
            raise ProjectError(f"version {self.name}: {key} is required; set {key} in its [[version]] table")
        return found


@dataclass(frozen=True)
class Toolchain:
    family: str = ""
    cc: tuple[str, ...] = ()
    cflags: tuple[str, ...] = ()
    cxx: tuple[str, ...] = ()
    cxxflags: tuple[str, ...] = ()
    assembler: tuple[str, ...] = ()
    asflags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Scheme:
    """The coding scheme of the original source: the case of each kind of name, and the folder layout."""

    functions: str = "any"
    files: str = "any"
    types: str = "any"
    globals: str = "any"
    macros: str = "UPPER_SNAKE"


@dataclass
class Project:
    root: Path
    name: str
    console: str
    versions: list[Version]
    src: Path
    include: list[Path]
    asm: Path
    build: Path
    toolchain: Toolchain = field(default_factory=Toolchain)
    scheme: Scheme = field(default_factory=Scheme)
    guard: dict[str, Any] = field(default_factory=dict)
    runner: tuple[str, ...] = ()
    readme: Path | None = None
    map_version: str = ""
    map_link: str = ""
    map_repo: str = ""
    title: str = ""
    proof: tuple[str, ...] = ()
    docs_dir: str = "docs/Artifacts"
    platform: str = ""
    restoration_link: str = ""
    restoration_image: str = ""
    restoration_alt: str = ""
    dependencies: tuple[tuple[str, str], ...] = ()
    elf: str = ""
    link_map: str = ""
    skip_objects: tuple[str, ...] = ()
    blobs_declared: bool = False
    languages: tuple[str, ...] = ()

    def linked(self, version: str) -> tuple[Path, Path] | None:
        """The linked ELF and link map of a version, or None when the report reads the tracked tables instead."""
        if not self.elf:
            return None
        elf = self.root / self.elf.replace("{version}", version)
        return elf, self.root / self.link_map.replace("{version}", version)

    def version(self, name: str | None) -> list[Version]:
        if not name:
            return list(self.versions)
        chosen = [v for v in self.versions if v.name == name]
        if not chosen:
            known = ", ".join(v.name for v in self.versions)
            raise ProjectError(f"no version {name}: the project names {known}")
        return chosen

    def version_dir(self, version: str) -> Path:
        return self.root / "versions" / version

    @property
    def state_dir(self) -> Path:
        return self.root / ".cakeunbake"


def _int(value: Any, where: str) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str):
        try:
            return int(value, 0)
        except ValueError:
            pass
    raise ProjectError(f"{where}: expected a number, found {value!r}")


def _strings(value: Any, where: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return tuple(shlex.split(value))
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return tuple(value)
    raise ProjectError(f"{where}: expected a list of strings")


def _blobs_declared(root: Path, report: dict[str, Any]) -> bool:
    """A tree declares blob decoding by `[report] blobs_decoded = true` or a `blobs-decoded` Makefile target."""
    if "blobs_decoded" in report:
        if report["blobs_decoded"] is not True:
            raise ProjectError(f"{FILE_NAME}: report.blobs_decoded is true or left out")
        return True
    makefile = root / "Makefile"
    return makefile.is_file() and bool(BLOBS_TARGET.search(makefile.read_text(encoding="utf-8", errors="replace")))


def _languages(head: dict[str, Any]) -> tuple[str, ...]:
    """The `[project] languages` list. Every language it names is installed, or the project is refused."""
    if "languages" not in head:
        return ()
    value = head["languages"]
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ProjectError(f"{FILE_NAME}: project.languages is a list of language names")
    for name in value:
        language.load(name)
    return tuple(value)


def find_root(start: Path) -> Path:
    here = start.resolve()
    for folder in (here, *here.parents):
        if (folder / FILE_NAME).is_file():
            return folder
    raise ProjectError(f"no {FILE_NAME} in {start} or a folder above it")


PACKED_KEYS = ("name", "rnc", "at", "size", "vram", "code")


def _packed(raw: dict[str, Any], where: str) -> PackedSegment:
    wrong = sorted(set(raw) ^ set(PACKED_KEYS))
    if wrong or not isinstance(raw["code"], bool):
        keys = ", ".join(PACKED_KEYS)
        raise ProjectError(f"{where}: an rnc segment takes exactly {keys}, with code = true or false")
    numbers = {key: _int(raw[key], f"{where}.segment.{key}") for key in ("rnc", "at", "size", "vram")}
    if numbers["rnc"] < 0 or numbers["at"] < 0 or numbers["size"] <= 0:
        raise ProjectError(f"{where}: an rnc segment needs rnc and at of 0 or more and a size above 0")
    return PackedSegment(name=str(raw["name"]), code=raw["code"], **numbers)


def load(root: Path) -> Project:
    path = root / FILE_NAME
    if not path.is_file():
        raise ProjectError(f"no {FILE_NAME} in {root}")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    head = data.get("project", {})
    if "plugin" in head:
        raise ProjectError(f"{FILE_NAME}: project.plugin is not a key, name the console as project.console")
    if "console" not in head:
        raise ProjectError(f"{FILE_NAME}: project.console is required")
    shared_image = str(data.get("build", {}).get("image", ""))
    versions: list[Version] = []
    for i, raw in enumerate(data.get("version", [])):
        where = f"version[{i}]"
        if "name" not in raw or "dump" not in raw:
            raise ProjectError(f"{where}: name and dump are required")
        segments = tuple(
            Segment(
                name=str(s["name"]),
                rom=_int(s["rom"], f"{where}.segment.rom"),
                end=_int(s["end"], f"{where}.segment.end"),
                vram=_int(s["vram"], f"{where}.segment.vram"),
                code=bool(s.get("code", True)),
            )
            for s in raw.get("segment", [])
            if "rnc" not in s
        )
        packed = tuple(_packed(s, where) for s in raw.get("segment", []) if "rnc" in s)
        versions.append(
            Version(
                name=str(raw["name"]),
                dump=(root / str(raw["dump"])),
                hash=str(raw.get("hash", "")).lower(),
                program=str(raw.get("program", "")),
                segments=segments,
                packed=packed,
                image=str(raw.get("image", shared_image)),
                facts=tuple(
                    (str(k), str(v)) for k, v in raw.items() if k not in VERSION_KEYS and isinstance(v, str | int)
                ),
            )
        )
    if not versions:
        raise ProjectError(f"{FILE_NAME}: at least one [[version]] is required")
    tool = data.get("toolchain", {})
    scheme = data.get("scheme", {})
    known = {f for f in Scheme.__dataclass_fields__}
    unknown = sorted(set(scheme) - known)
    if unknown:
        raise ProjectError(f"{FILE_NAME}: scheme keys {', '.join(unknown)} are not known")
    host = data.get("host", {})
    env_runner = os.environ.get("CAKEUNBAKE_RUNNER", "")
    report = data.get("report", {})
    if bool(report.get("elf")) != bool(report.get("map")):
        raise ProjectError(f"{FILE_NAME}: report.elf and report.map are set together or not at all")
    return Project(
        root=root,
        name=str(head.get("name", root.name)),
        console=str(head["console"]),
        languages=_languages(head),
        versions=versions,
        src=root / str(head.get("src", "src")),
        include=[root / p for p in head.get("include", ["include"])],
        asm=root / str(head.get("asm", "asm")),
        build=root / str(head.get("build", "build")),
        toolchain=Toolchain(
            family=str(tool.get("family", "")),
            cc=_strings(tool.get("cc"), "toolchain.cc"),
            cflags=_strings(tool.get("cflags"), "toolchain.cflags"),
            cxx=_strings(tool.get("cxx"), "toolchain.cxx"),
            cxxflags=_strings(tool.get("cxxflags"), "toolchain.cxxflags"),
            assembler=_strings(tool.get("as"), "toolchain.as"),
            asflags=_strings(tool.get("asflags"), "toolchain.asflags"),
        ),
        scheme=Scheme(**{k: str(v) for k, v in scheme.items()}),
        guard=dict(data.get("guard", {})),
        runner=tuple(shlex.split(env_runner)) if env_runner else _strings(host.get("runner"), "host.runner"),
        readme=(root / str(report["readme"])) if "readme" in report else root / "README.md",
        map_version=str(report.get("map_version", versions[0].name)),
        map_link=str(report.get("map_link", "")),
        map_repo=str(report.get("map_repo", "")),
        title=str(head.get("title", head.get("name", root.name))),
        proof=_strings(data.get("proof", {}).get("command"), "proof.command"),
        docs_dir=str(report.get("docs_dir", "docs/Artifacts")),
        platform=str(report.get("platform", "")),
        restoration_link=str(report.get("restoration_link", "")),
        restoration_image=str(report.get("restoration_image", "")),
        restoration_alt=str(report.get("restoration_alt", "")),
        dependencies=tuple((str(d[0]), str(d[1])) for d in report.get("dependencies", [])),
        elf=str(report.get("elf", "")),
        link_map=str(report.get("map", "")),
        skip_objects=_strings(report.get("skip_objects"), "report.skip_objects"),
        blobs_declared=_blobs_declared(root, report),
    )
