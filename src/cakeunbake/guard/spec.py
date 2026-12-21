"""The spec command: the handbook of a repository, generated from the docblocks of its real C and C++ code.

Every C or C++ unit outside `lib/` feeds a module. A module is every unit that shares a folder and a stem, so
`actor.h` and `actor.c` make one. Its page sits in nested layer folders under `Modules/`, one folder per source folder,
and its basename is the PascalCase of the whole path, so a flat GitHub Wiki link never collides.

The docblock tags, read on a function, a struct, a union and an enum:

- `@module text`: names what the unit is for. The block is a module block and documents no symbol.
- `@behavior text`: what the symbol does, as seen from outside. Required on every public function and struct.
- `@invariant text`: what always holds around the symbol.
- `@bug text`: a bug of the original game, listed in `OriginalBugs.md`.
- `@hazard text`: a pointer or memory hazard, listed in `PointerHazards.md`.
- `@param`, `@return` and `@note` as the `style.javadoc` rule reads them.

Public means a non static function definition, and a struct or union defined in a header.

The generator also owns the `Modules/` tree, `OriginalBugs.md`, `PointerHazards.md` and one marked block in each of
`Home.md` and `_Sidebar.md`. `check` compares all of it with the disk and names every stale file.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from cakeunbake.guard.cache import Finding
from cakeunbake.guard.hygiene import tracked_files
from cakeunbake.guard.lint import PARAM_TAG, doc_parts, docblock, is_library_path, tracked_sources
from cakeunbake.guard.source import HEADER_SUFFIXES, definitions, language, strip, type_definitions
from cakeunbake.project import Project, ProjectError

SKIPPED_DIRS = frozenset({"lib", "sdk", "Sdk"})
SOURCE_DIRS = ("src", "Source")
ROOT_DIRS = frozenset({"src", "source", "include", "inc"})
DOCS = "docs"
MODULES = "Modules"
HOME = "Home.md"
SIDEBAR = "_Sidebar.md"
BUGS_PAGE = "OriginalBugs.md"
HAZARDS_PAGE = "PointerHazards.md"
RESERVED = frozenset({"Home", "Meta", "OriginalBugs", "PointerHazards"})
GENERATED = "<!-- cakeunbake:generated, do not edit by hand -->"
BEGIN = "<!-- cakeunbake:modules:begin -->"
END = "<!-- cakeunbake:modules:end -->"
PASCAL = re.compile(r"[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)*")
BLOCK = re.compile(r"/\*\*(?!/)(.*?)\*/", re.S)
TAG = re.compile(r"^@(\w+)\b\s*(.*)$", re.S)


class SpecError(ProjectError):
    """The code cannot become a handbook: a name that has no PascalCase form, or two units with one name."""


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
    modules: list[str] = field(default_factory=list)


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

    @property
    def title(self) -> str:
        return self.name if self.kind == "function" else f"{self.kind} {self.name}"


@dataclass
class Module:
    name: str
    layers: list[str]
    sources: list[str] = field(default_factory=list)
    descriptions: list[str] = field(default_factory=list)
    symbols: list[Symbol] = field(default_factory=list)

    @property
    def relpath(self) -> Path:
        return Path(MODULES, *self.layers, f"{self.name}.md")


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
        elif name == "behavior":
            doc.behaviors.append(text)
        elif name == "invariant":
            doc.invariants.append(text)
        elif name == "bug":
            doc.bugs.append(text)
        elif name == "hazard":
            doc.hazards.append(text)
        elif name == "module":
            doc.modules.append(text)
    return doc


def _symbol_doc(text: str, start: int) -> Doc:
    body = docblock(text, start)
    if body is None:
        return Doc()
    doc = parse_doc(body)
    return Doc() if doc.modules else doc


def module_notes(text: str) -> list[str]:
    """What the `@module` blocks of a unit say, in order."""
    out: list[str] = []
    for found in BLOCK.finditer(text):
        doc = parse_doc(found.group(1))
        out += [_flat(f"{m} {doc.summary}") for m in doc.modules]
    return out


def symbols(text: str, rel: str) -> list[Symbol]:
    """Every function and struct, union or enum definition of a source text, with whatever its docblock says."""
    code = strip(text)
    header = rel.endswith(HEADER_SUFFIXES)
    out: list[Symbol] = []
    for d in definitions(code):
        if not d.body:
            continue
        head = _flat(d.header_text)
        signature = f"{head}{'' if head.endswith('*') else ' '}{d.name}({_flat(d.params)})"
        out.append(Symbol(d.name, "function", d.line, signature, not d.static, rel, _symbol_doc(text, d.start)))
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
    name = "".join(w.capitalize() for w in words)
    if not PASCAL.fullmatch(name):
        raise SpecError(f"{part!r} has no PascalCase form, rename it so each word has two or more characters")
    return name


def _module_key(rel: str) -> tuple[tuple[str, ...], str]:
    parts = rel.replace("\\", "/").split("/")
    if len(parts) > 1 and parts[0].lower() in ROOT_DIRS:
        parts = parts[1:]
    return tuple(parts[:-1]), parts[-1].rsplit(".", 1)[0]


def anchor(heading: str) -> str:
    """The GitHub heading anchor of a heading text."""
    return re.sub(r"[^a-z0-9 _-]", "", heading.lower()).replace(" ", "-")


def build_modules(root: Path, sources: list[Path]) -> list[Module]:
    """The modules of the units, sorted by layer then name. A unit with no symbol and no `@module` gives none."""
    grouped: dict[tuple[tuple[str, ...], str], Module] = {}
    for path in sorted(sources):
        rel = Path(os.path.relpath(path, root)).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        found = symbols(text, rel)
        notes = module_notes(text)
        if not found and not notes:
            continue
        key = _module_key(rel)
        layers = [pascal(p) for p in key[0]]
        name = "".join([*layers, pascal(key[1])])
        module = grouped.setdefault(key, Module(name, layers))
        module.sources.append(rel)
        module.descriptions += notes
        module.symbols += found
    modules = sorted(grouped.values(), key=lambda m: (m.layers, m.name))
    seen: dict[str, Module] = {}
    for module in modules:
        if module.name in RESERVED:
            raise SpecError(f"{module.sources[0]} would be the page {module.name}, a name the handbook keeps")
        if module.name in seen:
            raise SpecError(
                f"{module.sources[0]} and {seen[module.name].sources[0]} both become the page {module.name}, rename one"
            )
        seen[module.name] = module
        counts: dict[str, int] = {}
        for symbol in module.symbols:
            base = anchor(symbol.title)
            symbol.anchor = base if counts.get(base, 0) == 0 else f"{base}-{counts[base]}"
            counts[base] = counts.get(base, 0) + 1
    return modules


def module_page(module: Module) -> str:
    lines = [GENERATED, "", f"# {module.name}", "", "Source: " + ", ".join(f"`{s}`" for s in module.sources), ""]
    for text in module.descriptions:
        lines += [text, ""]
    for s in module.symbols:
        end = ";" if s.kind == "function" else ""
        lines += [f"## {s.title}", "", "```c", f"{s.signature}{end}", "```", ""]
        lines += [s.doc.summary or "No docblock yet.", ""]
        for title, items in (("Behavior", s.doc.behaviors), ("Invariants", s.doc.invariants)):
            if items:
                lines += [f"{title}:", ""] + [f"- {i}" for i in items] + [""]
        for title, items in (("Original bugs", s.doc.bugs), ("Pointer hazards", s.doc.hazards)):
            if items:
                lines += [f"{title}:", ""] + [f"- {i}" for i in items] + [""]
        if s.doc.params:
            lines += ["Parameters:", ""] + [f"- `{n}`: {d}" for n, d in s.doc.params] + [""]
        if s.doc.returns:
            lines += [f"Returns: {s.doc.returns}", ""]
        lines += [f"Note: {n}" for n in s.doc.notes]
        if s.doc.notes:
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def index_page(title: str, intro: str, modules: list[Module], tag: str) -> str:
    """The generated index of one tag: a link to the module page and the symbol for every tagged text."""
    lines = [GENERATED, "", f"# {title}", "", intro, ""]
    count = 0
    for module in modules:
        for s in module.symbols:
            for text in getattr(s.doc, tag):
                lines.append(f"- [{module.name} {s.title}]({module.name}#{s.anchor}): {text}")
                count += 1
    if not count:
        lines.append(f"No `@{tag[:-1]}` tag in the code yet.")
    return "\n".join(lines).rstrip() + "\n"


def _count(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def tree_lines(modules: list[Module], counts: bool) -> list[str]:
    """The nested top to bottom reading list: a layer folder, its own modules, then its sub layers."""
    lines: list[str] = []

    def walk(prefix: list[str]) -> None:
        depth = len(prefix)
        for m in modules:
            if m.layers == prefix:
                note = ""
                if counts:
                    fns = sum(1 for s in m.symbols if s.kind == "function")
                    note = f": {_count(fns, 'function')}, {_count(len(m.symbols) - fns, 'type')}"
                lines.append(f"{'  ' * depth}- [{m.name}]({m.name}){note}")
        for layer in sorted({m.layers[depth] for m in modules if len(m.layers) > depth and m.layers[:depth] == prefix}):
            lines.append(f"{'  ' * depth}- {layer}")
            walk([*prefix, layer])

    walk([])
    return lines


def home_block(modules: list[Module]) -> str:
    lines = [
        BEGIN,
        "## Modules",
        "",
        "- [Original Bugs](OriginalBugs): every `@bug` tag of the code.",
        "- [Pointer Hazards](PointerHazards): every `@hazard` tag of the code.",
        "",
    ]
    lines += tree_lines(modules, counts=True) or ["No module has a docblock yet."]
    return "\n".join([*lines, END]) + "\n"


def sidebar_block(modules: list[Module]) -> str:
    lines = [
        BEGIN,
        "- [Original Bugs](OriginalBugs)",
        "- [Pointer Hazards](PointerHazards)",
        *tree_lines(modules, False),
    ]
    return "\n".join([*lines, END]) + "\n"


def splice(current: str | None, block: str, title: str) -> str:
    """The page text with the generated block in place: replaced when marked, appended when not, made when absent."""
    if current is None:
        return f"{title}\n\n{block}" if title else block
    start, end = current.find(BEGIN), current.find(END)
    if start >= 0 and end > start:
        return current[:start] + block.rstrip("\n") + current[end + len(END) :]
    return current.rstrip("\n") + "\n\n" + block


def generate(modules: list[Module], out: Path) -> dict[Path, str]:
    """Every file the generator owns, as path and full text. `Home.md` and `_Sidebar.md` keep their own text."""
    files = {out / m.relpath: module_page(m) for m in modules}
    files[out / BUGS_PAGE] = index_page(
        "Original Bugs", "Every `@bug` tag of the code, linked to the module page and the symbol.", modules, "bugs"
    )
    files[out / HAZARDS_PAGE] = index_page(
        "Pointer Hazards",
        "Every `@hazard` tag of the code, linked to the module page and the symbol.",
        modules,
        "hazards",
    )
    for name, block, title in ((HOME, home_block(modules), "# Home"), (SIDEBAR, sidebar_block(modules), "")):
        path = out / name
        current = path.read_text(encoding="utf-8") if path.is_file() else None
        files[path] = splice(current, block, title)
    return files


def _stray(out: Path, files: dict[Path, str]) -> list[Path]:
    """Generated files on disk that the code no longer asks for."""
    if not out.is_dir():
        return []
    stray = []
    for path in sorted(out.rglob("*.md")):
        head = path.read_text(encoding="utf-8", errors="replace").split("\n", 1)[0]
        if head == GENERATED and path not in files:
            stray.append(path)
    return stray


def project_sources(project: Project) -> list[Path]:
    """The units a `cakeunbake.toml` project names, minus its `lib/` code."""
    return [p for p in tracked_sources(project) if not is_library_path(project, p)]


def standalone_sources(root: Path, source: Path | None = None) -> list[Path]:
    """The units of a decomp with no `cakeunbake.toml`: `source`, else `src/` or `Source/` under `root`.

    Any folder named `lib`, `sdk` or `Sdk` is skipped, which also covers `src/sdk/`.
    """
    base = source if source is not None else next((root / d for d in SOURCE_DIRS if (root / d).is_dir()), None)
    if base is None or not base.is_dir():
        return []
    return [
        p
        for p in sorted(base.rglob("*"))
        if p.is_file() and language(p.name) and not SKIPPED_DIRS & set(p.relative_to(base).parts[:-1])
    ]


def write_pages(root: Path, sources: list[Path], out: Path) -> list[str]:
    """Write the handbook into `out` and delete every generated file the code no longer asks for."""
    modules = build_modules(root, sources)
    files = generate(modules, out)
    lines: list[str] = []
    for stray in _stray(out, files):
        stray.unlink()
        lines.append(f"spec: removed {stray.relative_to(out).as_posix()}")
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    for folder in sorted((out / MODULES).rglob("*"), reverse=True) if (out / MODULES).is_dir() else []:
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
    lines += [f"spec: {m.name}: {len(m.symbols)} symbols" for m in modules]
    return [*lines, f"spec: {len(modules)} modules in {out}"]


def _where(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else str(path)


def check_pages(root: Path, sources: list[Path], out: Path) -> list[Finding]:
    """Parity: every generated file is on disk and exact, and none is left over or untracked."""
    try:
        modules = build_modules(root, sources)
    except SpecError as error:
        return [Finding("spec.name", _where(root, out), str(error))]
    files = generate(modules, out)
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
        modules = build_modules(root, sources)
    except SpecError:
        return []
    return [
        Finding("spec.behavior", f"{s.path}:{s.line}", f"public {s.kind} {s.name} has no @behavior docblock")
        for m in modules
        for s in m.symbols
        if s.public and s.kind != "enum" and not any(s.doc.behaviors)
    ]


def check(root: Path, sources: list[Path], out: Path | None = None) -> list[Finding]:
    """The whole repository gate of the handbook: parity first, then the `@behavior` coverage."""
    return check_pages(root, sources, out or root / DOCS) + behavior_findings(root, sources)
