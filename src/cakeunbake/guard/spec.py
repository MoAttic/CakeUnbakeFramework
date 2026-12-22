"""The spec command: the binary anatomy handbook of a repository, generated from the docblocks of its real code.

The generator reads every unit under the include and src folders, headers and sources alike, and skips any folder
named `lib`, `sdk` or `Sdk`. What it writes under `docs/`:

- `Header/Header.md`: every header, the page it belongs to, and the types and prototypes it declares.
- `Blobs/Blobs.md`: every `@blob` tag of the code, linked to the symbol that carries it.
- `Source/`: the source tree mirrored one to one. A header and a source with the same stem and the same folder below
  `include` or `src` become one PascalCase page with a Data section and a Functions section.
- `Artifacts/overview-<version>.svg`: on a decomp with a `map_link`, the overview picture that Home links to the map.
- one marked block in each of `Home.md` and `_Sidebar.md`.
- `Findings/`: an optional folder of human authored pages. The generator keeps the hand text and writes a marked
  navbar block on top and a marked Related footer block at the bottom of each page.

Every page of `Source/` opens with a navbar `Prev | Up | Next` and closes with a Related footer: `Uses` and `Used By`
come from the real `#include` lines, and `Related Blobs` link the `@blob` tags of the page.

The docblock tags, read on a function, a struct, a union and an enum:

- `@behavior text`: what the symbol does, as seen from outside. Required on every public function and struct.
- `@invariant text`: what always holds around the symbol.
- `@bug text`: a bug of the original game. The page prints it right on the symbol.
- `@hazard text`: a pointer or memory hazard. The page prints it right on the symbol.
- `@blob text`: the span of the binary the symbol owns. `Blobs.md` lists it.
- `@param`, `@return` and `@note` as the `style.javadoc` rule reads them.

The `@module` tag is gone. The path of the unit names its page, so a unit that still carries one fails the run.

Public means a non static function, and a struct or union defined in a header. A documented prototype in a header
is a function of the page. A definition of the same signature takes its place and keeps the better docblock.

`check` compares all of it with the disk and names every stale file.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

from cakeunbake.guard.cache import Finding
from cakeunbake.guard.hygiene import tracked_files
from cakeunbake.guard.lint import PARAM_TAG, doc_parts, docblock, is_library_path, tracked_sources
from cakeunbake.guard.source import definitions, language, strip, type_definitions
from cakeunbake.language import is_header
from cakeunbake.project import Project, ProjectError

SKIPPED_DIRS = frozenset({"lib", "sdk", "Sdk"})
SOURCE_DIRS = ("src", "Source")
INCLUDE_DIRS = ("include", "Include")
DOCS = "docs"
SOURCE = "Source"
HEADER = "Header"
BLOBS = "Blobs"
ARTIFACTS = "Artifacts"
DATA = "Data"
FUNCTIONS = "Functions"
HOME = "Home.md"
SIDEBAR = "_Sidebar.md"
HEADER_PAGE = f"{HEADER}/{HEADER}.md"
BLOBS_PAGE = f"{BLOBS}/{BLOBS}.md"
FINDINGS = "Findings"
NAV_BEGIN = "<!-- cakeunbake:nav:begin -->"
NAV_END = "<!-- cakeunbake:nav:end -->"
FOOT_BEGIN = "<!-- cakeunbake:related:begin -->"
FOOT_END = "<!-- cakeunbake:related:end -->"
LINK_NAME = re.compile(r"\]\(([A-Za-z][A-Za-z0-9]*)(?:#[\w-]*)?\)")
RESERVED = frozenset({"Home", "Header", "Blobs", "Meta"})
GENERATED = "<!-- cakeunbake:generated, do not edit by hand -->"
BEGIN = "<!-- cakeunbake:modules:begin -->"
END = "<!-- cakeunbake:modules:end -->"
PASCAL = re.compile(r"(?!.*[A-Z]{3})(?=[A-Za-z0-9]*[a-z0-9])[A-Z][A-Za-z0-9]*")
BLOCK = re.compile(r"/\*\*(?!/)(.*?)\*/", re.S)
TAG = re.compile(r"^@(\w+)\b\s*(.*)$", re.S)
MODULE_TAG = re.compile(r"^[ \t]*(?:/\*\*|\*)?[ \t]*@module\b", re.M)
INCLUDE = re.compile(r'^[ \t]*#[ \t]*include[ \t]*["<]([^">\n]+)[">]', re.M)


class SpecError(ProjectError):
    """The code cannot become a handbook: a name with no PascalCase form, a stale tag, or one name twice."""


@dataclass(frozen=True)
class Overview:
    """The overview picture of a decomp: the map it links to and the version it is named for."""

    link: str
    version: str

    @property
    def file(self) -> str:
        return f"overview-{self.version}.svg"


def overview_of(project: Project) -> Overview | None:
    """The overview of a project, or None when it sets no `map_link`."""
    return Overview(project.map_link, project.map_version) if project.map_link else None


@dataclass
class Doc:
    summary: str = ""
    params: list[tuple[str, str]] = field(default_factory=list)
    returns: str = ""
    notes: list[str] = field(default_factory=list)
    behaviors: list[str] = field(default_factory=list)
    invariants: list[str] = field(default_factory=list)
    bugs: list[str] = field(default_factory=list)
    hazards: list[str] = field(default_factory=list)
    blobs: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (
            self.summary
            or self.params
            or self.returns
            or self.notes
            or self.behaviors
            or self.invariants
            or self.bugs
            or self.hazards
            or self.blobs
        )


@dataclass
class Symbol:
    name: str
    kind: str
    line: int
    signature: str
    public: bool
    path: str = ""
    doc: Doc = field(default_factory=Doc)
    anchor: str = ""
    prototype: bool = False

    @property
    def title(self) -> str:
        return self.name if self.kind == "function" else f"{self.kind} {self.name}"

    @property
    def section(self) -> str:
        return FUNCTIONS if self.kind == "function" else DATA


@dataclass
class Page:
    """One page of `Source/`: the units of one stem in one mirrored folder."""

    name: str
    dirs: tuple[str, ...]
    sources: list[str] = field(default_factory=list)
    symbols: list[Symbol] = field(default_factory=list)
    uses: list[str] = field(default_factory=list)
    used_by: list[str] = field(default_factory=list)

    def of(self, section: str) -> list[Symbol]:
        return [s for s in self.symbols if s.section == section]

    @property
    def relpath(self) -> Path:
        return Path(SOURCE, *self.dirs, f"{self.name}.md")

    @property
    def blobs(self) -> list[tuple[Symbol, str]]:
        return [(s, text) for s in self.symbols for text in s.doc.blobs]


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def parse_doc(body: str) -> Doc:
    """The tags of one docblock body."""
    summary, tags = doc_parts(body)
    doc = Doc(summary=_flat(summary))
    for tag in tags:
        if m := PARAM_TAG.match(tag):
            doc.params.append((m.group(1), _flat(m.group(2))))
            continue
        found = TAG.match(tag)
        if not found:
            continue
        name, text = found.group(1), _flat(found.group(2))
        if name in ("return", "returns"):
            doc.returns = text
        elif name == "note":
            doc.notes.append(text)
        elif name in ("behavior", "invariant", "bug", "hazard", "blob"):
            getattr(doc, f"{name}s").append(text)
    return doc


def _symbol_doc(text: str, start: int) -> Doc:
    body = docblock(text, start)
    return Doc() if body is None else parse_doc(body)


def symbols(text: str, rel: str) -> list[Symbol]:
    """Every function, prototype and struct, union or enum definition of a source text with its docblock.

    A prototype counts only in a header and only with a docblock, so a bare declaration adds no page.
    """
    code = strip(text)
    header = is_header(rel)
    out: list[Symbol] = []
    for d in definitions(code):
        doc = _symbol_doc(text, d.start)
        if not d.body and not (header and not doc.empty):
            continue
        head = _flat(d.header_text)
        signature = f"{head}{'' if head.endswith('*') else ' '}{d.name}({_flat(d.params)})"
        out.append(Symbol(d.name, "function", d.line, signature, not d.static, rel, doc, prototype=not d.body))
    for t in type_definitions(code):
        signature = f"{t.kind} {t.name}" + (f" (typedef {t.alias})" if t.alias else "")
        public = header and t.kind == "struct"
        out.append(Symbol(t.name, t.kind, t.line, signature, public, rel, _symbol_doc(text, t.start)))
    return sorted(out, key=lambda s: s.line)


def pascal(part: str) -> str:
    """The PascalCase of a path part: `actor_ai` and `actor-ai` and `actorAi` all give `ActorAi`."""
    words: list[str] = []
    for chunk in re.split(r"[^A-Za-z0-9]+", part):
        words += re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", chunk)
    if any(len(w) > 1 for w in words):
        merged: list[str] = []
        run: list[str] = []
        for w in words:
            if len(w) == 1 and w.isalpha():
                run.append(w)
            else:
                if len(run) >= 2:
                    merged.append("".join(run))
                else:
                    merged.extend(run)
                run = []
                merged.append(w)
        if len(run) >= 2:
            merged.append("".join(run))
        else:
            merged.extend(run)
        words = merged
    name = "".join(w.capitalize() for w in words)
    if not PASCAL.fullmatch(name):
        raise SpecError(f"{part!r} has no PascalCase form, rename it so each word has two or more characters")
    return name


def anchor(heading: str) -> str:
    """The GitHub heading anchor of a heading text."""
    return re.sub(r"[^a-z0-9 _-]", "", heading.lower()).replace(" ", "-")


def _merge(found: list[Symbol]) -> list[Symbol]:
    """One symbol per kind and signature. A definition replaces its prototype and keeps the fuller docblock."""
    kept: dict[tuple[str, str], Symbol] = {}
    for s in found:
        key = (s.kind, s.signature)
        old = kept.get(key)
        if old is None:
            kept[key] = s
            continue
        if old.prototype and not s.prototype:
            winner, other = s, old
        else:
            winner, other = old, s
        if winner.doc.empty:
            winner.doc = other.doc
        kept[key] = winner
    return list(kept.values())


def mirror_dirs(rel: str) -> tuple[str, ...]:
    """The folders of a unit below its include or src root, kept as written: `src/game/ai/pick.c` gives `game/ai`."""
    parts = Path(rel).parts[:-1]
    if parts and parts[0] in (*SOURCE_DIRS, *INCLUDE_DIRS):
        parts = parts[1:]
    return tuple(parts)


def _strip_root(rel: str) -> str:
    parts = Path(rel).parts
    return Path(*parts[1:]).as_posix() if len(parts) > 1 and parts[0] in (*SOURCE_DIRS, *INCLUDE_DIRS) else rel


def _owner(target: str, from_rel: str, units: dict[str, str]) -> str | None:
    """The page key of the unit that an `#include` target names, or None for a system or library header."""
    wanted = os.path.normpath(target).replace(os.sep, "/")
    near = os.path.normpath(os.path.join(os.path.dirname(from_rel), target)).replace(os.sep, "/")
    for rel in sorted(units):
        if wanted in (rel, _strip_root(rel)) or near == rel or rel.endswith(f"/{wanted}"):
            return units[rel]
    return None


def build_pages(root: Path, sources: list[Path]) -> list[Page]:
    """The pages of the units, sorted by folder then name, with their `Uses` and `Used By` filled from the includes.

    A unit with no symbol gives no page. A header and a source with one stem in one folder give one page.
    """
    grouped: dict[tuple[tuple[str, ...], str], Page] = {}
    texts: dict[str, str] = {}
    for path in sorted(set(sources)):
        rel = Path(os.path.relpath(path, root)).as_posix()
        if SKIPPED_DIRS & set(Path(rel).parts[:-1]):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if MODULE_TAG.search(text):
            raise SpecError(f"{rel} carries @module, the tag is gone: the path of the unit names its page, delete it")
        texts[rel] = text
        found = symbols(text, rel)
        if not found:
            continue
        dirs = mirror_dirs(rel)
        page = grouped.setdefault((dirs, Path(rel).stem), Page(pascal(Path(rel).stem), dirs))
        page.sources.append(rel)
        page.symbols += found
    pages = sorted(grouped.values(), key=lambda p: (p.dirs, p.name))
    same_folder: dict[tuple[tuple[str, ...], str], Page] = {}
    for page in pages:
        key = (page.dirs, page.name)
        if key in same_folder:
            first = same_folder[key]
            raise SpecError(f"{page.sources[0]} and {first.sources[0]} both become the page {page.name}, rename one")
        same_folder[key] = page
    counts_by_name: dict[str, int] = {}
    for page in pages:
        counts_by_name[page.name] = counts_by_name.get(page.name, 0) + 1
    for page in pages:
        if page.name in RESERVED and not page.dirs:
            raise SpecError(f"{page.sources[0]} becomes the page {page.name}, a name the handbook keeps, rename it")
        if (page.name in RESERVED or counts_by_name[page.name] > 1) and page.dirs:
            prefix = "".join(pascal(d) for d in page.dirs)
            page.name = f"{prefix}{page.name}"
    seen: dict[str, Page] = {}
    for page in pages:
        if page.name in RESERVED:
            raise SpecError(f"{page.sources[0]} becomes the page {page.name}, a name the handbook keeps, rename it")
        if page.name in seen:
            first = seen[page.name]
            raise SpecError(f"{page.sources[0]} and {first.sources[0]} both become the page {page.name}, rename one")
        seen[page.name] = page
        page.symbols = _merge(page.symbols)
        counts: dict[str, int] = {}
        for symbol in page.symbols:
            base = anchor(symbol.title)
            symbol.anchor = base if counts.get(base, 0) == 0 else f"{base}-{counts[base]}"
            counts[base] = counts.get(base, 0) + 1
    owner_of = {rel: page.name for page in pages for rel in page.sources}
    by_name = {p.name: p for p in pages}
    for page in pages:
        uses: set[str] = set()
        for rel in page.sources:
            for target in INCLUDE.findall(texts[rel]):
                name = _owner(target, rel, owner_of)
                if name and name != page.name:
                    uses.add(name)
        page.uses = sorted(uses)
        for name in page.uses:
            by_name[name].used_by.append(page.name)
    for page in pages:
        page.used_by = sorted(set(page.used_by))
    return pages


def _link(page: Page, s: Symbol) -> str:
    return f"[{page.name} {s.title}]({page.name}#{s.anchor})"


def _names(names: list[str], anchor_name: str = "") -> str:
    return ", ".join(f"[{n}]({n}{anchor_name})" for n in names) if names else "none"


def navbar(pages: list[Page], i: int) -> str:
    """The top breadcrumb of page `i`: Prev, Up and Next. Up is Home. A missing end reads as plain text."""
    prev = f"[Prev]({pages[i - 1].name})" if i > 0 else "Prev"
    nxt = f"[Next]({pages[i + 1].name})" if i + 1 < len(pages) else "Next"
    return f"{prev} | [Up](Home) | {nxt}"


def source_page(pages: list[Page], i: int) -> str:
    """One page of `Source/`: navbar, a Data and a Functions section with each bug and hazard on its symbol, footer."""
    page = pages[i]
    lines = [GENERATED, "", navbar(pages, i), "", f"# {page.name}", ""]
    lines += ["Source: " + ", ".join(f"`{s}`" for s in page.sources), ""]
    for section in (DATA, FUNCTIONS):
        lines += [f"## {section}", ""]
        found = page.of(section)
        if not found:
            lines += ["None.", ""]
        for s in found:
            end = ";" if s.kind == "function" else ""
            lines += [f"### {s.title}", "", "```c", f"{s.signature}{end}", "```", ""]
            for label, items in (
                ("Original bug", s.doc.bugs),
                ("Pointer hazard", s.doc.hazards),
                ("Blob", s.doc.blobs),
            ):
                lines += [f"{label}: {item}" for item in items]
                if items:
                    lines.append("")
            lines += [s.doc.summary or "No docblock yet.", ""]
            for title, items in (("Behavior", s.doc.behaviors), ("Invariants", s.doc.invariants)):
                if items:
                    lines += [f"{title}:", ""] + [f"- {item}" for item in items] + [""]
            if s.doc.params:
                lines += ["Parameters:", ""] + [f"- `{n}`: {d}" for n, d in s.doc.params] + [""]
            if s.doc.returns:
                lines += [f"Returns: {s.doc.returns}", ""]
            lines += [f"Note: {n}" for n in s.doc.notes]
            if s.doc.notes:
                lines.append("")
    blobs = _names(["Blobs"], f"#{anchor(page.name)}") if page.blobs else "none"
    lines += ["---", "", "## Related", ""]
    lines += [f"- Uses: {_names(page.uses)}", f"- Used By: {_names(page.used_by)}", f"- Related Blobs: {blobs}"]
    return "\n".join(lines).rstrip() + "\n"


def header_page(pages: list[Page]) -> str:
    """`Header/Header.md`: each header with its page and every symbol it declares, bug and hazard notes inline."""
    lines = [
        GENERATED,
        "",
        "[Up](Home)",
        "",
        "# Header",
        "",
        "Every header of the code and the symbols it declares.",
        "",
    ]
    owned = sorted(((rel, p) for p in pages for rel in p.sources if is_header(rel)), key=lambda pair: pair[0])
    for rel, page in owned:
        lines += [f"## {rel}", "", f"Page: [{page.name}]({page.name})", ""]
        for s in (s for s in page.symbols if s.path == rel):
            notes = [*(f"Bug: {b}" for b in s.doc.bugs), *(f"Hazard: {h}" for h in s.doc.hazards)]
            text = " ".join([s.doc.summary or "No docblock yet.", *notes])
            lines.append(f"- {_link(page, s)}: {text}")
        lines.append("")
    if not owned:
        lines.append("No header holds a docblock yet.")
    return "\n".join(lines).rstrip() + "\n"


def blobs_page(pages: list[Page]) -> str:
    """`Blobs/Blobs.md`: every `@blob` tag, one section per page, each linked to the symbol that carries it."""
    lines = [GENERATED, "", "[Up](Home)", "", "# Blobs", "", "Every `@blob` tag of the code, linked to its symbol.", ""]
    count = 0
    for page in pages:
        if not page.blobs:
            continue
        lines += [f"## {page.name}", ""]
        for s, text in page.blobs:
            lines.append(f"- {_link(page, s)}: {text}")
            count += 1
        lines.append("")
    if not count:
        lines.append("No `@blob` tag in the code yet.")
    return "\n".join(lines).rstrip() + "\n"


def _count(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def tree_lines(pages: list[Page], counts: bool, base: int = 0) -> list[str]:
    """The mirrored source tree as a nested list: a folder, its own pages, then its sub folders."""
    lines: list[str] = []

    def walk(prefix: tuple[str, ...]) -> None:
        depth = len(prefix) + base
        for p in pages:
            if p.dirs == prefix:
                note = ""
                if counts:
                    note = f": {_count(len(p.of(DATA)), 'type')}, {_count(len(p.of(FUNCTIONS)), 'function')}"
                lines.append(f"{'  ' * depth}- [{p.name}]({p.name}){note}")
        width = len(prefix)
        for folder in sorted({p.dirs[width] for p in pages if len(p.dirs) > width and p.dirs[:width] == prefix}):
            lines.append(f"{'  ' * depth}- {folder}")
            walk((*prefix, folder))

    walk(())
    return lines


def overview_image(overview: Overview) -> str:
    return f"[![Overview]({ARTIFACTS}/{overview.file})]({overview.link})"


def home_block(pages: list[Page], overview: Overview | None, findings: list[str]) -> str:
    lines = [BEGIN, "## Anatomy", ""]
    if overview:
        lines += [overview_image(overview), ""]
    lines += [
        "- [Header](Header): every header and the symbols it declares.",
        "- [Blobs](Blobs): every `@blob` tag of the code.",
        "",
        "### Source",
        "",
    ]
    lines += tree_lines(pages, counts=True) or ["No source page has a docblock yet."]
    if findings:
        lines += ["", "### Findings", "", *(f"- [{n}]({n})" for n in findings)]
    return "\n".join([*lines, END]) + "\n"


def sidebar_block(pages: list[Page], findings: list[str]) -> str:
    lines = [BEGIN, "- [Header](Header)", "- [Blobs](Blobs)", f"- {SOURCE}", *tree_lines(pages, False, base=1)]
    if findings:
        lines += [f"- {FINDINGS}", *(f"  - [{n}]({n})" for n in findings)]
    return "\n".join([*lines, END]) + "\n"


def overview_svg(pages: list[Page], overview: Overview) -> str:
    """The overview picture: one bar per top folder, as wide as its function count, titled with the version."""
    tops: dict[str, tuple[int, int]] = {}
    for p in pages:
        top = p.dirs[0] if p.dirs else "(root)"
        types, funcs = tops.get(top, (0, 0))
        tops[top] = (types + len(p.of(DATA)), funcs + len(p.of(FUNCTIONS)))
    widest = max([f for _, f in tops.values()] + [1])
    height = 48 + 28 * max(len(tops), 1)
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        GENERATED,
        f'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="{height}" viewBox="0 0 640 {height}">',
        f"<title>Overview {escape(overview.version)}</title>",
        '<rect width="640" height="100%" fill="#ffffff"/>',
        f'<text x="12" y="28" font-family="sans-serif" font-size="18">Overview {escape(overview.version)}</text>',
    ]
    for row, (top, (types, funcs)) in enumerate(sorted(tops.items())):
        y = 48 + 28 * row
        width = max(4, round(380 * funcs / widest))
        out += [
            f'<text x="12" y="{y + 15}" font-family="sans-serif" font-size="13">{escape(top)}</text>',
            f'<rect x="140" y="{y}" width="{width}" height="20" fill="#3b6ea5"/>',
            f'<text x="{140 + width + 8}" y="{y + 15}" font-family="sans-serif" font-size="12">'
            f"{_count(types, 'type')}, {_count(funcs, 'function')}</text>",
        ]
    return "\n".join([*out, "</svg>"]) + "\n"


def splice(current: str | None, block: str, title: str) -> str:
    """The page text with the generated block in place: replaced when marked, appended when not, made when absent."""
    if current is None:
        return f"{title}\n\n{block}" if title else block
    start, end = current.find(BEGIN), current.find(END)
    if start >= 0 and end > start:
        return current[:start] + block.rstrip("\n") + current[end + len(END) :]
    return current.rstrip("\n") + "\n\n" + block


def finding_paths(out: Path) -> list[Path]:
    """The human authored pages of the optional `Findings/` folder, in reading order."""
    folder = out / FINDINGS
    return sorted(folder.rglob("*.md")) if folder.is_dir() else []


def _finding_body(text: str) -> str:
    """The hand written part of a finding: the text between the generated navbar and footer blocks."""
    if NAV_END in text:
        text = text.split(NAV_END, 1)[1]
    if FOOT_BEGIN in text:
        text = text.split(FOOT_BEGIN, 1)[0]
    return text.strip("\n")


def finding_texts(pages: list[Page], out: Path) -> dict[Path, str]:
    """Every finding with its generated navbar on top and Related footer at the bottom, hand text kept as written.

    `Uses` are the source pages the finding links, `Used By` the findings that link it, and `Related Blobs` is the
    Blobs link when the finding links it.
    """
    paths = finding_paths(out)
    bodies = {p: _finding_body(p.read_text(encoding="utf-8")) for p in paths}
    linked = {p: set(LINK_NAME.findall(b)) for p, b in bodies.items()}
    known = {pg.name for pg in pages}
    result: dict[Path, str] = {}
    for i, path in enumerate(paths):
        prev = f"[Prev]({paths[i - 1].stem})" if i > 0 else "Prev"
        nxt = f"[Next]({paths[i + 1].stem})" if i + 1 < len(paths) else "Next"
        used_by = sorted(q.stem for q in paths if q != path and path.stem in linked[q])
        blobs = "[Blobs](Blobs)" if "Blobs" in linked[path] else "none"
        top = f"{NAV_BEGIN}\n{prev} | [Up](Home) | {nxt}\n{NAV_END}"
        foot = [FOOT_BEGIN, "---", "", "## Related", "", f"- Uses: {_names(sorted(linked[path] & known))}"]
        foot += [f"- Used By: {_names(used_by)}", f"- Related Blobs: {blobs}", FOOT_END]
        result[path] = f"{top}\n\n{bodies[path]}\n\n" + "\n".join(foot) + "\n"
    return result


def generate(pages: list[Page], out: Path, overview: Overview | None = None) -> dict[Path, str]:
    """Every file the generator owns, as path and full text. `Home.md` and `_Sidebar.md` keep their own text."""
    files = {out / HEADER_PAGE: header_page(pages), out / BLOBS_PAGE: blobs_page(pages)}
    for i, page in enumerate(pages):
        files[out / page.relpath] = source_page(pages, i)
    if overview:
        ov_path = out / ARTIFACTS / overview.file
        keep_existing = (
            ov_path.is_file() and GENERATED not in ov_path.read_text(encoding="utf-8", errors="replace")[:200]
        )
        if not keep_existing:
            files[ov_path] = overview_svg(pages, overview)
    files.update(finding_texts(pages, out))
    found = [p.stem for p in finding_paths(out)]
    home_current = (out / HOME).read_text(encoding="utf-8") if (out / HOME).is_file() else None
    home_prefix = (
        home_current[: home_current.find(BEGIN)] if home_current and BEGIN in home_current else (home_current or "")
    )
    home_ov = None if (overview and overview.file in home_prefix) else overview
    blocks = ((HOME, home_block(pages, home_ov, found), "# Home"), (SIDEBAR, sidebar_block(pages, found), ""))
    for name, block, title in blocks:
        path = out / name
        current = path.read_text(encoding="utf-8") if path.is_file() else None
        files[path] = splice(current, block, title)
    return files


def _stray(out: Path, files: dict[Path, str]) -> list[Path]:
    """Generated files on disk that the code no longer asks for."""
    if not out.is_dir():
        return []
    stray = []
    for path in sorted(p for p in out.rglob("*") if p.suffix in (".md", ".svg")):
        head = path.read_text(encoding="utf-8", errors="replace")[:200]
        if GENERATED in head and path not in files:
            stray.append(path)
    return stray


def project_sources(project: Project) -> list[Path]:
    """The units a `cakeunbake.toml` project names under its src and include folders, minus its `lib/` code."""
    return [p for p in tracked_sources(project) if not is_library_path(project, p)]


def standalone_sources(root: Path, source: Path | None = None) -> list[Path]:
    """The units of a decomp with no `cakeunbake.toml`: `source`, else every `src`, `Source`, `include` folder.

    Any folder named `lib`, `sdk` or `Sdk` is skipped, which also covers `src/sdk/`.
    """
    bases = [source] if source is not None else [root / d for d in (*SOURCE_DIRS, *INCLUDE_DIRS)]
    found: set[Path] = set()
    for base in bases:
        if not base.is_dir():
            continue
        found.update(
            p
            for p in base.rglob("*")
            if p.is_file() and language(p.name) and not SKIPPED_DIRS & set(p.relative_to(base).parts[:-1])
        )
    return sorted(found)


def write_pages(root: Path, sources: list[Path], out: Path, overview: Overview | None = None) -> list[str]:
    """Write the handbook into `out` and delete every generated file the code no longer asks for."""
    pages = build_pages(root, sources)
    files = generate(pages, out, overview)
    lines: list[str] = []
    for stray in _stray(out, files):
        stray.unlink()
        lines.append(f"spec: removed {stray.relative_to(out).as_posix()}")
        folder = stray.parent
        while folder != out and not any(folder.iterdir()):
            folder.rmdir()
            folder = folder.parent
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    lines += [f"spec: {p.name}: {len(p.symbols)} symbols" for p in pages]
    return [*lines, f"spec: {len(pages)} pages in {out}"]


def _where(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)


def check_pages(root: Path, sources: list[Path], out: Path, overview: Overview | None = None) -> list[Finding]:
    """Parity: every generated file is on disk and exact, and none is left over or untracked."""
    try:
        pages = build_pages(root, sources)
    except SpecError as error:
        return [Finding("spec.name", _where(root, out), str(error))]
    files = generate(pages, out, overview)
    tracked = set(tracked_files(root)) if out.is_relative_to(root) else None
    found: list[Finding] = []
    for path, text in files.items():
        where = _where(root, path)
        if not path.is_file():
            found.append(Finding("spec.stale", where, "the generated file is missing, run cakeunbake spec"))
        elif path.read_text(encoding="utf-8", errors="replace") != text:
            found.append(Finding("spec.stale", where, "the generated file differs from the code, run cakeunbake spec"))
        elif tracked is not None and path not in tracked:
            found.append(Finding("spec.untracked", where, "the generated file is not tracked by git"))
    for path in _stray(out, files):
        found.append(Finding("spec.stale", _where(root, path), "no code asks for this generated file, delete it"))
    return found


def behavior_findings(root: Path, sources: list[Path]) -> list[Finding]:
    """One finding per public function or struct whose docblock has no `@behavior` text."""
    try:
        pages = build_pages(root, sources)
    except SpecError:
        return []
    return [
        Finding("spec.behavior", f"{s.path}:{s.line}", f"public {s.kind} {s.name} has no @behavior docblock")
        for p in pages
        for s in p.symbols
        if s.public and s.kind != "enum" and not any(s.doc.behaviors)
    ]


def check(root: Path, sources: list[Path], out: Path | None = None, overview: Overview | None = None) -> list[Finding]:
    """The whole repository gate of the handbook: parity first, then the `@behavior` coverage."""
    return check_pages(root, sources, out or root / DOCS, overview) + behavior_findings(root, sources)
