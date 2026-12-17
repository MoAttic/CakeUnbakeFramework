"""The recipe steps, their status read from the tree, and how each one applies."""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from cakeunbake.guard.source import language
from cakeunbake.phase1.model import Symbol, Unit, read_symbols, read_units, write_symbols, write_units
from cakeunbake.plugin import c_identifier
from cakeunbake.project import Project

OPS = ("name", "type", "move", "split", "struct")
DEFAULT_RECIPE = Path("recipes") / "main.toml"


class RecipeError(ValueError):
    """A step the recipe cannot read or cannot apply."""


@dataclass(frozen=True)
class Step:
    op: str
    fields: dict[str, Any] = field(default_factory=dict)

    def get(self, key: str) -> str:
        value = self.fields.get(key)
        if value is None:
            raise RecipeError(f"step {self.op} needs {key}")
        return str(value)

    def describe(self) -> str:
        if self.op == "struct":
            return f"struct {self.get('name')} in {self.get('header')}"
        if self.op == "split":
            return f"split {self.get('unit')} at {self.get('at')} into {self.get('to')}"
        return f"{self.op} {self.get('from')} to {self.get('to')}"


def load(path: Path) -> list[Step]:
    if not path.is_file():
        return []
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    steps = []
    for i, raw in enumerate(data.get("step", [])):
        op = raw.get("op")
        if op not in OPS:
            raise RecipeError(f"{path.name} step {i}: op must be one of {', '.join(OPS)}")
        steps.append(Step(op, {k: v for k, v in raw.items() if k != "op"}))
    return steps


def _toml_value(value: Any) -> str:
    if isinstance(value, int):
        return f"0x{value:08x}" if value > 0xFFFF else str(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    text = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{text}"'


def append(path: Path, step: Step) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["", "[[step]]", f'op = "{step.op}"', *(f"{k} = {_toml_value(v)}" for k, v in step.fields.items())]
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    path.write_text(
        existing.rstrip("\n") + ("\n" if existing else "") + "\n".join(lines).lstrip("\n") + "\n", encoding="utf-8"
    )


def source_files(project: Project) -> list[Path]:
    out: list[Path] = []
    for root in (project.src, *project.include):
        if root.is_dir():
            out.extend(p for p in sorted(root.rglob("*")) if p.is_file() and language(p.name))
    return out


_LITERAL = re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'')


def rename_tokens(text: str, old: str, new: str) -> tuple[str, int]:
    """Rename a whole token outside string and character literals. Returns the text and the count."""
    pattern = re.compile(r"(?<![\w$])" + re.escape(old) + r"(?![\w$])")
    out: list[str] = []
    count = 0
    last = 0
    for literal in _LITERAL.finditer(text):
        chunk, n = pattern.subn(new, text[last : literal.start()])
        out.append(chunk)
        out.append(literal.group(0))
        count += n
        last = literal.end()
    chunk, n = pattern.subn(new, text[last:])
    out.append(chunk)
    return "".join(out), count + n


def _token_present(project: Project, token: str) -> bool:
    pattern = re.compile(r"(?<![\w$])" + re.escape(token) + r"(?![\w$])")
    return any(
        pattern.search(_LITERAL.sub("", p.read_text(encoding="utf-8", errors="replace"))) for p in source_files(project)
    )


def _maps(project: Project) -> list[tuple[Path, list[Unit], list[Symbol]]]:
    out = []
    for version in project.versions:
        folder = project.version_dir(version.name)
        out.append((folder, read_units(folder), read_symbols(folder)))
    return out


def _stem(path: str) -> str:
    root, suffix = os.path.splitext(path)
    return root if suffix else path


def status(project: Project, step: Step) -> str:
    """applied, pending, or blocked with the reason."""
    maps = _maps(project)
    if step.op == "name":
        old, new = step.get("from"), step.get("to")
        in_maps = any(s.name == old for _, _, symbols in maps for s in symbols)
        new_in_maps = any(s.name == new for _, _, symbols in maps for s in symbols)
        if not in_maps and not _token_present(project, old):
            return "applied" if new_in_maps or _token_present(project, new) else "blocked: neither name is in the tree"
        if not c_identifier(new):
            return f"blocked: {new} is no C identifier"
        if new_in_maps:
            return f"blocked: {new} already names another symbol"
        return "pending"
    if step.op == "type":
        old, new = step.get("from"), step.get("to")
        if _token_present(project, old):
            return "pending" if c_identifier(new) else f"blocked: {new} is no C identifier"
        return "applied" if _token_present(project, new) else "blocked: neither name is in the tree"
    if step.op == "move":
        old, new = step.get("from"), step.get("to")
        has_old = any(u.path == old for _, units, _ in maps for u in units)
        has_new = any(u.path == new for _, units, _ in maps for u in units)
        if has_old:
            return f"blocked: {new} is already a unit" if has_new else "pending"
        return "applied" if has_new else f"blocked: no unit {old}"
    if step.op == "split":
        unit, at, new = step.get("unit"), int(step.get("at"), 0), step.get("to")
        if any(u.path == new and u.start == at for _, units, _ in maps for u in units):
            return "applied"
        if any(u.path == unit and u.start < at < u.end for _, units, _ in maps for u in units):
            return "pending"
        return f"blocked: no unit {unit} holds 0x{at:08x}"
    if step.op == "struct":
        header = project.root / step.get("header")
        text = header.read_text(encoding="utf-8") if header.is_file() else ""
        return "applied" if struct_text(step) in text else "pending"
    raise RecipeError(f"unknown op {step.op}")


def struct_text(step: Step) -> str:
    name = step.get("name")
    fields = step.fields.get("fields", [])
    if not isinstance(fields, list) or not all(isinstance(f, str) for f in fields):
        raise RecipeError(f"struct {name}: fields is a list of declarations")
    body = "".join(f"    {f.strip()}\n" for f in fields)
    return f"typedef struct {name} {{\n{body}}} {name};\n"


def _guard_name(header: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "_", os.path.basename(header)).upper()


def apply(project: Project, step: Step) -> list[Path]:
    """Apply one pending step. Returns the files it wrote."""
    touched: list[Path] = []
    maps = _maps(project)
    if step.op in ("name", "type"):
        old, new = step.get("from"), step.get("to")
        if step.op == "name":
            for folder, _units, symbols in maps:
                if any(s.name == old for s in symbols):
                    named = [
                        Symbol(new if s.name == old else s.name, s.address, s.size, s.kind, s.unit) for s in symbols
                    ]
                    write_symbols(folder, named)
                    touched.append(folder / "symbols.tsv")
        for path in source_files(project):
            text = path.read_text(encoding="utf-8")
            renamed, count = rename_tokens(text, old, new)
            if count:
                path.write_text(renamed, encoding="utf-8")
                touched.append(path)
    elif step.op == "move":
        old, new = step.get("from"), step.get("to")
        for folder, units, symbols in maps:
            if any(u.path == old for u in units):
                write_units(
                    folder, [Unit(new if u.path == old else u.path, u.region, u.start, u.end, u.kind) for u in units]
                )
                write_symbols(
                    folder,
                    [Symbol(s.name, s.address, s.size, s.kind, new if s.unit == old else s.unit) for s in symbols],
                )
                touched += [folder / "units.tsv", folder / "symbols.tsv"]
        touched += _move_files(project, _stem(old), _stem(new))
    elif step.op == "split":
        unit_path, at, new = step.get("unit"), int(step.get("at"), 0), step.get("to")
        for folder, units, symbols in maps:
            out: list[Unit] = []
            changed = False
            for u in units:
                if u.path == unit_path and u.start < at < u.end:
                    out += [Unit(u.path, u.region, u.start, at, u.kind), Unit(new, u.region, at, u.end, u.kind)]
                    changed = True
                else:
                    out.append(u)
            if changed:
                write_units(folder, out)
                moved = [
                    Symbol(
                        s.name, s.address, s.size, s.kind, new if s.unit == unit_path and s.address >= at else s.unit
                    )
                    for s in symbols
                ]
                write_symbols(folder, moved)
                touched += [folder / "units.tsv", folder / "symbols.tsv"]
    elif step.op == "struct":
        header = project.root / step.get("header")
        name = step.get("name")
        block = struct_text(step)
        text = header.read_text(encoding="utf-8") if header.is_file() else ""
        existing = re.compile(
            r"typedef\s+struct\s+" + re.escape(name) + r"\s*\{.*?\}\s*" + re.escape(name) + r"\s*;\n?", re.S
        )
        if existing.search(text):
            text = existing.sub(lambda _m: block, text, count=1)
        elif text:
            guard_end = text.rfind("#endif")
            text = text[:guard_end] + block + "\n" + text[guard_end:] if guard_end >= 0 else text + "\n" + block
        else:
            guard = _guard_name(step.get("header"))
            text = f"#ifndef {guard}\n#define {guard}\n\n{block}\n#endif\n"
        header.parent.mkdir(parents=True, exist_ok=True)
        header.write_text(text, encoding="utf-8")
        touched.append(header)
    return touched


def _move_files(project: Project, old_stem: str, new_stem: str) -> list[Path]:
    touched: list[Path] = []
    moves: list[tuple[Path, Path]] = []
    for root in (project.src, *project.include):
        folder = root / os.path.dirname(old_stem)
        if not folder.is_dir():
            continue
        base = os.path.basename(old_stem)
        for path in sorted(folder.iterdir()):
            if path.is_file() and os.path.splitext(path.name)[0] == base:
                moves.append((path, root / f"{new_stem}{path.suffix}"))
    for source, target in moves:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = source.with_name(source.name + ".moving")
        source.rename(temp)
        temp.rename(target)
        touched += [source, target]
    for header_old, header_new in [(s, t) for s, t in moves if s.suffix in (".h", ".hpp")]:
        old_rel = f"{old_stem}{header_old.suffix}"
        new_rel = f"{new_stem}{header_new.suffix}"
        targets = {old_rel: new_rel, os.path.basename(old_rel): os.path.basename(new_rel)}
        for path in source_files(project):
            text = path.read_text(encoding="utf-8")
            updated = rewrite_includes(text, targets)
            if updated != text:
                path.write_text(updated, encoding="utf-8")
                touched.append(path)
    return touched


_INCLUDE = re.compile(r'(#\s*include\s*")([^"]*)(")')


def rewrite_includes(text: str, targets: dict[str, str]) -> str:
    """Point every quoted include that names a moved header at its new path."""

    def one(match: re.Match[str]) -> str:
        return match.group(1) + targets.get(match.group(2), match.group(2)) + match.group(3)

    return _INCLUDE.sub(one, text)
