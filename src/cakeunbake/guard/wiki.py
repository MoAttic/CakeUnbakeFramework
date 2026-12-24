"""Wiki guardrails for a decomp, a port or a library repository.

Rules, each with a finding id:

- wiki.pages: the repository tracks at least one Markdown page under `docs/`.
- wiki.folder: `docs/` is the single documentation folder, so no tracked file sits under `wiki/`.
- wiki.filename: every Markdown file in `docs/`, nested folders included, has a strict PascalCase name.
  `_Sidebar.md` is the one exception.
- wiki.unique: no two Markdown files in `docs/` share a basename, so a flat GitHub Wiki link never collides.
- wiki.meta: `docs/Meta.md` is tracked.
- wiki.home: `Home.md` has no Scope, Rules or ROM Map heading. When `map_link` is set it holds the overview SVG as
  an inline link to the map, `[![Overview](overview-<version>.svg)](<map_link>)`, or the same as an `<a><img></a>`.
- wiki.sidebar: `_Sidebar.md` is tracked. `Home.md`, `_Sidebar.md` and `Meta.md` are the three required pages.
- wiki.anatomy: a repository with code under `include` or `src` tracks `docs/Header/Header.md` and
  `docs/Blobs/Blobs.md`. A library has no ROM, so it is not held to these two pages.
- wiki.artifacts: a tracked svg or json file under `docs/` sits in `docs/Artifacts/`, never loose in the docs root.
- wiki.source-mirror: a page under `docs/Source/` sits in a folder that exists under `src` or `include`, 1 to 1.
- Findings: `docs/Findings/` is an optional folder of human authored pages. They take the name, prose, filler and
  no-meta-leak rules but no RFC 2119 keyword rule, so a finding states facts and holds no documentation rule.
- wiki.no-meta-leak: a rule about how documentation is written or kept (pages, names, headings, the wiki, the
  generated handbook) lives in `docs/Meta.md` and nowhere else. A page outside it holds no such rule.
- wiki.sync: the workflow `.github/workflows/wiki-sync.yml` is tracked and names the wiki.
- wiki.keywords: a normative page uses at least one RFC 2119 keyword: MUST, MUST NOT, SHOULD or MAY.
- wiki.imperative: a normative page writes the keywords in capitals, never `shall`, and never hedges
  (`need to`, `might`, `perhaps`, `basically`).
- wiki.sentence: a sentence has at most 25 words, and a paragraph at most 120.
- wiki.rambling: no exclamation mark, question mark, ellipsis or shouted word.
- wiki.filler: no AI filler word and no marketing hype, in a heading or in the text.

A normative page is every page except Home, _Sidebar and _Footer. Code blocks and inline code are not read.
A page that starts with the generated marker of `cakeunbake spec` is held to the name rules only. Its text comes from
the code, and `cakeunbake spec --check` proves it is fresh.
"""

from __future__ import annotations

import re
from pathlib import Path

from cakeunbake.guard.cache import Finding
from cakeunbake.guard.hygiene import tracked_files
from cakeunbake.guard.source import language
from cakeunbake.guard.spec import (
    ARTIFACTS,
    BEGIN,
    BLOBS_PAGE,
    CODE_DOC_ROOTS,
    END,
    FINDINGS,
    GENERATED,
    HEADER_PAGE,
    INCLUDE_DIRS,
    SKIPPED_DIRS,
    SOURCE_DIRS,
)

SENTENCE_WORDS = 25
PARAGRAPH_WORDS = 120
DOCS = "docs"
SIDEBAR = "_Sidebar.md"
META_PAGE = "Meta.md"
PASCAL_CASE = re.compile(r"(?!.*[A-Z]{3})(?=[A-Za-z0-9]*[a-z0-9])[A-Z][A-Za-z0-9]*\.md")
HOME_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(?:Scope|Rules|ROM\s+Map)\s*#*\s*$", re.I)
OVERVIEW_MARKDOWN = re.compile(r"\[!\[[^\]\n]*\]\(([^)\s]+\.svg)\)\]\(([^)\s]+)\)")
OVERVIEW_HTML = re.compile(r"<a\s[^>]*href=\"([^\"]+)\"[^>]*>\s*<img\s[^>]*src=\"([^\"]+\.svg)\"[^>]*>\s*</a>", re.I)
META_SUBJECT = re.compile(
    r"\b(?:pages?|wiki|documentation|docs|handbook|sidebar|markdown|file ?names?|PascalCase|"
    r"Home\.md|_Sidebar\.md|Meta\.md)\b",
    re.I,
)
SYNC_WORKFLOW = ".github/workflows/wiki-sync.yml"
INDEX_PAGES = frozenset({"Home.md", "_Sidebar.md", "_Footer.md"})
KEYWORDS = re.compile(r"\b(?:MUST|SHOULD|MAY)\b")
LOWERCASE_MODAL = re.compile(r"\b(?:must|should|may)\b")
SHALL = re.compile(r"\b(?:shall|SHALL)\b")
HEDGE = re.compile(
    r"\b(?:need to|needs to|has to|have to|ought to|try to|tries to|might|perhaps|maybe|probably|basically|"
    r"essentially|hopefully)\b",
    re.I,
)
SHOUT = re.compile(r"\b[A-Z]{4,}\b")
ALLOWED_CAPS = frozenset(
    {
        "MUST",
        "SHOULD",
        "SHALL",
        "NOT",
        "JSON",
        "TOML",
        "YARA",
        "ISO",
        "SHA",
        "MIPS",
        "ASCII",
        "HTTP",
        "HTTPS",
        "HUD",
        "ROM",
    }
)
FILLER_WORDS = (
    "delve", "delves", "delving", "leverage", "leverages", "leveraging", "seamless", "seamlessly", "robust",
    "comprehensive", "cutting-edge", "game-changing", "game-changer", "revolutionary", "powerful", "blazing",
    "blazingly", "effortless", "effortlessly", "elevate", "elevates", "streamline", "streamlines", "holistic",
    "synergy", "paradigm", "ecosystem", "journey", "tapestry", "testament", "landscape", "furthermore", "moreover",
    "utilize", "utilizes", "utilizing", "world-class", "best-in-class", "next-generation", "state-of-the-art",
    "amazing", "awesome", "incredible", "stunning", "beautifully", "crucial", "pivotal", "vibrant", "unparalleled",
    "groundbreaking", "transformative", "supercharge", "empower", "empowers", "unleash", "cutting edge",
)  # fmt: skip
FILLER_PHRASES = ("it's worth noting", "it is worth noting", "in today's", "dive into", "deep dive", "unlock the power")
BANNED_STEM = "".join(("exca", "vat"))
"""No page and no file holds a word that starts with this stem."""
FILLER = re.compile(
    r"\b(?:" + "|".join(re.escape(w) for w in (*FILLER_WORDS, *FILLER_PHRASES)) + rf"|{BANNED_STEM}\w*)\b", re.I
)
FENCE = re.compile(r"^\s*(?:```|~~~)")
ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
HEADING = re.compile(r"^\s{0,3}#{1,6}\s")
INLINE_CODE = re.compile(r"`[^`\n]*`")
IMAGE_BANG = re.compile(r"!(?=\[)")
LINK_TARGET = re.compile(r"\]\([^)\n]*\)")
COMMENT = re.compile(r"<!--.*?-->", re.S)
GENERATED_BLOCK = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END), re.S)


def _strip_generated_blocks(text: str) -> str:
    """Replace generated module index blocks with blank lines while preserving line numbers."""
    return GENERATED_BLOCK.sub(lambda m: "\n" * m.group(0).count("\n"), text)


def pages(root: Path, files: list[Path]) -> list[Path]:
    """The tracked Markdown pages under `docs/`."""
    return [p for p in files if p.suffix == ".md" and p.relative_to(root).parts[0] == DOCS]


def blocks(text: str, keep_code: bool = False) -> list[tuple[int, str]]:
    """The prose blocks of a page as (first line, text): one per paragraph or list item.

    Fenced code, headings, comments and link targets are dropped, and so is inline code unless `keep_code` is set,
    which keeps its text without the backticks. Line numbers stay true.
    """
    text = COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), _strip_generated_blocks(text))
    out: list[tuple[int, str]] = []
    current: list[str] = []
    start = 0
    fenced = False

    def flush() -> None:
        nonlocal current
        if current:
            out.append((start, " ".join(current)))
        current = []

    for number, raw in enumerate(text.splitlines(), 1):
        if FENCE.match(raw):
            flush()
            fenced = not fenced
            continue
        if fenced or not raw.strip() or HEADING.match(raw):
            flush()
            continue
        if ITEM.match(raw):
            flush()
        if not current:
            start = number
        plain = IMAGE_BANG.sub("", ITEM.sub("", raw))
        plain = plain.replace("`", "") if keep_code else INLINE_CODE.sub("", plain)
        current.append(LINK_TARGET.sub("]", plain).strip())
    flush()
    return out


def prose_lines(text: str) -> list[str]:
    """Every line of a page with fenced code, comments, inline code and link targets blanked. Line numbers stay true."""
    text = COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), _strip_generated_blocks(text))
    out: list[str] = []
    fenced = False
    for raw in text.splitlines():
        if FENCE.match(raw):
            fenced = not fenced
            out.append("")
        else:
            out.append("" if fenced else LINK_TARGET.sub("]", INLINE_CODE.sub("", IMAGE_BANG.sub("", raw))))
    return out


def sentences(block: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", block.strip()) if s.strip()]


def words(text: str) -> int:
    return len(re.findall(r"[\w'’-]+", text))  # noqa: RUF001


def page_findings(root: Path, path: Path) -> list[Finding]:
    """Every wiki rule over one page."""
    rel = path.relative_to(root).as_posix()
    text = path.read_text(encoding="utf-8", errors="replace")
    out: list[Finding] = []
    if text.split("\n", 1)[0] == GENERATED:
        return out
    in_findings = path.relative_to(root).parts[:2] == (DOCS, FINDINGS)
    normative = path.name not in INDEX_PAGES and not in_findings
    if rel != f"{DOCS}/{META_PAGE}":
        for line, block in blocks(text, keep_code=True):
            for sentence in sentences(block):
                if KEYWORDS.search(sentence) and META_SUBJECT.search(sentence):
                    message = "a documentation rule belongs in docs/Meta.md only"
                    out.append(Finding("wiki.no-meta-leak", f"{rel}:{line}", message))
    for number, plain in enumerate(prose_lines(text), 1):
        hit = FILLER.search(plain)
        if hit:
            out.append(Finding("wiki.filler", f"{rel}:{number}", f"{hit.group(0)!r} is filler or hype, state the fact"))
    prose = blocks(text)
    if normative and not KEYWORDS.search(" ".join(b for _, b in prose)):
        out.append(Finding("wiki.keywords", rel, "no RFC 2119 keyword, write MUST, MUST NOT, SHOULD or MAY"))
    for line, block in prose:
        where = f"{rel}:{line}"
        if words(block) > PARAGRAPH_WORDS:
            out.append(
                Finding("wiki.sentence", where, f"a paragraph of {words(block)} words, the limit is {PARAGRAPH_WORDS}")
            )
        for sentence in sentences(block):
            if words(sentence) > SENTENCE_WORDS:
                out.append(
                    Finding(
                        "wiki.sentence", where, f"a sentence of {words(sentence)} words, the limit is {SENTENCE_WORDS}"
                    )
                )
        for pattern, message in ((r"[!?]", "no exclamation or question mark"), (r"\.{3}|…", "no ellipsis")):
            if re.search(pattern, block):
                out.append(Finding("wiki.rambling", where, message))
        for shout in SHOUT.findall(block):
            if shout not in ALLOWED_CAPS:
                out.append(Finding("wiki.rambling", where, f"{shout} is shouted, write it in lower case"))
        if not normative:
            continue
        for modal in LOWERCASE_MODAL.findall(block):
            out.append(Finding("wiki.imperative", where, f"write {modal.upper()} in capitals, or rephrase"))
        for shall in SHALL.findall(block):
            out.append(Finding("wiki.imperative", where, f"{shall} is not an RFC 2119 keyword here, write MUST"))
        for hedge in HEDGE.findall(block):
            out.append(Finding("wiki.imperative", where, f"{hedge!r} is a hedge, write an imperative"))
    return out


def overview_links(text: str, map_link: str) -> list[str]:
    """The overview SVG sources that a page shows as an inline link to `map_link`, or to an anchor inside it."""
    pairs = [(m.group(2), m.group(1)) for m in OVERVIEW_MARKDOWN.finditer(text)]
    pairs += [(m.group(1), m.group(2)) for m in OVERVIEW_HTML.finditer(text)]
    return [src for href, src in pairs if href.startswith(map_link) and "overview" in src.rsplit("/", 1)[-1].lower()]


def _overview_message(map_link: str) -> str:
    return f"Home.md MUST show the overview SVG as an inline link: [![Overview](overview-<version>.svg)]({map_link})"


def _is_mirrored_code_doc(root: Path, path: Path) -> bool:
    """True when `path` is a mirrored code doc under `docs/<src|Source|include|Include>/...`."""
    parts = path.relative_to(root).parts
    return len(parts) >= 3 and parts[0] == DOCS and parts[1] in CODE_DOC_ROOTS


def layout_findings(root: Path, files: list[Path], found: list[Path], map_link: str, anatomy: bool) -> list[Finding]:
    """The folder, file name, meta page and Home page rules."""
    out: list[Finding] = []
    if any(p.relative_to(root).parts[0] == "wiki" for p in files):
        out.append(Finding("wiki.folder", "wiki", "docs/ is the single documentation folder, no wiki/ folder"))
    for path in sorted(found):
        if _is_mirrored_code_doc(root, path):
            continue
        if path.name != SIDEBAR and not PASCAL_CASE.fullmatch(path.name):
            rel = path.relative_to(root).as_posix()
            out.append(Finding("wiki.filename", rel, "a page name is strict PascalCase with no hyphen or underscore"))
    first: dict[str, str] = {}
    for path in sorted(found):
        if _is_mirrored_code_doc(root, path):
            continue
        rel = path.relative_to(root).as_posix()
        if path.name in first:
            out.append(Finding("wiki.unique", rel, f"the basename {path.name} is also used by {first[path.name]}"))
        else:
            first[path.name] = rel
    if root / DOCS / META_PAGE not in files:
        out.append(Finding("wiki.meta", f"{DOCS}/{META_PAGE}", "the documentation meta page is missing"))
    home = root / DOCS / "Home.md"
    if root / DOCS / SIDEBAR not in files:
        out.append(Finding("wiki.sidebar", f"{DOCS}/{SIDEBAR}", "the sidebar page is missing"))
    if home in files:
        text = home.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            if HOME_HEADING.match(line):
                message = "Home.md has no Scope, Rules or ROM Map heading"
                out.append(Finding("wiki.home", f"{DOCS}/Home.md:{number}", message))
        if map_link and not overview_links(text, map_link):
            out.append(Finding("wiki.home", f"{DOCS}/Home.md", _overview_message(map_link)))
    else:
        suffix = f" {_overview_message(map_link)}" if map_link else ""
        out.append(Finding("wiki.home", f"{DOCS}/Home.md", f"Home.md is missing.{suffix}"))
    return out + anatomy_findings(root, files, anatomy)


def anatomy_findings(root: Path, files: list[Path], anatomy: bool) -> list[Finding]:
    """The folder rules of the binary anatomy: Header, Blobs, Artifacts and the mirrored Source folder.

    The Header and Blobs pages describe a ROM, so they are asked for only when `anatomy` is true.
    """
    out: list[Finding] = []
    docs = root / DOCS
    code = [
        p
        for p in files
        if p.relative_to(root).parts[0] in (*SOURCE_DIRS, *INCLUDE_DIRS)
        and language(p.name)
        and not SKIPPED_DIRS & set(p.relative_to(root).parts[:-1])
    ]
    if code and anatomy:
        for rel in (HEADER_PAGE, BLOBS_PAGE):
            if docs / rel not in files:
                out.append(Finding("wiki.anatomy", f"{DOCS}/{rel}", "the folder is missing, run cakeunbake spec"))
    for path in sorted(files):
        loose = path.suffix.lower() in (".svg", ".json") and path.is_relative_to(docs)
        if loose and path.relative_to(docs).parts[0] != ARTIFACTS:
            rel = path.relative_to(root).as_posix()
            out.append(Finding("wiki.artifacts", rel, f"an svg or json file lives in {DOCS}/{ARTIFACTS}/ only"))
    code_stems = {(p.relative_to(root).parent.as_posix(), p.stem) for p in code}
    code_dirs = {p.relative_to(root).parent.as_posix() for p in code}
    for path in sorted(files):
        if path.suffix == ".md" and _is_mirrored_code_doc(root, path):
            rel_in_docs = path.relative_to(docs)
            folder = rel_in_docs.parent.as_posix()
            if folder not in code_dirs or (folder, path.stem) not in code_stems:
                rel = path.relative_to(root).as_posix()
                out.append(
                    Finding(
                        "wiki.source-mirror",
                        rel,
                        "no matching code file of this exact folder and casing, mirror 1 to 1",
                    )
                )
    return out


def check(root: Path, map_link: str = "", anatomy: bool = True) -> list[Finding]:
    """Check the wiki of a decomp, a port or a library repository.

    @param root the repository folder
    @param map_link the ROM map URL of the project, or an empty string when none is configured
    @param anatomy false for a library, which has no ROM and so no Header and Blobs pages
    @return one finding per broken rule, empty when every rule holds
    """
    files = tracked_files(root)
    found = pages(root, files)
    findings: list[Finding] = []
    if not found:
        findings.append(Finding("wiki.pages", DOCS, "no tracked Markdown page under docs/"))
    findings += layout_findings(root, files, found, map_link, anatomy)
    sync = root / SYNC_WORKFLOW
    if sync not in files:
        findings.append(Finding("wiki.sync", SYNC_WORKFLOW, "the wiki sync workflow is not tracked"))
    elif "wiki" not in sync.read_text(errors="replace").lower():
        findings.append(Finding("wiki.sync", SYNC_WORKFLOW, "the workflow does not name the wiki"))
    for path in sorted(found):
        findings += page_findings(root, path)
    return findings
