"""The report command: progress.json, the README progress block, and in the docs folder map-<v>.json,
report-<v>.json and overview-<v>.svg.

Every figure is read from what the build measured (`build/<v>/functions.tsv`, `data-exact.json`, `verify.json`)
and from the map. A function counts exact, fuzzy or unmatched as the build judged it, except that a function the
build calls exact counts fuzzy while its body or a repo struct it names is not clean source (a cheat, a machine
name, a decompiler temporary, a View struct, a header pad struct or a placeholder field). It keeps its score, so a
byte exact dirty function reads about 100 percent fuzzy. Code bytes follow their functions.
Data bytes count exact only where a placed object's data section equals the original.

progress.json is schema 2: one cart per version with the `code`, `data` and `functions` it holds (`matched` is
exact and fuzzy together), the `blobs` no code, data or compressed block covers, and the parsed `header` block the
plugin reads. `code.packed` and `data.packed` are the parts of the code and data held only compressed in the image:
they count as code and data, but their bytes are not bytes of the ROM, so sums over the ROM leave them out.
`packed_rom` is the ROM bytes of the compressed blocks, each credited exact and fuzzy in the proportion of its unpacked
bytes. `blobs.decoded` counts bytes an encoder writes again exactly, and `blobs.estimate` the bytes only a decoder or
token replay accepted.

map-<v>.json is schema 1: every function as `[name, offset, size, percent, path, line]`, and the data and header
spans by file offset. A tree that names `[report] elf` and `map` has its linked ELF and link map read instead: they give
the units, symbols, functions and exact data directly (see `phase1/linked.py`). A tree with its own build writes
`functions.tsv` and `data-exact.json` in these columns, and the report reads them the same way. A tree that claims
phase 0 and has neither file yet reports no functions and no exact data.
`build/<v>/blobs-decoded.json` lists decoded blob spans as `{start, end, name, kind, exact}` objects by file offset.
They are cut to the bytes no header, code or data covers, exact spans first, and fill the map `blobs` as
`[name, start, size, kind]`. A tree that declares blob decoding must have the file for every version.
A tree that does not may leave it out.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cakeunbake.guard.cheats import TaintCache
from cakeunbake.guard.lint import tree_cache
from cakeunbake.guard.readme import KOFI
from cakeunbake.guard.source import definitions, strip
from cakeunbake.phase1.grade import grade
from cakeunbake.phase1.linked import read_linked
from cakeunbake.phase1.model import MEASURED_COLUMNS, read_table, read_units, units_path
from cakeunbake.plugin import ConsolePlugin
from cakeunbake.program import Program
from cakeunbake.project import Project, ProjectError, Version

START = "<!-- progress -->"
END = "<!-- /progress -->"
ROWS, CELLS = 12, 180
STATES = ("exact", "fuzzy", "unmatched")


def _floor_pct(part: int, total: int) -> float:
    return (10000 * int(part) // int(total)) / 100 if total else 0.0


def bar(exact: int, reach: int, total: int, width: int = 20) -> str:
    if total <= 0:
        return "░" * width
    solid = max(0, min(width, (int(exact) * width) // int(total)))
    reach_cells = max(solid, min(width, (int(reach) * width) // int(total)))
    partial = reach_cells - solid
    return "█" * solid + "▒" * partial + "░" * (width - solid - partial)


def row(label: str, width: int, exact: int, reach: int, total: int, unit: str = "") -> str:
    percent = _floor_pct(exact, total)
    fuzzy = _floor_pct(reach, total)
    suffix = f" (~{fuzzy:.2f}%)" if fuzzy != percent else ""
    tail = f" {unit}" if unit else ""
    return f"{label.ljust(width)} [{bar(exact, reach, total)}]  {percent:5.2f}%{suffix}  {exact:,} of {total:,}{tail}"


@dataclass(frozen=True)
class UnitFunction:
    name: str
    address: int
    size: int
    unit: str
    state: str
    score: float
    source: str


@dataclass(frozen=True)
class Measured:
    cart: dict[str, Any]
    functions: list[list[Any]]
    blobs: list[list[Any]]
    spans: dict[str, list[tuple[int, int]]]
    data_spans: list[tuple[int, int]]
    unit_functions: list[UnitFunction]
    unit_paths: list[str]


def merge(ranges: list[tuple[int, int]], floor: int = 0) -> list[tuple[int, int]]:
    """The ranges sorted and joined where they touch, each cut to start at `floor` or later."""
    out: list[tuple[int, int]] = []
    for a, b in sorted((max(a, floor), b) for a, b in ranges):
        if a >= b:
            continue
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _subtract(spans: list[tuple[int, int]], cut: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The spans with every byte of the merged, sorted `cut` ranges removed."""
    out: list[tuple[int, int]] = []
    for a, b in spans:
        for c, d in cut:
            if d <= a or c >= b:
                continue
            if c > a:
                out.append((a, c))
            a = max(a, d)
            if a >= b:
                break
        if a < b:
            out.append((a, b))
    return out


def _offset(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProjectError(f"{where} must be an integer ROM byte offset, got {value!r}")
    return value


@dataclass(frozen=True)
class Decoded:
    """The decoded blob entries `[name, start, size, kind]`, apart by how far they are proven."""

    exact: list[list[Any]]
    estimate: list[list[Any]]


def _entry(item: Any, where: str) -> tuple[int, int, str, str, bool]:
    if not isinstance(item, dict):
        raise ProjectError(f"{where} must be an object")
    missing = [k for k in ("start", "end", "name", "kind", "exact") if k not in item]
    if missing:
        raise ProjectError(f"{where} lacks {', '.join(missing)}")
    start, end = _offset(item["start"], where), _offset(item["end"], where)
    name, kind, exact = item["name"], item["kind"], item["exact"]
    if not isinstance(name, str) or not name or not isinstance(kind, str) or not kind:
        raise ProjectError(f"{where} needs a non empty name and kind")
    if not isinstance(exact, bool):
        raise ProjectError(f"{where} needs exact true or false")
    if end < start:
        raise ProjectError(f"{where} ends before it starts")
    return start, end, name, kind, exact


def _joined(entries: list[list[Any]]) -> list[list[Any]]:
    """The entries in ROM order, neighbours of one name and kind joined."""
    out: list[list[Any]] = []
    for e in sorted(entries, key=lambda e: (e[1], e[0])):
        last = out[-1] if out else None
        if last and last[0] == e[0] and last[3] == e[3] and last[1] + last[2] == e[1]:
            last[2] += e[2]
        else:
            out.append(e)
    return out


def read_decoded(path: Path, head: int, rom_size: int, taken: list[tuple[int, int]]) -> Decoded:
    """The decoded blob entries of `blobs-decoded.json`, or none when the file is absent.

    Each entry is an object with `start`, `end`, `name`, `kind` and `exact`, by ROM byte offset. Every span is clamped
    to [head, rom_size], cut by the merged `taken` ranges (code and data) and by the spans claimed before it, exact
    entries first, so no decoded byte overlaps another region or counts twice.
    """
    if not path.is_file():
        return Decoded([], [])
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ProjectError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(raw, list):
        raise ProjectError(f"{path} must be a JSON list of objects")
    entries = [_entry(item, f"{path} entry {i}") for i, item in enumerate(raw)]
    out: dict[bool, list[list[Any]]] = {True: [], False: []}
    claimed = list(taken)
    for start, end, name, kind, exact in sorted(entries, key=lambda e: not e[4]):
        pieces = _subtract(merge([(start, min(end, rom_size))], head), claimed)
        out[exact].extend([name, a, b - a, kind] for a, b in pieces)
        claimed = merge([*claimed, *pieces])
    return Decoded(_joined(out[True]), _joined(out[False]))


def _bucket(exact: int, fuzzy: int, total: int) -> dict[str, int]:
    return {"matched": exact + fuzzy, "total": total, "exact": exact, "fuzzy": fuzzy}


def _required(path: Path, what: str) -> Path:
    if not path.is_file():
        raise ProjectError(f"{path} is not there: run cakeunbake build or the tree's own build to write {what}")
    return path


class _Lines:
    """The line of each function definition in a tracked source, read once per file."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.files: dict[str, dict[str, int]] = {}

    def of(self, source: str, name: str) -> int:
        if source not in self.files:
            path = self.root / source
            text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
            self.files[source] = {d.name: d.line for d in definitions(strip(text)) if d.body}
        return self.files[source].get(name, 0)


class MeasureCache:
    """What every version of one report run shares: the clean source taints and the function lines per source."""

    def __init__(self, root: Path, taints: TaintCache) -> None:
        self.taints = taints
        self.lines = _Lines(root)


def _overlap(a: int, b: int, spans: list[tuple[int, int]]) -> int:
    """The bytes of [a, b) that the spans cover."""
    return sum(max(0, min(b, d) - max(a, c)) for c, d in spans)


def _packed_rom(
    program: Program, rom_spans: list[tuple[int, int]], functions: list[UnitFunction], data_exact: list[tuple[int, int]]
) -> dict[str, int]:
    """The ROM bytes of the compressed blocks, each credited in the proportion of its unpacked bytes that match."""
    out = {"exact": 0, "fuzzy": 0, "total": 0}
    for start, end in rom_spans:
        total = exact = fuzzy = 0
        for p in program.packed:
            if not start <= p.region.offset < end:
                continue
            total += p.region.size
            if p.region.code:
                exact += sum(f.size for f in functions if f.state == "exact" and p.region.holds(f.address))
                fuzzy += sum(f.size for f in functions if f.state == "fuzzy" and p.region.holds(f.address))
            else:
                exact += _overlap(p.region.vaddr, p.region.end, data_exact)
        if total == 0:
            raise ProjectError(f"the compressed block at 0x{start:x} holds no packed segment")
        length = end - start
        credit = (length * exact) // total
        out["exact"] += credit
        out["fuzzy"] += max(0, (length * (exact + fuzzy)) // total - credit)
        out["total"] += length
    return out


def measure(
    project: Project, plugin: ConsolePlugin, version: Version, program: Program, cache: MeasureCache | None = None
) -> Measured:
    build_dir = project.build / version.name
    linked = read_linked(project, plugin, version, program) if project.linked(version.name) else None
    if linked is not None:
        rows, verdict = linked.rows, linked.verdict
        data_exact = list(linked.data_exact)
        units = linked.units
    elif (
        type(project.guard.get("phase")) is int
        and project.guard["phase"] == 0
        and not (build_dir / "functions.tsv").is_file()
        and not (build_dir / "data-exact.json").is_file()
    ):
        folder = project.version_dir(version.name)
        rows, data_exact = [], []
        verdict = json.loads((build_dir / "verify.json").read_text()) if (build_dir / "verify.json").is_file() else {}
        units = read_units(folder) if units_path(folder).is_file() else []
    else:
        _columns, rows = read_table(_required(build_dir / "functions.tsv", "the judged functions"), MEASURED_COLUMNS)
        verdict = json.loads((build_dir / "verify.json").read_text()) if (build_dir / "verify.json").is_file() else {}
        data_exact = [
            (int(x[0]), int(x[1]))
            for x in json.loads(_required(build_dir / "data-exact.json", "the exact data").read_text())
        ]
        units = read_units(project.version_dir(version.name))
    header = plugin.header(version, program, project.title)
    head = int(header["bytes"])
    shared = cache if cache is not None else MeasureCache(project.root, tree_cache(project))
    lines = shared.lines
    functions: list[list[Any]] = []
    unit_functions = []
    code = dict.fromkeys(STATES, 0)
    count = dict.fromkeys(STATES, 0)
    exact_spans = []
    fuzzy_spans = []
    for r in grade(project, rows, shared.taints):
        address, size, state = int(r["address"], 16), int(r["size"]), r["state"]
        score = float(r["score"])
        offset = program.offset_of(address)
        at = offset if offset is not None else 0
        source = r["source"]
        functions.append(
            [r["name"], at, size, _fn_fuzzy_percent(state, score), source or None, lines.of(source, r["name"]) or None]
        )
        unit_functions.append(UnitFunction(r["name"], address, size, r["unit"], state, score, source))
        code[state] += size
        count[state] += 1
        if offset is not None and state == "exact":
            exact_spans.append((offset, offset + size))
        elif offset is not None and state == "fuzzy":
            fuzzy_spans.append((offset, offset + size))
    for a, b in data_exact:
        offset = program.offset_of(a)
        if offset is not None:
            exact_spans.append((offset, offset + b - a))
    code_spans = merge([(r.offset, r.offset + r.size) for r in program.code_regions()], head)
    data_spans = merge([(r.offset, r.offset + r.size) for r in program.regions if not r.code and not r.nobits], head)
    packed_rom_spans = merge(program.packed_spans, head)
    rom_code_total = sum(b - a for a, b in code_spans)
    rom_data_total = sum(b - a for a, b in data_spans)
    packed_code = [(p.region.vaddr, p.region.end) for p in program.packed if p.region.code]
    packed_data = [(p.region.vaddr, p.region.end) for p in program.packed if not p.region.code]
    packed_code_total = sum(b - a for a, b in packed_code)
    packed_data_total = sum(b - a for a, b in packed_data)
    packed_code_done = dict.fromkeys(STATES, 0)
    for fn in unit_functions:
        if any(a <= fn.address < b for a, b in packed_code):
            packed_code_done[fn.state] += fn.size
    packed_data_done = sum(_overlap(a, b, packed_data) for a, b in data_exact)
    code_total = rom_code_total + packed_code_total
    data_total = rom_data_total + packed_data_total
    data_done = sum(b - a for a, b in data_exact)
    packed_rom = _packed_rom(program, packed_rom_spans, unit_functions, data_exact)
    covered = sum(b - a for a, b in merge([*code_spans, *data_spans, *packed_rom_spans]))
    blobs_total = max(0, len(program.data) - head - covered)
    decoded_file = build_dir / "blobs-decoded.json"
    if project.blobs_declared and not decoded_file.is_file():
        raise ProjectError(
            f"{decoded_file} is not there: this project declares blob decoding, run its blob decoders "
            "(make blobs-decoded) before cakeunbake report"
        )
    decoded = read_decoded(decoded_file, head, len(program.data), merge([*code_spans, *data_spans, *packed_rom_spans]))
    blobs_done = sum(int(e[2]) for e in decoded.exact)
    blobs_estimate = sum(int(e[2]) for e in decoded.estimate)
    if blobs_done + blobs_estimate > blobs_total:
        raise ProjectError(f"{decoded_file} decodes {blobs_done + blobs_estimate} of {blobs_total} blob bytes")
    function_bytes = sum(int(r["size"]) for r in rows)
    if function_bytes > code_total:
        raise ProjectError(f"version {version.name}: functions take {function_bytes} of {code_total} code bytes")
    if code["exact"] + code["fuzzy"] > code_total:
        matched = code["exact"] + code["fuzzy"]
        raise ProjectError(f"version {version.name}: {matched} of {code_total} code bytes match")
    if data_done > data_total:
        raise ProjectError(f"version {version.name}: {data_done} of {data_total} data bytes are exact")
    parts = head + rom_code_total + rom_data_total + packed_rom["total"] + blobs_total
    if parts > len(program.data):
        raise ProjectError(f"version {version.name}: the parts take {parts} of {len(program.data)} image bytes")
    exact_spans.extend((int(e[1]), int(e[1]) + int(e[2])) for e in decoded.exact)
    fuzzy_spans.extend((int(e[1]), int(e[1]) + int(e[2])) for e in decoded.estimate)
    blob_entries = sorted([*decoded.exact, *decoded.estimate], key=lambda e: (e[1], e[0]))
    facts = dict(version.facts)
    sha256 = facts.get("sha256") or hashlib.sha256(program.data).hexdigest()
    cart_id = str(header.get("game_id", version.name))
    cartridge_id = facts.get("cartridge_id") or str(header.get("game_id", "")) or cart_id
    region = facts.get("region") or str(header.get("country", ""))
    description = facts.get("description", "")
    cart: dict[str, Any] = {
        "id": cart_id,
        "version": version.name,
        **({"kind": plugin.report_kind} if plugin.report_kind else {}),
        "rom_size": len(program.data),
        "code": {
            **_bucket(code["exact"], code["fuzzy"], code_total),
            "packed": {
                "exact": packed_code_done["exact"],
                "fuzzy": packed_code_done["fuzzy"],
                "total": packed_code_total,
            },
        },
        "data": {
            **_bucket(data_done, 0, data_total),
            "packed": {"exact": packed_data_done, "total": packed_data_total},
        },
        "packed_rom": packed_rom,
        "functions": _bucket(count["exact"], count["fuzzy"], len(rows)),
        "blobs": {"decoded": blobs_done, "estimate": blobs_estimate, "total": blobs_total},
        "header": header,
        "image": plugin.image_name(version, program),
        "sha256": sha256,
        "cartridge_id": cartridge_id,
        "region": region,
        "description": description,
        "hash": {
            "algorithm": plugin.hash_algorithm,
            "expected": verdict.get("expected", version.hash),
            "built": verdict.get("built", ""),
            "match": bool(verdict.get("match", False)),
        },
        "units": {"total": len(units), "unmapped": sum(1 for u in units if u.path.startswith("unmapped/"))},
    }
    code_unit_paths = [u.path for u in units if u.kind == "code"]
    return Measured(
        cart,
        functions,
        blob_entries,
        {"exact": exact_spans, "fuzzy": fuzzy_spans},
        data_spans,
        unit_functions,
        code_unit_paths,
    )


def _pct(part: int, total: int) -> float:
    return 100.0 if total == 0 else round(part / total * 100.0, 4)


def _fn_fuzzy_percent(state: str, score: float) -> float:
    if state == "exact":
        return 100.0
    if state == "fuzzy":
        return round(max(0.0, min(99.99, score * 100.0)), 4)
    return 0.0


def _category_of(unit_path: str) -> tuple[str, str]:
    if unit_path.startswith(("lib/", "sdk/")):
        return ("sdk", "SDK")
    return ("game", "Game")


def _measures_dict(
    *,
    fuzzy_weighted: float,
    total_code: int,
    matched_code: int,
    total_data: int,
    matched_data: int,
    total_functions: int,
    matched_functions: int,
    complete_code: int,
    complete_data: int,
    total_units: int,
    complete_units: int,
) -> dict[str, Any]:
    fuzzy = 100.0 if total_code == 0 else round(fuzzy_weighted / total_code, 4)
    return {
        "fuzzy_match_percent": fuzzy,
        "total_code": str(total_code),
        "matched_code": str(matched_code),
        "matched_code_percent": _pct(matched_code, total_code),
        "total_data": str(total_data),
        "matched_data": str(matched_data),
        "matched_data_percent": _pct(matched_data, total_data),
        "total_functions": total_functions,
        "matched_functions": matched_functions,
        "matched_functions_percent": _pct(matched_functions, total_functions),
        "complete_code": str(complete_code),
        "complete_code_percent": _pct(complete_code, total_code),
        "complete_data": str(complete_data),
        "complete_data_percent": _pct(complete_data, total_data),
        "total_units": total_units,
        "complete_units": complete_units,
    }


def build_objdiff_report(
    unit_paths: list[str], unit_functions: list[UnitFunction], *, total_data: int = 0, matched_data: int = 0
) -> dict[str, Any]:
    """Build an objdiff report.proto v2 JSON document from measured per-unit functions."""
    by_unit: dict[str, list[UnitFunction]] = {}
    ordered_units: list[str] = []
    for path in unit_paths:
        if path not in by_unit:
            by_unit[path] = []
            ordered_units.append(path)
    for fn in unit_functions:
        if fn.unit not in by_unit:
            by_unit[fn.unit] = []
            ordered_units.append(fn.unit)
        by_unit[fn.unit].append(fn)

    report_units: list[dict[str, Any]] = []
    cat_names: dict[str, str] = {}
    cat_acc: dict[str, dict[str, float | int]] = {}
    tot_fuzzy_weighted = 0.0
    tot_code = 0
    tot_matched_code = 0
    tot_funcs = 0
    tot_matched_funcs = 0
    tot_complete_code = 0
    tot_complete_units = 0

    for path in ordered_units:
        fns = by_unit[path]
        u_code = sum(f.size for f in fns)
        u_matched_code = sum(f.size for f in fns if f.state == "exact")
        u_funcs = len(fns)
        u_matched_funcs = sum(1 for f in fns if f.state == "exact")
        u_fuzzy_weighted = sum(_fn_fuzzy_percent(f.state, f.score) * f.size for f in fns)
        complete = u_funcs > 0 and u_matched_funcs == u_funcs
        u_complete_code = u_code if complete else 0
        cat_id, cat_name = _category_of(path)
        cat_names[cat_id] = cat_name

        u_measures = _measures_dict(
            fuzzy_weighted=u_fuzzy_weighted,
            total_code=u_code,
            matched_code=u_matched_code,
            total_data=0,
            matched_data=0,
            total_functions=u_funcs,
            matched_functions=u_matched_funcs,
            complete_code=u_complete_code,
            complete_data=0,
            total_units=1,
            complete_units=1 if complete else 0,
        )
        items = [
            {
                "name": f.name,
                "size": str(f.size),
                "fuzzy_match_percent": _fn_fuzzy_percent(f.state, f.score),
                "metadata": {"virtual_address": str(f.address)},
            }
            for f in fns
        ]
        source_path = f.source if (fns and (f := next((x for x in fns if x.source), None))) else f"src/{path}"
        report_units.append(
            {
                "name": path,
                "measures": u_measures,
                "functions": items,
                "metadata": {"complete": complete, "source_path": source_path, "progress_categories": [cat_id]},
            }
        )

        acc = cat_acc.setdefault(
            cat_id,
            {
                "fuzzy_weighted": 0.0,
                "total_code": 0,
                "matched_code": 0,
                "total_functions": 0,
                "matched_functions": 0,
                "complete_code": 0,
                "total_units": 0,
                "complete_units": 0,
            },
        )
        acc["fuzzy_weighted"] = float(acc["fuzzy_weighted"]) + u_fuzzy_weighted
        acc["total_code"] = int(acc["total_code"]) + u_code
        acc["matched_code"] = int(acc["matched_code"]) + u_matched_code
        acc["total_functions"] = int(acc["total_functions"]) + u_funcs
        acc["matched_functions"] = int(acc["matched_functions"]) + u_matched_funcs
        acc["complete_code"] = int(acc["complete_code"]) + u_complete_code
        acc["total_units"] = int(acc["total_units"]) + 1
        acc["complete_units"] = int(acc["complete_units"]) + (1 if complete else 0)

        tot_fuzzy_weighted += u_fuzzy_weighted
        tot_code += u_code
        tot_matched_code += u_matched_code
        tot_funcs += u_funcs
        tot_matched_funcs += u_matched_funcs
        tot_complete_code += u_complete_code
        tot_complete_units += 1 if complete else 0

    categories = [
        {
            "id": cid,
            "name": cat_names[cid],
            "measures": _measures_dict(
                fuzzy_weighted=float(acc["fuzzy_weighted"]),
                total_code=int(acc["total_code"]),
                matched_code=int(acc["matched_code"]),
                total_data=0,
                matched_data=0,
                total_functions=int(acc["total_functions"]),
                matched_functions=int(acc["matched_functions"]),
                complete_code=int(acc["complete_code"]),
                complete_data=0,
                total_units=int(acc["total_units"]),
                complete_units=int(acc["complete_units"]),
            ),
        }
        for cid, acc in cat_acc.items()
    ]
    complete_data = matched_data if (total_data > 0 and matched_data == total_data) else 0
    measures = _measures_dict(
        fuzzy_weighted=tot_fuzzy_weighted,
        total_code=tot_code,
        matched_code=tot_matched_code,
        total_data=total_data,
        matched_data=matched_data,
        total_functions=tot_funcs,
        matched_functions=tot_matched_funcs,
        complete_code=tot_complete_code,
        complete_data=complete_data,
        total_units=len(report_units),
        complete_units=tot_complete_units,
    )
    return {"version": 2, "measures": measures, "units": report_units, "categories": categories}


def objdiff_report(measured: Measured) -> dict[str, Any]:
    """Convert one Measured version into an objdiff v2 report dictionary."""
    data = measured.cart["data"]
    return build_objdiff_report(
        measured.unit_paths, measured.unit_functions, total_data=int(data["total"]), matched_data=int(data["exact"])
    )


def svg(size: int, spans: dict[str, list[tuple[int, int]]]) -> str:
    per = max(size / (ROWS * CELLS), 1e-9)
    cover = {state: [0.0] * (ROWS * CELLS) for state in ("exact", "fuzzy")}
    for state, ranges in spans.items():
        for a, b in ranges:
            cell = int(a // per)
            while cell < ROWS * CELLS and cell * per < b:
                lo, hi = max(a, cell * per), min(b, (cell + 1) * per)
                cover[state][cell] += max(0.0, hi - lo) / per
                cell += 1
    height = ROWS * 17 + 10
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 {height}" width="800" height="{height}">',
        "<style>text{font:10px ui-monospace,monospace;fill:#6b675c}.u{fill:#d9d4c7}.f{fill:#8c8574}.e{fill:#1b1a17}"
        "@media (prefers-color-scheme:dark){text{fill:#a8a293}.u{fill:#4a463d}.f{fill:#8f8875}.e{fill:#d6d0bd}}"
        "</style>",
    ]
    for r in range(ROWS):
        out.append(f'<text x="0" y="{10 + 17 * r}">0x{int(r * CELLS * per):07X}</text>')
    paths: dict[str, list[str]] = {"u": [], "f": [], "e": []}
    for i in range(ROWS * CELLS):
        r, k = divmod(i, CELLS)
        rect = f"M{70 + k * 4} {r * 17}h4v13h-4z"
        if cover["exact"][i] > 0.5:
            paths["e"].append(rect)
        elif cover["exact"][i] + cover["fuzzy"][i] > 0.5:
            paths["f"].append(rect)
        else:
            paths["u"].append(rect)
    for cls in ("u", "f", "e"):
        out.append(f'<path class="{cls}" d="{"".join(paths[cls])}"/>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def art_dir(project: Project) -> str:
    """The folder the overview images, maps and reports live in."""
    return project.docs_dir


def _format_description(text: str) -> str:
    cleaned = text.strip()
    if not cleaned or not cleaned.strip("."):
        return ""
    return f" {cleaned.rstrip('.')}."


def readme_block(project: Project, plugin: ConsolePlugin, carts: list[dict[str, Any]]) -> str:
    del plugin
    return readme_block_from_carts(project, carts)


def readme_block_from_carts(project: Project, carts: list[dict[str, Any]]) -> str:
    """The README progress block, markers included, of the carts `progress.json` holds."""

    def exact_bytes(e: dict[str, Any]) -> int:
        platform = int(e.get("header", {}).get("bytes", 0))
        rom_code = int(e["code"]["exact"]) - int(e["code"]["packed"]["exact"])
        rom_data = int(e["data"]["exact"]) - int(e["data"]["packed"]["exact"])
        return platform + rom_code + rom_data + int(e["packed_rom"]["exact"]) + int(e["blobs"]["decoded"])

    def reach_bytes(e: dict[str, Any]) -> int:
        rom_code = int(e["code"]["fuzzy"]) - int(e["code"]["packed"]["fuzzy"])
        fuzzy = rom_code + int(e["data"]["fuzzy"]) + int(e["packed_rom"]["fuzzy"])
        return exact_bytes(e) + fuzzy + int(e["blobs"]["estimate"])

    def total_bytes(e: dict[str, Any]) -> int:
        return int(e["rom_size"])

    labels = ("all", *(str(e["version"]) for e in carts))
    width = max(len(x) for x in labels) + 1
    top = [
        row(
            "all",
            width,
            sum(exact_bytes(e) for e in carts),
            sum(reach_bytes(e) for e in carts),
            sum(total_bytes(e) for e in carts),
            "bytes",
        )
    ]
    top += [row(str(e["version"]), width, exact_bytes(e), reach_bytes(e), total_bytes(e), "bytes") for e in carts]
    block = [START, "<pre>" + "<br>".join(f"<code>{t}</code>" for t in top) + "</pre>"]
    if project.map_version and project.map_link:
        image = f'<img src="{art_dir(project)}/overview-{project.map_version}.svg" width="720">'
        href = project.map_link
        if project.map_repo and "#" not in href:
            href = f"{href}#{project.map_repo}-{project.map_version}"
        block.append("")
        block.append(f'<a href="{href}">{image}</a>')
    for e in carts:
        ver = str(e["version"])
        header_info = e.get("header", {})
        cart_id = str(e.get("cartridge_id") or header_info.get("game_id") or e.get("id") or "")
        region = str(e.get("region") or header_info.get("country") or "")
        details = ", ".join(part for part in (cart_id, region) if part)
        desc = _format_description(str(e.get("description", "")))
        sha256 = str(e.get("sha256") or e.get("hash", {}).get("expected", ""))
        head = f"{ver} ({details})." if details else f"{ver}."
        code = e["code"]
        data = e["data"]
        funcs = e["functions"]
        blobs = e["blobs"]
        lines = [
            row("code", 9, int(code["exact"]), int(code["exact"]) + int(code["fuzzy"]), int(code["total"])),
            row("data", 9, int(data["exact"]), int(data["exact"]) + int(data["fuzzy"]), int(data["total"])),
            row("functions", 9, int(funcs["exact"]), int(funcs["exact"]) + int(funcs["fuzzy"]), int(funcs["total"])),
            row("blobs", 9, int(blobs["decoded"]), int(blobs["decoded"]) + int(blobs["estimate"]), int(blobs["total"])),
        ]
        block.append("")
        block.append(f"| {head}{desc} SHA256 `{sha256}` |")
        block.append("|---|")
        block.append("| <pre>" + "<br>".join(f"<code>{t}</code>" for t in lines) + "</pre> |")
    block.append(END)
    return "\n".join(block)


def restoration_block(project: Project) -> str:
    """The centered restoration link and image, or an empty string when neither is configured."""
    link, image, alt = project.restoration_link, project.restoration_image, project.restoration_alt
    if image and link:
        inner = [f'  <a href="{link}">', f'    <img src="{image}" width="540" alt="{alt}">', "  </a>"]
    elif image:
        inner = [f'  <img src="{image}" width="540" alt="{alt}">']
    elif link:
        inner = [f'  <a href="{link}">{alt or link}</a>']
    else:
        return ""
    return "\n".join(['<p align="center">', *inner, "</p>", "", ""])


def render_readme(project: Project, plugin: ConsolePlugin, carts: list[dict[str, Any]]) -> str:
    """The whole decomp README: Ko-fi badge, title, notice, optional restoration block, then the three sections."""
    title = project.title
    where = f" for the {project.platform}" if project.platform else ""
    deps = "".join(f"- [{name}]({url})\n" for name, url in project.dependencies)
    return (
        f"{KOFI}\n\n"
        f"# {title} decompilation\n\n"
        f"A matching decompilation of *{title}*{where}.\n\n"
        "> **This repository contains no game content.** You must supply a legally acquired cartridge dump.\n\n"
        f"{restoration_block(project)}"
        "## Progress\n\n"
        f"{readme_block(project, plugin, carts)}\n\n"
        "## License\n\n"
        "[CC0 1.0](LICENSE)\n\n"
        "## Dependencies\n\n"
        f"<!-- dependencies -->\n{deps}<!-- /dependencies -->\n\n"
    )


def _states(functions: dict[str, int]) -> list[tuple[str, int]]:
    exact, fuzzy = int(functions["exact"]), int(functions["fuzzy"])
    return [("exact", exact), ("fuzzy", fuzzy), ("unmatched", int(functions["total"]) - exact - fuzzy)]


def update_readme(path: Path, block: str) -> bool:
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8")
    if START not in text or END not in text:
        return False
    new = re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _m: block, text, count=1, flags=re.S)
    if new != text:
        path.write_text(new, encoding="utf-8")
    return True


def write_reports(project: Project, plugin: ConsolePlugin, measured: list[Measured]) -> list[str]:
    carts = [m.cart for m in measured]
    art_rel = art_dir(project)
    progress = {"schema": 2, "docs": art_rel, "project": project.name, "plugin": plugin.name, "carts": carts}
    (project.root / "progress.json").write_text(json.dumps(progress, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    art = project.root / art_rel
    art.mkdir(parents=True, exist_ok=True)
    lines = []
    for m in measured:
        version = m.cart["version"]
        size = int(m.cart["rom_size"])
        head = int(m.cart["header"]["bytes"])
        doc = {
            "schema": 1,
            "version": version,
            "rom_size": size,
            "fns": m.functions,
            "blobs": m.blobs,
            "spans": {"data": [list(s) for s in m.data_spans], "platform": [[0, head]] if head else []},
        }
        (art / f"map-{version}.json").write_text(json.dumps(doc, sort_keys=True) + "\n", encoding="utf-8")
        (art / f"report-{version}.json").write_text(json.dumps(objdiff_report(m), indent=2) + "\n", encoding="utf-8")
        (art / f"overview-{version}.svg").write_text(svg(size, m.spans), encoding="utf-8")
        states = ", ".join(f"{state} {n}" for state, n in _states(m.cart["functions"]))
        lines.append(
            f"report {version}: functions {states} of {m.cart['functions']['total']}; "
            f"hash {'matches' if m.cart['hash']['match'] else 'differs'}"
        )
    if project.readme is not None and not project.readme.exists():
        project.readme.write_text(render_readme(project, plugin, carts), encoding="utf-8")
        lines.append(f"report: {project.readme.name} written")
    elif project.readme is not None and update_readme(project.readme, readme_block(project, plugin, carts)):
        lines.append(f"report: progress block written into {project.readme.name}")
    return lines
