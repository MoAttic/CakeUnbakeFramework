"""The spec command: the binary anatomy handbook of a repository, generated from the docblocks of its real code.

The generator reads every unit under the include and src folders, headers and sources alike, and skips any folder
named `lib`, `sdk` or `Sdk`. What it writes under `docs/`:

- `Header/Header.md`: every header, the page it belongs to, and the types and prototypes it declares.
- `Blobs/Blobs.md`: every `@blob` tag of the code, linked to the symbol that carries it.
- Mirrored code pages under `docs/<root>/...` matching the exact folder structure, casing and nesting of the code
  (`src/`, `Source/`, `include/`, `Include/`). A header and a source with the same stem and subpath pair onto the
  source page with a Data section and a Functions section. Header-only units stay under their own include root.
- `Artifacts/overview-<version>.svg`: on a decomp with a `map_link`, the overview picture that Home links to the map.
- one marked block in each of `Home.md` and `_Sidebar.md`.
- `Findings/`: an optional folder of human authored pages. The generator keeps the hand text and writes a marked
  navbar block on top and a marked Related footer block at the bottom of each page.

Every mirrored code page opens with a navbar `Prev | Up | Next` and closes with a Related footer: `Uses` and `Used By`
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
CODE_DOC_ROOTS = frozenset((*SOURCE_DIRS, *INCLUDE_DIRS))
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
LINK_TARGET = re.compile(r"\]\(([^)\s#]+)(?:#[\w-]*)?\)")
RESERVED = frozenset({"Home", "Header", "Blobs", "Meta"})
GENERATED = "<!-- cakeunbake:generated, do not edit by hand -->"
BEGIN = "<!-- cakeunbake:modules:begin -->"
END = "<!-- cakeunbake:modules:end -->"
BLOCK = re.compile(r"/\*\*(?!/)(.*?)\*/", re.S)
TAG = re.compile(r"^@(\w+)\b\s*(.*)$", re.S)
MODULE_TAG = re.compile(r"^[ \t]*(?:/\*\*|\*)?[ \t]*@module\b", re.M)
INCLUDE = re.compile(r'^[ \t]*#[ \t]*include[ \t]*["<]([^">\n]+)[">]', re.M)


class SpecError(ProjectError):
    """The code cannot become a handbook: a stale tag or a reserved root name."""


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
    """One mirrored code page: exact root folder, exact nested folders, and exact stem casing."""

    name: str
    dirs: tuple[str, ...]
    root_dir: str = ""
    sources: list[str] = field(default_factory=list)
    symbols: list[Symbol] = field(default_factory=list)
    uses: list[str] = field(default_factory=list)
    used_by: list[str] = field(default_factory=list)

    def of(self, section: str) -> list[Symbol]:
        return [s for s in self.symbols if s.section == section]

    @property
    def relpath(self) -> Path:
        parts = ((self.root_dir,) if self.root_dir else ()) + self.dirs
        return Path(*parts, f"{self.name}.md")

    @property
    def key(self) -> str:
        return self.relpath.with_suffix("").as_posix()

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


def anchor(heading: str) -> str:
    """The GitHub heading anchor of a heading text."""
    return re.sub(r"[^a-z0-9 _-]", "", heading.lower()).replace(" ", "-")


def rel_link(from_page: Path, to_page: Path, frag: str = "") -> str:
    """Relative POSIX Markdown link from `from_page` to `to_page`, preserving exact casing."""
    target = os.path.relpath(to_page.as_posix(), from_page.parent.as_posix()).replace(os.sep, "/")
    return f"{target}#{frag}" if frag else target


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


def split_code_path(rel: str) -> tuple[str, tuple[str, ...], str]:
    """Split a repo-relative unit path into `(root_dir, sub_dirs, stem)` with exact casing."""
    parts = Path(rel).parts
    if len(parts) > 1 and parts[0] in CODE_DOC_ROOTS:
        return parts[0], tuple(parts[1:-1]), Path(rel).stem
    return "", tuple(parts[:-1]), Path(rel).stem


def _strip_root(rel: str) -> str:
    parts = Path(rel).parts
    return Path(*parts[1:]).as_posix() if len(parts) > 1 and parts[0] in CODE_DOC_ROOTS else rel


def _owner(target: str, from_rel: str, units: dict[str, str]) -> str | None:
    """The page key of the unit that an `#include` target names, or None for a system or library header."""
    wanted = os.path.normpath(target).replace(os.sep, "/")
    near = os.path.normpath(os.path.join(os.path.dirname(from_rel), target)).replace(os.sep, "/")
    for rel in sorted(units):
        if wanted in (rel, _strip_root(rel)) or near == rel or rel.endswith(f"/{wanted}"):
            return units[rel]
    return None


def build_pages(root: Path, sources: list[Path]) -> list[Page]:
    """The mirrored pages of the units, sorted by folder then name, with `Uses` and `Used By` from includes.

    A unit with no symbol gives no page. A header and a source with one stem and subpath pair onto the source page;
    header-only units stay under their own include root with exact casing and nesting.
    """
    parsed: list[tuple[str, str, tuple[str, ...], str, list[Symbol]]] = []
    texts: dict[str, str] = {}
    source_roots: dict[tuple[tuple[str, ...], str], str] = {}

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
        top, dirs, stem = split_code_path(rel)
        parsed.append((rel, top, dirs, stem, found))
        if not is_header(rel) and top in SOURCE_DIRS:
            source_roots.setdefault((dirs, stem), top)

    grouped: dict[tuple[str, tuple[str, ...], str], Page] = {}
    for rel, top, dirs, stem, found in parsed:
        if is_header(rel) and top in INCLUDE_DIRS and (dirs, stem) in source_roots:
            target_root = source_roots[(dirs, stem)]
        else:
            target_root = top
        if not target_root and not dirs and stem in RESERVED:
            raise SpecError(f"{rel} becomes the page {stem}, a name the handbook keeps, rename it")
        page = grouped.setdefault((target_root, dirs, stem), Page(stem, dirs, target_root))
        page.sources.append(rel)
        page.symbols += found

    pages = sorted(grouped.values(), key=lambda p: (p.root_dir, p.dirs, p.name))
    for page in pages:
        page.sources = sorted(page.sources)
        page.symbols = _merge(page.symbols)
        counts: dict[str, int] = {}
        for symbol in page.symbols:
            base = anchor(symbol.title)
            symbol.anchor = base if counts.get(base, 0) == 0 else f"{base}-{counts[base]}"
            counts[base] = counts.get(base, 0) + 1

    owner_of = {rel: page.key for page in pages for rel in page.sources}
    by_key = {p.key: p for p in pages}
    for page in pages:
        uses: set[str] = set()
        for rel in page.sources:
            for target in INCLUDE.findall(texts[rel]):
                key = _owner(target, rel, owner_of)
                if key and key != page.key:
                    uses.add(key)
        page.uses = sorted(uses)
        for key in page.uses:
            by_key[key].used_by.append(page.key)
    for page in pages:
        page.used_by = sorted(set(page.used_by))
    return pages


def _labels(pages: list[Page]) -> dict[str, str]:
    """Display label per page key: exact stem when unique, exact key when multiple folders share a stem."""
    counts: dict[str, int] = {}
    for p in pages:
        counts[p.name] = counts.get(p.name, 0) + 1
    return {p.key: (p.name if counts[p.name] == 1 else p.key) for p in pages}


def _page_links(from_page: Path, keys: list[str], by_key: dict[str, Page], labels: dict[str, str]) -> str:
    if not keys:
        return "none"
    return ", ".join(f"[{labels[k]}]({rel_link(from_page, by_key[k].relpath)})" for k in keys)


def navbar(pages: list[Page], i: int) -> str:
    """The top breadcrumb of page `i`: Prev, Up and Next. Up is Home. A missing end reads as plain text."""
    page = pages[i]
    prev = f"[Prev]({rel_link(page.relpath, pages[i - 1].relpath)})" if i > 0 else "Prev"
    up = f"[Up]({rel_link(page.relpath, Path(HOME))})"
    nxt = f"[Next]({rel_link(page.relpath, pages[i + 1].relpath)})" if i + 1 < len(pages) else "Next"
    return f"{prev} | {up} | {nxt}"


def source_page(pages: list[Page], i: int, by_key: dict[str, Page], labels: dict[str, str]) -> str:
    """One mirrored code page: navbar, Data and Functions sections with bugs/hazards inline, and Related footer."""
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
    blobs = f"[Blobs]({rel_link(page.relpath, Path(BLOBS_PAGE), anchor(page.key))})" if page.blobs else "none"
    lines += ["---", "", "## Related", ""]
    lines += [
        f"- Uses: {_page_links(page.relpath, page.uses, by_key, labels)}",
        f"- Used By: {_page_links(page.relpath, page.used_by, by_key, labels)}",
        f"- Related Blobs: {blobs}",
    ]
    return "\n".join(lines).rstrip() + "\n"


def header_page(pages: list[Page], labels: dict[str, str]) -> str:
    """`Header/Header.md`: each header with its page and every symbol it declares, bug and hazard notes inline."""
    here = Path(HEADER_PAGE)
    lines = [
        GENERATED,
        "",
        f"[Up]({rel_link(here, Path(HOME))})",
        "",
        "# Header",
        "",
        "Every header of the code and the symbols it declares.",
        "",
    ]
    owned = sorted(((rel, p) for p in pages for rel in p.sources if is_header(rel)), key=lambda pair: pair[0])
    for rel, page in owned:
        lbl = labels[page.key]
        lines += [f"## {rel}", "", f"Page: [{lbl}]({rel_link(here, page.relpath)})", ""]
        for s in (s for s in page.symbols if s.path == rel):
            notes = [*(f"Bug: {b}" for b in s.doc.bugs), *(f"Hazard: {h}" for h in s.doc.hazards)]
            text = " ".join([s.doc.summary or "No docblock yet.", *notes])
            lines.append(f"- [{lbl} {s.title}]({rel_link(here, page.relpath, s.anchor)}): {text}")
        lines.append("")
    if not owned:
        lines.append("No header holds a docblock yet.")
    return "\n".join(lines).rstrip() + "\n"


def blobs_page(pages: list[Page], labels: dict[str, str]) -> str:
    """`Blobs/Blobs.md`: every `@blob` tag, one section per page, each linked to the symbol that carries it."""
    here = Path(BLOBS_PAGE)
    lines = [
        GENERATED,
        "",
        f"[Up]({rel_link(here, Path(HOME))})",
        "",
        "# Blobs",
        "",
        "Every `@blob` tag of the code, linked to its symbol.",
        "",
    ]
    count = 0
    for page in pages:
        if not page.blobs:
            continue
        lbl = labels[page.key]
        lines += [f"## {page.key}", ""]
        for s, text in page.blobs:
            lines.append(f"- [{lbl} {s.title}]({rel_link(here, page.relpath, s.anchor)}): {text}")
            count += 1
        lines.append("")
    if not count:
        lines.append("No `@blob` tag in the code yet.")
    return "\n".join(lines).rstrip() + "\n"


def _count(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def tree_lines(pages: list[Page], counts: bool, base: int = 0) -> list[str]:
    """The mirrored code tree for one root folder as a nested list: pages first, then sub folders."""
    lines: list[str] = []

    def walk(prefix: tuple[str, ...]) -> None:
        depth = len(prefix) + base
        for p in pages:
            if p.dirs == prefix:
                note = ""
                if counts:
                    note = f": {_count(len(p.of(DATA)), 'type')}, {_count(len(p.of(FUNCTIONS)), 'function')}"
                lines.append(f"{'  ' * depth}- [{p.name}]({p.relpath.as_posix()}){note}")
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
        f"- [Header]({HEADER_PAGE}): every header and the symbols it declares.",
        f"- [Blobs]({BLOBS_PAGE}): every `@blob` tag of the code.",
    ]
    roots = sorted({p.root_dir for p in pages})
    if roots:
        for root_dir in roots:
            sub = [p for p in pages if p.root_dir == root_dir]
            lines += ["", f"### {root_dir or SOURCE}", ""]
            lines += tree_lines(sub, counts=True)
    else:
        lines += ["", f"### {SOURCE}", "", "No source page has a docblock yet."]
    if findings:
        lines += ["", "### Findings", "", *(f"- [{n}]({FINDINGS}/{n}.md)" for n in findings)]
    return "\n".join([*lines, END]) + "\n"


def sidebar_block(pages: list[Page], findings: list[str]) -> str:
    lines = [BEGIN, f"- [Header]({HEADER_PAGE})", f"- [Blobs]({BLOBS_PAGE})"]
    roots = sorted({p.root_dir for p in pages})
    if roots:
        for root_dir in roots:
            sub = [p for p in pages if p.root_dir == root_dir]
            lines += [f"- {root_dir or SOURCE}", *tree_lines(sub, False, base=1)]
    else:
        lines.append(f"- {SOURCE}")
    if findings:
        lines += [f"- {FINDINGS}", *(f"  - [{n}]({FINDINGS}/{n}.md)" for n in findings)]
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

    `Uses` are the mirrored code pages the finding links, `Used By` the findings that link it, and `Related Blobs` is
    the Blobs link when the finding links it.
    """
    paths = finding_paths(out)
    bodies = {p: _finding_body(p.read_text(encoding="utf-8")) for p in paths}
    by_rel = {p.relpath.as_posix(): p for p in pages}
    by_key = {p.key: p for p in pages}
    labels = _labels(pages)
    finding_stems = {p.stem for p in paths}

    linked_pages: dict[Path, set[str]] = {p: set() for p in paths}
    linked_findings: dict[Path, set[str]] = {p: set() for p in paths}
    links_blobs: dict[Path, bool] = {p: False for p in paths}

    for path, body in bodies.items():
        here_rel = path.relative_to(out)
        for raw in LINK_TARGET.findall(body):
            if raw.startswith(("http://", "https://", "mailto:")):
                continue
            norm = os.path.normpath(os.path.join(here_rel.parent.as_posix(), raw)).replace(os.sep, "/")
            if norm in by_rel:
                linked_pages[path].add(by_rel[norm].key)
            elif f"{norm}.md" in by_rel:
                linked_pages[path].add(by_rel[f"{norm}.md"].key)
            if norm == BLOBS_PAGE or raw in ("Blobs", "Blobs.md"):
                links_blobs[path] = True
            stem = Path(raw).stem
            if stem in finding_stems:
                linked_findings[path].add(stem)

    result: dict[Path, str] = {}
    for i, path in enumerate(paths):
        here_rel = path.relative_to(out)
        prev = f"[Prev]({paths[i - 1].name})" if i > 0 else "Prev"
        up = f"[Up]({rel_link(here_rel, Path(HOME))})"
        nxt = f"[Next]({paths[i + 1].name})" if i + 1 < len(paths) else "Next"
        used_by = sorted(q.stem for q in paths if q != path and path.stem in linked_findings[q])
        used_by_txt = ", ".join(f"[{n}]({n}.md)" for n in used_by) if used_by else "none"
        blobs = f"[Blobs]({rel_link(here_rel, Path(BLOBS_PAGE))})" if links_blobs[path] else "none"
        top = f"{NAV_BEGIN}\n{prev} | {up} | {nxt}\n{NAV_END}"
        foot = [
            FOOT_BEGIN,
            "---",
            "",
            "## Related",
            "",
            f"- Uses: {_page_links(here_rel, sorted(linked_pages[path]), by_key, labels)}",
            f"- Used By: {used_by_txt}",
            f"- Related Blobs: {blobs}",
            FOOT_END,
        ]
        result[path] = f"{top}\n\n{bodies[path]}\n\n" + "\n".join(foot) + "\n"
    return result


def generate(pages: list[Page], out: Path, overview: Overview | None = None) -> dict[Path, str]:
    """Every file the generator owns, as path and full text. `Home.md` and `_Sidebar.md` keep their own text."""
    by_key = {p.key: p for p in pages}
    labels = _labels(pages)
    files = {out / HEADER_PAGE: header_page(pages, labels), out / BLOBS_PAGE: blobs_page(pages, labels)}
    for i, page in enumerate(pages):
        files[out / page.relpath] = source_page(pages, i, by_key, labels)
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
