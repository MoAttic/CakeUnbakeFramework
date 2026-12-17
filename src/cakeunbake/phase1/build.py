"""The build command: rebuild the image of a version from its tree.

Every unit's generated assembly is assembled and laid at its address. Every unit with source under `src/` is
compiled (C, C++) or assembled (hand written assembly) through the plugin's toolchain, behind the host runner and
the content cache. Each function of the object is placed at its mapped address and compared with the original:

- exact: the bytes are equal, every reference resolved and no cheat touches its source;
- fuzzy: source exists for it and its bytes differ, a reference did not resolve or a cheat touches it;
- unmatched: no source defines it yet, so it stands as generated assembly.

An exact function's bytes go into the image. The image therefore always rebuilds to the hash of record while the
progress counts what the source proves.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from cakeunbake import host, tsv
from cakeunbake.binary.asm import assemble
from cakeunbake.binary.elf import Elf
from cakeunbake.binary.mips import mask_relocated, similarity
from cakeunbake.cache import Store, file_digest, key
from cakeunbake.guard.cheats import taints
from cakeunbake.phase1.link import link_object
from cakeunbake.phase1.model import Symbol, Unit, read_symbols, read_units
from cakeunbake.phase1.split import asm_path
from cakeunbake.plugin import Plugin
from cakeunbake.program import Program
from cakeunbake.project import Project, Version

FUNCTION_COLUMNS = ("name", "address", "size", "unit", "state", "score", "source", "reason")
C_SUFFIXES = (".c", ".cpp", ".cc", ".cxx")
ASM_SUFFIXES = (".s", ".S")


class BuildError(RuntimeError):
    """A unit the build cannot lay down."""


@dataclass(frozen=True)
class FunctionResult:
    name: str
    address: int
    size: int
    unit: str
    state: str
    score: float
    source: str = ""
    reason: str = ""


@dataclass
class BuildResult:
    version: str
    image: Path
    functions: list[FunctionResult] = field(default_factory=list)
    data_exact: list[tuple[int, int]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def count(self, state: str) -> int:
        return sum(1 for f in self.functions if f.state == state)

    def lines(self) -> list[str]:
        total = len(self.functions)
        return [
            f"build {self.version}: {self.image.name}, {total} functions: exact {self.count('exact')}, "
            f"fuzzy {self.count('fuzzy')}, unmatched {self.count('unmatched')}",
            *(f"  note: {n}" for n in self.notes),
        ]


def source_for(project: Project, unit: Unit) -> Path | None:
    """The tracked source of a unit: `src/<stem>` with a C, C++ or assembly suffix."""
    for suffix in (*C_SUFFIXES, *ASM_SUFFIXES):
        path = project.src / f"{unit.stem}{suffix}"
        if path.is_file():
            return path
    return None


def _headers_digest(project: Project) -> str:
    digest = hashlib.sha256()
    for root in (project.src, *project.include):
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            if path.is_file() and path.suffix in (".h", ".hpp", ".inc", ".hh"):
                digest.update(str(path.relative_to(project.root)).encode() + b"\0")
                digest.update(path.read_bytes())
    return digest.hexdigest()


def _tool_digests(argv: list[str], skip: set[str]) -> list[str]:
    out = []
    for word in argv:
        if word in skip:
            continue
        path = Path(word)
        found = path if path.is_file() else (Path(p) if (p := shutil.which(word)) else None)
        if found is not None and found.is_file():
            out.append(file_digest(found))
    return out


def compile_source(project: Project, plugin: Plugin, source: Path, store: Store, headers: str) -> bytes:
    """The object bytes of one source file, from the cache or from the toolchain behind the host runner."""
    work = project.state_dir / "tmp"
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as temp:
        output = Path(temp) / "unit.o"
        includes = [p for p in project.include if p.is_dir()]
        if source.suffix in ASM_SUFFIXES:
            argv = plugin.assemble_argv(project.toolchain, source, output, includes)
        else:
            argv = plugin.compile_argv(project.toolchain, source, output, includes, cxx=source.suffix != ".c")
        shape = [("<source>" if w == str(source) else "<output>" if w == str(output) else w) for w in argv]
        name = key(
            "object", plugin.name, shape, source.read_bytes(), headers, _tool_digests(argv, {str(source), str(output)})
        )
        cached = store.get(name)
        if cached is not None:
            return cached
        host.run(argv, project.runner, cwd=project.root)
        if not output.is_file():
            raise BuildError(f"{source.name}: the toolchain wrote no object")
        data = output.read_bytes()
        store.put(name, data)
        return data


def _relative(project: Project, path: Path) -> str:
    return str(path.relative_to(project.root))


def build_version(project: Project, plugin: Plugin, version: Version, program: Program) -> BuildResult:
    version_dir = project.version_dir(version.name)
    units = read_units(version_dir)
    symbols = read_symbols(version_dir)
    if not units:
        raise BuildError(f"version {version.name} has no units.tsv: run cakeunbake map")
    image = bytearray(program.data)
    for unit in units:
        if unit.kind not in ("code", "data"):
            continue
        path = asm_path(project.asm, version.name, unit)
        if not path.is_file():
            raise BuildError(f"{_relative(project, path)} is missing: run cakeunbake split")
        built = assemble(path.read_text(encoding="utf-8"), program.little, name=path.name).section(unit.region)
        if len(built) != unit.end - unit.start:
            raise BuildError(f"{path.name} assembles to {len(built)} bytes for a unit of {unit.end - unit.start}")
        offset = program.offset_of(unit.start)
        if offset is None:
            raise BuildError(f"unit {unit.path} lies in no region with bytes")
        image[offset : offset + len(built)] = built
    image_path = project.build / version.name / plugin.image_name(version, program)
    result = BuildResult(version.name, image_path)
    by_name = {s.name: s.address for s in symbols}
    store = Store.for_project(project.state_dir)
    headers = _headers_digest(project)
    functions_by_unit: dict[str, list[Symbol]] = {}
    for symbol in symbols:
        if symbol.kind == "func":
            functions_by_unit.setdefault(symbol.unit, []).append(symbol)
    for unit in units:
        members = functions_by_unit.get(unit.path, [])
        source = source_for(project, unit)
        if source is None:
            result.functions.extend(
                FunctionResult(s.name, s.address, s.size, unit.path, "unmatched", 0.0) for s in members
            )
            continue
        rel = _relative(project, source)
        obj = Elf.parse(compile_source(project, plugin, source, store, headers))
        linked = link_object(obj, by_name, program)
        result.data_exact.extend(linked.data_exact)
        result.notes.extend(f"{rel}: {n}" for n in linked.notes)
        tainted = taints(source.read_text(encoding="utf-8", errors="replace")) if source.suffix in C_SUFFIXES else {}
        for symbol in members:
            placed = linked.functions.get(symbol.name)
            if placed is None:
                result.functions.append(
                    FunctionResult(symbol.name, symbol.address, symbol.size, unit.path, "unmatched", 0.0, rel)
                )
                continue
            original = program.read(symbol.address, symbol.size)
            reasons = [f"unresolved {u}" for u in placed.unresolved] + tainted.get(symbol.name, [])
            if placed.data == original and not reasons:
                offset = program.offset_of(symbol.address)
                assert offset is not None
                image[offset : offset + symbol.size] = placed.data
                result.functions.append(
                    FunctionResult(symbol.name, symbol.address, symbol.size, unit.path, "exact", 1.0, rel)
                )
                continue
            mine = mask_relocated(placed.data, placed.relocated, program.little) if placed.unresolved else placed.data
            theirs = mask_relocated(original, placed.relocated, program.little) if placed.unresolved else original
            score = min(similarity(mine, theirs, program.little), 0.999)
            if len(placed.data) != len(original):
                reasons.insert(0, f"size {len(placed.data)} for {len(original)}")
            elif placed.data != original:
                reasons.insert(0, "bytes differ")
            result.functions.append(
                FunctionResult(
                    symbol.name, symbol.address, symbol.size, unit.path, "fuzzy", score, rel, "; ".join(reasons)
                )
            )
    image_path.parent.mkdir(parents=True, exist_ok=True)
    image_path.write_bytes(bytes(image))
    tsv.write(
        image_path.parent / "functions.tsv",
        FUNCTION_COLUMNS,
        [
            (f.name, f"0x{f.address:08x}", f.size, f.unit, f.state, f"{f.score:.3f}", f.source, f.reason)
            for f in sorted(result.functions, key=lambda f: f.address)
        ],
    )
    (image_path.parent / "data-exact.json").write_text(json.dumps(sorted(result.data_exact)) + "\n", encoding="utf-8")
    return result
