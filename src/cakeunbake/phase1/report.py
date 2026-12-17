"""The report command: progress.json, docs/map-<v>.json, docs/overview-<v>.svg and the README progress block.

Every figure is read from what the build measured (`build/<v>/functions.tsv`, `data-exact.json`, `verify.json`)
and from the map. A function counts exact, fuzzy or unmatched as the build judged it. Code bytes follow their
functions. Data bytes count exact only where a placed object's data section equals the original.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cakeunbake import tsv
from cakeunbake.phase1.model import read_units
from cakeunbake.plugin import Plugin
from cakeunbake.program import Program
from cakeunbake.project import Project, Version

START = "<!-- progress -->"
END = "<!-- /progress -->"
ROWS, CELLS = 12, 180
STATES = ("exact", "fuzzy", "unmatched")


def bar(fraction: float, width: int = 20) -> str:
    filled = int(fraction * width)
    return "█" * filled + "░" * (width - filled)


def row(label: str, width: int, part: int, total: int, unit: str) -> str:
    fraction = part / total if total else 0.0
    return f"{label.ljust(width)}[{bar(fraction)}] {100 * fraction:6.2f}%  {part:,} of {total:,} {unit}"


@dataclass(frozen=True)
class Measured:
    entry: dict[str, Any]
    functions: list[tuple[str, int, int, str, float, str]]
    spans: dict[str, list[tuple[int, int]]]


def measure(project: Project, plugin: Plugin, version: Version, program: Program) -> Measured:
    build_dir = project.build / version.name
    rows = tsv.read(build_dir / "functions.tsv")
    if not rows:
        raise FileNotFoundError(f"{build_dir / 'functions.tsv'} is not there: run cakeunbake build")
    verdict = json.loads((build_dir / "verify.json").read_text()) if (build_dir / "verify.json").is_file() else {}
    data_exact = [tuple(x) for x in json.loads((build_dir / "data-exact.json").read_text())]
    functions = []
    code = dict.fromkeys(STATES, 0)
    count = dict.fromkeys(STATES, 0)
    for r in rows:
        address, size, state = int(r["address"], 16), int(r["size"]), r["state"]
        offset = program.offset_of(address)
        functions.append((r["name"], offset if offset is not None else 0, size, state, float(r["score"]), r["source"]))
        code[state] += size
        count[state] += 1
    units = read_units(project.version_dir(version.name))
    data_total = sum(r.size for r in program.regions if not r.code and not r.nobits)
    code_total = sum(r.size for r in program.code_regions())
    data_done = sum(b - a for a, b in data_exact)
    exact_spans = []
    fuzzy_spans = []
    for _name, offset, size, state, _score, _source in functions:
        if state == "exact":
            exact_spans.append((offset, offset + size))
        elif state == "fuzzy":
            fuzzy_spans.append((offset, offset + size))
    for a, b in data_exact:
        offset = program.offset_of(a)
        if offset is not None:
            exact_spans.append((offset, offset + b - a))
    entry = {
        "version": version.name,
        "plugin": plugin.name,
        "image": plugin.image_name(version, program),
        "size": len(program.data),
        "hash": {
            "algorithm": plugin.hash_algorithm,
            "expected": verdict.get("expected", version.hash),
            "built": verdict.get("built", ""),
            "match": bool(verdict.get("match", False)),
        },
        "functions": {**count, "total": len(rows)},
        "code": {**code, "total": code_total},
        "data": {"exact": data_done, "total": data_total},
        "units": {"total": len(units), "unmapped": sum(1 for u in units if u.path.startswith("unmapped/"))},
    }
    return Measured(entry, functions, {"exact": exact_spans, "fuzzy": fuzzy_spans})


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


def readme_block(project: Project, plugin: Plugin, entries: list[dict[str, Any]]) -> str:
    def done(e: dict[str, Any]) -> int:
        return int(e["code"]["exact"]) + int(e["data"]["exact"])

    def whole(e: dict[str, Any]) -> int:
        return int(e["code"]["total"]) + int(e["data"]["total"])

    labels = ["all", *(e["version"] for e in entries)]
    width = max(len(x) for x in labels) + 2
    top = [row("all", width, sum(done(e) for e in entries), sum(whole(e) for e in entries), "bytes exact")]
    top += [row(e["version"], width, done(e), whole(e), "bytes exact") for e in entries]
    block = [START, "<pre>" + "<br>".join(f"<code>{t}</code>" for t in top) + "</pre>"]
    for e in entries:
        f = e["functions"]
        lines = [row(state, 11, int(f[state]), int(f["total"]), "functions") for state in STATES]
        lines.append(row("code", 11, int(e["code"]["exact"]), int(e["code"]["total"]), "bytes exact"))
        lines.append(row("data", 11, int(e["data"]["exact"]), int(e["data"]["total"]), "bytes exact"))
        algorithm = str(e["hash"]["algorithm"]).upper().replace("SHA", "SHA-")
        proof = "rebuilds to" if e["hash"]["match"] else "does not yet rebuild to"
        block.append("")
        block.append(f"{e['version']} ({plugin.title}) {proof} {algorithm} `{e['hash']['expected']}`")
        block.append("<pre>" + "<br>".join(f"<code>{t}</code>" for t in lines) + "</pre>")
    block.append("")
    block.append(
        f'<img src="docs/overview-{project.map_version}.svg" width="720" alt="byte map of {project.map_version}">'
    )
    block.append(END)
    return "\n".join(block)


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


def write_reports(project: Project, plugin: Plugin, measured: list[Measured]) -> list[str]:
    entries = [m.entry for m in measured]
    progress = {"schema": 3, "project": project.name, "plugin": plugin.name, "versions": entries}
    (project.root / "progress.json").write_text(json.dumps(progress, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    docs = project.root / "docs"
    docs.mkdir(exist_ok=True)
    lines = []
    for m in measured:
        version = m.entry["version"]
        doc = {
            "schema": 1,
            "version": version,
            "size": m.entry["size"],
            "functions": [list(f) for f in m.functions],
            "spans": {k: sorted(v) for k, v in m.spans.items()},
        }
        (docs / f"map-{version}.json").write_text(json.dumps(doc, sort_keys=True) + "\n", encoding="utf-8")
        (docs / f"overview-{version}.svg").write_text(svg(int(m.entry["size"]), m.spans), encoding="utf-8")
        f = m.entry["functions"]
        lines.append(
            f"report {version}: functions exact {f['exact']}, fuzzy {f['fuzzy']}, unmatched {f['unmatched']} "
            f"of {f['total']}; hash {'matches' if m.entry['hash']['match'] else 'differs'}"
        )
    if project.readme is not None and update_readme(project.readme, readme_block(project, plugin, entries)):
        lines.append(f"report: progress block written into {project.readme.name}")
    return lines
