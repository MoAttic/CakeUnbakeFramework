"""The proposal of the source coding scheme, read from a dig folder.

It reads the case each kind of name takes (function names, file names, type names), the language mix, the
folders of the source files and the SDK libraries the plugin names, and writes `proposal.txt` for a person and
`scheme.toml` for the project file. Nothing here invents a name: every path and name comes out of the dig.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from pathlib import Path

from cakeunbake import tsv
from cakeunbake.plugin import ConsolePlugin

CASES = (
    ("UPPER_SNAKE", re.compile(r"^[A-Z][A-Z0-9]*(_[A-Z0-9]+)+$")),
    ("Prefix_PascalCase", re.compile(r"^[A-Z][A-Za-z0-9]*_[A-Z][a-z0-9]+[A-Za-z0-9]*$")),
    ("snake_case", re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)+$")),
    ("camelCase", re.compile(r"^[a-z][a-z0-9]*([A-Z][a-z0-9]*)+$")),
    ("PascalCase", re.compile(r"^[A-Z][a-z0-9]+([A-Z][a-z0-9]*)*$")),
    ("lower", re.compile(r"^[a-z][a-z0-9]*$")),
)
PLACEHOLDER = re.compile(r"^(func_|D_|sub_|LAB_|code_|jtbl_|unk|FUN_|DAT_)", re.I)


def case_of(name: str) -> str:
    for label, pattern in CASES:
        if pattern.match(name):
            return label
    return "mixed"


def pick(counts: Counter[str]) -> str:
    """The case most names take. A one word lower case name fits several schemes, so it decides only alone."""
    telling = Counter({k: v for k, v in counts.items() if k not in ("lower", "mixed")})
    if telling:
        return max(sorted(telling), key=lambda k: telling[k])
    if counts.get("lower"):
        return "lower"
    return "any"


def propose(dig: Path, plugin: ConsolePlugin) -> tuple[list[str], dict[str, str]]:
    finds = tsv.read(dig / "table1-finds.tsv")
    files = tsv.read(dig / "table2-files.tsv")
    function_names = sorted(
        {
            f["name"]
            for f in finds
            if f["kind"] in ("procedure", "printf label")
            and not PLACEHOLDER.match(f["name"])
            and plugin.library_of_name(f["name"]) is None
        }
    )
    type_names = sorted({f["name"] for f in finds if f["kind"] == "type" and not PLACEHOLDER.match(f["name"])})
    game_files = [f for f in files if plugin.library_of_path(f["path"]) is None]
    stems = [os.path.splitext(os.path.basename(f["path"]))[0] for f in game_files]
    function_cases = Counter(case_of(n) for n in function_names)
    file_cases = Counter(case_of(s) for s in stems)
    type_cases = Counter(case_of(n) for n in type_names)
    languages = Counter(f["language"] or "unknown" for f in files)
    scheme = {"functions": pick(function_cases), "files": pick(file_cases), "types": pick(type_cases)}

    lines = ["SOURCE CODING SCHEME PROPOSAL", ""]
    lines.append(f"functions: {scheme['functions']} from {len(function_names)} names ({_counts(function_cases)})")
    lines.append(f"files: {scheme['files']} from {len(stems)} file names ({_counts(file_cases)})")
    lines.append(f"types: {scheme['types']} from {len(type_names)} type names ({_counts(type_cases)})")
    lines.append(f"languages: {_counts(languages)}")
    lines.append("")
    folders: dict[str, list[dict[str, str]]] = {}
    for f in game_files:
        folders.setdefault(os.path.dirname(f["path"].replace("\\", "/")) or ".", []).append(f)
    lines.append("SOURCE FOLDERS (folder: files, code bytes, procedures)")
    for folder in sorted(folders):
        rows = folders[folder]
        code = sum(int(r["code_size"]) for r in rows if r["code_size"].isdigit())
        procs = sum(int(r["procedures"]) for r in rows if r["procedures"].isdigit())
        lines.append(f"{folder}: {len(rows)} files, {code} code bytes, {procs} procedures")
    lines.append("")
    lines.append("SOURCE FILES (path, state, code bytes, procedures, evidence)")
    for f in game_files:
        lines.append(f"{f['path']} {f['state']} {f['code_size'] or 0} {f['procedures']} {f['evidence']}")
    libraries = [(plugin.library_of_path(f["path"]), f) for f in files]
    library_rows = [(clean, f) for clean, f in libraries if clean is not None]
    if library_rows:
        lines.append("")
        lines.append(f"SDK LIBRARIES of the {plugin.title} plugin (clean path, original path, code bytes)")
        for clean, f in library_rows:
            lines.append(f"{clean} {f['path']} {f['code_size'] or 0}")
    labels = sorted({f["name"] for f in finds if f["kind"] == "printf label"})
    if labels:
        lines.append("")
        lines.append("PRINTF LABELS (names a diagnostic print starts with)")
        lines.extend(labels)
    asserts = sorted({f["name"] for f in finds if f["kind"] == "assert path"})
    if asserts:
        lines.append("")
        lines.append("ASSERT PATHS (source paths with their case as the program spells them)")
        lines.extend(asserts)
    return lines, scheme


def _counts(counter: Counter[str]) -> str:
    return ", ".join(f"{k} {counter[k]}" for k in sorted(counter)) or "none"


def write_proposal(dig: Path, plugin: ConsolePlugin, out: Path | None = None) -> list[str]:
    lines, scheme = propose(dig, plugin)
    target = out or dig
    target.mkdir(parents=True, exist_ok=True)
    (target / "proposal.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    body = ["[scheme]", *(f'{k} = "{v}"' for k, v in scheme.items())]
    (target / "scheme.toml").write_text("\n".join(body) + "\n", encoding="utf-8")
    return lines
