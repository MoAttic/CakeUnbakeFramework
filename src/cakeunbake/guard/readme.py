"""The decomp README guardrail: `README.md` holds the one canonical structure and nothing else.

Rules, each with a finding id:

- readme.file: `README.md` is tracked in the root of the repository.
- readme.badge: line 1 is either the centered Ko-fi badge or the H1 heading. The badge is followed by one blank line.
- readme.title: the first heading is an H1 that ends in `decompilation`.
- readme.intro: the line after the H1 is `A matching decompilation of *<title>*` with an optional ` for the <platform>`,
  where `<title>` is the title of the H1.
- readme.notice: the game content blockquote follows the intro.
- readme.restoration: the optional restoration card is one centered `<p align="center">` block between the notice and
  `## Progress`. Nothing else sits there.
- readme.sections: the H2 sections are exactly Progress, License and Dependencies, in that order. A Status, Setup,
  Commands or Layout section is an extra section and a finding.
- readme.progress: `## Progress` holds the progress markers. Inside, one `<pre><code>` block opens with the `all` row,
  then one row per version. An overview link or image is optional. Then one single column table per version, each in
  the order of its row, with a header cell that holds its SHA256 and a body cell with the `code`, `data`,
  `functions` and `blobs` rows.
- readme.license: `## License` links the CC0 1.0 `LICENSE`.
- readme.dependencies: `## Dependencies` holds the dependency markers and only list items between them.
- readme.heading: no H3 or deeper heading, so no cheesy subheader.
- readme.progress-sync: a tree that tracks `progress.json` holds schema 2 carts whose parts fit, and beside
  `cakeunbake.toml` its progress block is the one `cakeunbake report` writes from those carts.

The format rules read the text only. The numbers inside the rows come from `progress.json`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from cakeunbake.guard.cache import Finding
from cakeunbake.project import FILE_NAME, ProjectError, load

README = "README.md"
PROGRESS_FILE = "progress.json"
KOFI = (
    '<p align="center"><a href="https://ko-fi.com/moalawi"><img src="https://img.shields.io/badge/'
    'Support%20me%20on%20Ko--fi-f57873?style=for-the-badge&logo=ko-fi&logoColor=white" alt="Support me on Ko-fi">'
    "</a></p>"
)
NOTICE = re.compile(
    r"> \*\*This repository contains no game content\.\*\* You must supply a legally acquired (?:cartridge|disc) dump\."
)
SECTIONS = ("Progress", "License", "Dependencies")
PROGRESS_START, PROGRESS_END = "<!-- progress -->", "<!-- /progress -->"
DEPENDENCIES_START, DEPENDENCIES_END = "<!-- dependencies -->", "<!-- /dependencies -->"
TITLE = re.compile(r"# (?P<title>\S.*) decompilation")
INTRO = re.compile(r"A matching decompilation of \*(?P<title>.+)\*(?: for the .+)?\.")
BAR = r"\[[█▒░]{20}\]  +\d{1,3}\.\d\d%(?: \(~\d{1,3}\.\d\d%\))?  [\d,]+ of [\d,]+"
ROW = re.compile(r"<code>(?P<label>\S+) +" + BAR + r"(?: bytes)?</code>")
HEAD = re.compile(r"\| (?P<version>\S+) .* SHA256 `(?P<sha>[0-9a-f]{64})` \|")
OVERVIEW = re.compile(r'<a href="https?://[^"]+"><img src="[^"]+\.svg" width="720"></a>')
HEADING = re.compile(r"(#{1,6}) +(.*)")
LINK_LICENSE = "[CC0 1.0](LICENSE)"
UNIT_ROWS = ("code", "data", "functions", "blobs")


def _split(text: str) -> tuple[list[str], dict[str, list[str]], list[str]]:
    """The lines before the first H2, the body of each H2 by name in order, and every H2 name found."""
    head: list[str] = []
    bodies: dict[str, list[str]] = {}
    names: list[str] = []
    current: list[str] = head
    fenced = False
    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        match = None if fenced else re.fullmatch(r"## +(.*)", line)
        if match:
            names.append(match.group(1).strip())
            current = bodies.setdefault(names[-1], [])
        else:
            current.append(line)
    return head, bodies, names


def _head_findings(head: list[str], path: str) -> list[Finding]:
    out: list[Finding] = []
    lines = list(head)
    if lines and lines[0] == KOFI:
        if len(lines) < 2 or lines[1] != "":
            out.append(Finding("readme.badge", path, "the Ko-fi badge on line 1 is followed by one blank line"))
        lines = lines[2:]
    elif lines and lines[0].startswith("<p") and "ko-fi" in lines[0].lower():
        out.append(Finding("readme.badge", path, "line 1 is not the exact centered Ko-fi badge"))
        lines = lines[2:]
    while lines and lines[0] == "":
        lines = lines[1:]
    title = TITLE.fullmatch(lines[0]) if lines else None
    if not title:
        shown = lines[0] if lines else ""
        out.append(
            Finding("readme.title", path, f"the first heading must be `# <title> decompilation`, found `{shown}`")
        )
        return out
    if len(lines) < 3 or lines[1] != "":
        out.append(Finding("readme.intro", path, "the H1 is followed by one blank line and the intro line"))
        return out
    intro = INTRO.fullmatch(lines[2])
    if not intro:
        out.append(
            Finding("readme.intro", path, "the intro is `A matching decompilation of *<title>* for the <platform>.`")
        )
    elif intro.group("title") != title.group("title"):
        out.append(Finding("readme.intro", path, "the intro names a different title than the H1 heading"))
    if len(lines) < 5 or lines[3] != "" or not NOTICE.fullmatch(lines[4]):
        out.append(Finding("readme.notice", path, "the exact no game content blockquote follows the intro"))
        return out
    rest = lines[5:]
    while rest and rest[0] == "":
        rest = rest[1:]
    while rest and rest[-1] == "":
        rest = rest[:-1]
    if rest and not (rest[0] == '<p align="center">' and rest[-1] == "</p>" and rest.count("</p>") == 1):
        out.append(Finding("readme.restoration", path, 'only one centered `<p align="center">` block may follow'))
    return out


def _blocks(body: list[str]) -> list[list[str]]:
    blocks: list[list[str]] = []
    for line in body:
        if line == "":
            blocks.append([])
        else:
            if not blocks:
                blocks.append([])
            blocks[-1].append(line)
    return [b for b in blocks if b]


def _progress_findings(body: list[str], path: str) -> list[Finding]:
    text = [x for x in body if x != ""]
    if not text or text[0] != PROGRESS_START or text[-1] != PROGRESS_END:
        return [Finding("readme.progress", path, f"`## Progress` holds only `{PROGRESS_START}` to `{PROGRESS_END}`")]
    inner = [b for b in _blocks(body) if b not in ([PROGRESS_START], [PROGRESS_END])]
    inner = [[x for x in b if x not in (PROGRESS_START, PROGRESS_END)] for b in inner]
    inner = [b for b in inner if b]
    out: list[Finding] = []
    if not inner or len(inner[0]) != 1 or not inner[0][0].startswith("<pre><code>"):
        return [Finding("readme.progress", path, "the progress block opens with one `<pre><code>` block of bar rows")]
    cells = inner[0][0]
    rows = cells.removeprefix("<pre>").removesuffix("</pre>").split("<br>")
    labels = []
    for cell in rows:
        match = ROW.fullmatch(cell)
        if not match:
            out.append(Finding("readme.progress", path, f"a progress row does not match the bar format: `{cell[:60]}`"))
        else:
            labels.append(match.group("label"))
    if labels[:1] != ["all"] or len(labels) < 2 or len(set(labels)) != len(labels):
        out.append(Finding("readme.progress", path, "the progress rows are `all` then one row per version"))
    tables = inner[1:]
    if tables and len(tables[0]) == 1 and OVERVIEW.fullmatch(tables[0][0]):
        tables = tables[1:]
    versions = labels[1:]
    if len(tables) != len(versions):
        out.append(Finding("readme.progress", path, f"{len(versions)} versions but {len(tables)} version tables"))
        return out
    for version, table in zip(versions, tables, strict=True):
        out += _table_findings(version, table, path)
    return out


def _table_findings(version: str, table: list[str], path: str) -> list[Finding]:
    head = HEAD.fullmatch(table[0]) if table else None
    if len(table) != 3 or not head or table[1] != "|---|" or not table[2].startswith("| <pre><code>"):
        return [Finding("readme.progress", path, f"the table of `{version}` is not the single column SHA256 table")]
    if head.group("version") != version:
        return [Finding("readme.progress", path, f"the table of `{version}` is out of order or misnamed")]
    cells = table[2].removeprefix("| <pre>").removesuffix("</pre> |").split("<br>")
    labels = []
    for cell in cells:
        match = ROW.fullmatch(cell)
        labels.append(match.group("label") if match else "")
    if tuple(labels) != UNIT_ROWS:
        return [Finding("readme.progress", path, f"the table of `{version}` holds rows code, data, functions, blobs")]
    return []


def _text_findings(rule: str, name: str, body: list[str], expected: list[str], path: str) -> list[Finding]:
    return [] if [x for x in body if x != ""] == expected else [Finding(rule, path, f"`## {name}` is not canonical")]


def _cart_problems(cart: dict[str, Any]) -> list[str]:
    """The byte invariants one cart breaks. A cart that lacks a figure raises KeyError or TypeError."""
    out: list[str] = []
    code, data, funcs, blobs = cart["code"], cart["data"], cart["functions"], cart["blobs"]
    if funcs["total"] > 0 and not code["total"] > 0:
        out.append("counts functions but no code bytes")
    for name, part in (("code", code), ("data", data), ("functions", funcs)):
        if part["exact"] + part["fuzzy"] > part["total"]:
            out.append(f"{name} exact and fuzzy exceed the total")
    if blobs["decoded"] + blobs["estimate"] > blobs["total"]:
        out.append("blobs decoded and estimate exceed the total")
    parts = (
        cart["header"]["bytes"]
        + code["total"]
        - code["packed"]["total"]
        + data["total"]
        - data["packed"]["total"]
        + cart["packed_rom"]["total"]
        + blobs["total"]
    )
    if parts > cart["rom_size"]:
        out.append(f"parts take {parts} of {cart['rom_size']} image bytes")
    return out


def _progress_sync_findings(root: Path, text: str) -> list[Finding]:
    """`progress.json` holds sound schema 2 carts, and the README shows their figures."""
    # The report module reads the badge from this one, so it is imported when first needed.
    from cakeunbake.phase1.report import readme_block_from_carts

    def finding(path: str, message: str) -> Finding:
        return Finding("readme.progress-sync", path, message)

    try:
        raw = json.loads((root / PROGRESS_FILE).read_text(encoding="utf-8"))
        if raw["schema"] != 2 or not isinstance(raw["carts"], list):
            return [finding(PROGRESS_FILE, "progress.json is not schema 2 with a list of carts")]
        out = [
            finding(PROGRESS_FILE, f"cart {cart['version']}: {problem}")
            for cart in raw["carts"]
            for problem in _cart_problems(cart)
        ]
        if (root / FILE_NAME).is_file():
            block = readme_block_from_carts(load(root), raw["carts"])
            found = re.search(re.escape(PROGRESS_START) + r".*?" + re.escape(PROGRESS_END), text, flags=re.S)
            if found is None or found.group(0) != block:
                out.append(finding(README, "the progress block differs from progress.json, run cakeunbake report"))
    except ProjectError as error:
        return [finding(FILE_NAME, str(error))]
    except (KeyError, TypeError, ValueError) as error:
        return [finding(PROGRESS_FILE, f"progress.json does not read: {type(error).__name__} {error}")]
    return out


def check(root: Path) -> list[Finding]:
    """Every readme finding of a decomp repository, in a fixed order."""
    file = root / README
    if not file.is_file():
        return [Finding("readme.file", README, "a decomp repository tracks README.md in its root")]
    text = file.read_text(encoding="utf-8")
    head, bodies, names = _split(text)
    out = _head_findings(head, README)
    for number, line in enumerate(text.splitlines(), 1):
        match = HEADING.fullmatch(line)
        if match and len(match.group(1)) > 2 and not _fenced(text, number):
            out.append(Finding("readme.heading", f"{README}:{number}", f"no H{len(match.group(1))} subheader"))
    extra = [n for n in names if n not in SECTIONS]
    if (
        extra
        or [n for n in names if n in SECTIONS] != [s for s in SECTIONS if s in names]
        or len(set(names)) != len(names)
    ):
        shown = ", ".join(f"`{n}`" for n in extra) or "the order or a repeat"
        out.append(Finding("readme.sections", README, f"only Progress, License and Dependencies in order: {shown}"))
    for section in SECTIONS:
        if section not in bodies:
            out.append(Finding("readme.sections", README, f"the `## {section}` section is missing"))
    if "Progress" in bodies:
        out += _progress_findings(bodies["Progress"], README)
    if "License" in bodies:
        out += _text_findings("readme.license", "License", bodies["License"], [LINK_LICENSE], README)
    if "Dependencies" in bodies:
        deps = [x for x in bodies["Dependencies"] if x != ""]
        ok = (
            len(deps) >= 2
            and deps[0] == DEPENDENCIES_START
            and deps[-1] == DEPENDENCIES_END
            and all(re.fullmatch(r"- \[[^\]]+\]\([^)]+\)", x) for x in deps[1:-1])
        )
        if not ok:
            out.append(
                Finding(
                    "readme.dependencies",
                    README,
                    f"`## Dependencies` holds `{DEPENDENCIES_START}` list items `{DEPENDENCIES_END}`",
                )
            )
    if (root / PROGRESS_FILE).is_file():
        out += _progress_sync_findings(root, text)
    return out


def _fenced(text: str, number: int) -> bool:
    fenced = False
    for line in text.splitlines()[: number - 1]:
        if line.startswith("```"):
            fenced = not fenced
    return fenced
