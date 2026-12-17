"""The console plugin seam.

A plugin holds only what one console makes different: how a dump unpacks into a program, the ABI, how the
toolchain of each compiler family is invoked, the names of the console SDK and the hash of record. Everything
else (the dig, the map, the split, the build, the proof, the recipes and the guardrails) is the core.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import import_module
from importlib.metadata import entry_points
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from cakeunbake.project import Toolchain, Version

if TYPE_CHECKING:
    from cakeunbake.dig.base import Reader
    from cakeunbake.program import Program

BUILTIN = {"n64": "cakeunbake.plugins.n64", "ps2": "cakeunbake.plugins.ps2"}


class PluginError(ValueError):
    """A plugin that cannot be found, or a dump a plugin refuses."""


@dataclass(frozen=True)
class Abi:
    name: str
    processor: str
    little: bool
    pointer_bits: int
    register_bits: int


@dataclass(frozen=True)
class Library:
    """One library of a console SDK: the clean folder its units go to, and how its names and paths read."""

    folder: str
    names: tuple[str, ...] = ()
    patterns: tuple[str, ...] = ()
    path_marks: tuple[str, ...] = ()

    def owns_name(self, name: str) -> bool:
        return name in self.names or any(re.match(p, name) for p in self.patterns)

    def owns_path(self, path: str) -> bool:
        return any(mark in path for mark in self.path_marks)


class Plugin:
    """The base every console plugin extends. Subclasses set the class fields and implement `unpack` and `header`.

    `report_kind` names the cart kind of the progress report: empty for a cartridge, `disc` for a program read
    from a disc.
    """

    name = ""
    title = ""
    hash_algorithm = "sha256"
    abi = Abi("", "", True, 32, 32)
    families: ClassVar[dict[str, tuple[str, ...]]] = {}
    asflags: tuple[str, ...] = ()
    libraries: tuple[Library, ...] = ()
    source_suffixes = (".c", ".cpp", ".cc", ".cxx", ".s", ".S")
    report_kind = ""

    def unpack(self, dump: bytes, version: Version) -> Program:
        raise NotImplementedError

    def header(self, version: Version, program: Program, title: str) -> dict[str, Any]:
        """The header block of the image for the progress cart: its byte count under `bytes` and its parsed
        fields, never its bytes. `title` is the project title, for an image that names no title of its own."""
        raise PluginError(f"the {self.name} plugin writes no report header")

    def readers(self) -> list[Reader]:
        """Dig readers that only this console needs, run after the core readers."""
        return []

    def digest(self, data: bytes) -> str:
        return hashlib.new(self.hash_algorithm, data).hexdigest()

    def image_name(self, version: Version, program: Program) -> str:
        """The file name of the rebuilt image under `build/<version>/`."""
        return f"{version.name}.bin"

    def assemble_argv(self, toolchain: Toolchain, source: Path, output: Path, includes: Sequence[Path]) -> list[str]:
        if not toolchain.assembler:
            raise PluginError("the project names no assembler: set [toolchain] as in cakeunbake.toml")
        return [
            *toolchain.assembler,
            *self.asflags,
            *toolchain.asflags,
            *(f"-I{p}" for p in includes),
            "-o",
            str(output),
            str(source),
        ]

    def compile_argv(
        self, toolchain: Toolchain, source: Path, output: Path, includes: Sequence[Path], cxx: bool = False
    ) -> list[str]:
        cc = toolchain.cxx if cxx and toolchain.cxx else toolchain.cc
        if not cc:
            raise PluginError("the project names no compiler: set [toolchain] cc in cakeunbake.toml")
        flags = self.families.get(toolchain.family, ())
        extra = toolchain.cxxflags if cxx else toolchain.cflags
        return [*cc, *flags, *extra, *(f"-I{p}" for p in includes), "-c", str(source), "-o", str(output)]

    def library_of_name(self, name: str) -> str | None:
        """The SDK folder a function of this name belongs to, or None for a game function."""
        return next((lib.folder for lib in self.libraries if lib.owns_name(name)), None)

    def library_of_path(self, path: str) -> str | None:
        """The clean path a library unit takes in the tree, or None for game source."""
        clean = path.replace("\\", "/")
        for lib in self.libraries:
            if lib.owns_path(clean):
                mark = next(m for m in lib.path_marks if m in clean)
                rest = clean.split(mark, 1)[1]
                while rest.startswith(("../", "./", "/")):
                    rest = rest.split("/", 1)[1]
                return f"{lib.folder}/{rest}"
        return None


def available() -> list[str]:
    names = set(BUILTIN)
    names.update(ep.name for ep in entry_points(group="cakeunbake.plugins"))
    return sorted(names)


def load(name: str) -> Plugin:
    for ep in entry_points(group="cakeunbake.plugins"):
        if ep.name == name:
            found = ep.load()
            if isinstance(found, Plugin):
                return found
    if name in BUILTIN:
        module = import_module(BUILTIN[name])
        plugin = module.plugin
        if isinstance(plugin, Plugin):
            return plugin
    raise PluginError(f"no plugin named {name}: the plugins are {', '.join(available())}")


_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def c_identifier(name: str) -> bool:
    return bool(_IDENT.match(name))
