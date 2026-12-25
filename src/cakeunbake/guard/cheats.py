"""The cheat and fuzzy match detectors.

A matching build proves the bytes. These prove the source that made them is real C: no inline assembly, no
assembler macros, no FAKEMATCH or NON_MATCHING side, no raw words in tracked assembly and no raw pointer offset
casts that stand in for a struct. No pad stands in for a layout either, whatever name it takes (`guard/fields.py`
reads the names). The same detection taints a function in the build, so a function that builds exact only through
a cheat counts fuzzy.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from cakeunbake.guard.fields import DIRECTIVE, STRUCT_OPEN, Readers, blank, hides_pad, members, struct_defs
from cakeunbake.guard.source import closing_brace, definitions, in_library, line_of, strip

INLINE_ASM = re.compile(r"\b(?:__asm__|__asm|asm)\b\s*(?:volatile\b|__volatile__\b)?\s*(?:goto\s*)?\(")
FAKEMATCH = re.compile(r"\bFAKEMATCH\b")
NON_MATCHING = re.compile(r"\bNON_MATCHING\b|\bNONMATCHING\b")
MACRO = re.compile(r"^\s*\.macro\b", re.M)
RAW_WORD = re.compile(
    r"^\s*(?:[A-Za-z_.$][\w.$]*:\s*)?\.(?:word|4byte|long|half|2byte|short|byte|quad)\s+(?:0x|-?\d)", re.M
)
INCBIN = re.compile(r"^\s*\.incbin\b", re.M)
INCLUDE_ASM = re.compile(r"\bINCLUDE_(?:ASM|RODATA|DATA)\s*\(")
_BYTE_TYPES = r"(?:u8|s8|char|unsigned\s+char|signed\s+char|uint8_t|int8_t|uintptr_t|intptr_t)"
POINTER_OFFSET = re.compile(
    r"\(\s*(?:const\s+|volatile\s+)*[A-Za-z_]\w*(?:\s+[A-Za-z_]\w*)*\s*\*+\s*\)\s*\(\s*\(\s*(?:const\s+)?"
    + _BYTE_TYPES
    + r"\s*\*\s*\)\s*[\w.\->\[\]]+\s*[+-]\s*(?:0x[0-9a-fA-F]+|\d+)\s*\)"
)
INT_POINTER = re.compile(r"\(\s*(?:u32|s32|uintptr_t|int|unsigned\s+int|long)\s*\)\s*[\w.\->]+\s*\+\s*0x[0-9a-fA-F]+")
BYTE_INDEX = re.compile(
    r"\(\s*\(\s*(?:const\s+|volatile\s+)*"
    + _BYTE_TYPES
    + r"\s*\*+\s*\)\s*[\w.\->]+\s*\)\s*\[\s*(?:0x[0-9a-fA-F]+|\d+)\s*\]"
)
HEX_ADDRESS = re.compile(
    r"\(\s*(?:const\s+|volatile\s+)*[A-Za-z_]\w*(?:\s+[A-Za-z_]\w*)*\s*\*+\s*\)\s*0[xX][0-9a-fA-F]{4,}\b"
)
VOID_ARITHMETIC = re.compile(
    r"\(\s*(?:const\s+|volatile\s+)*(?:void|"
    + _BYTE_TYPES
    + r")\s*\*+\s*\)\s*[\w.\->\[\]]+\s*[+-]\s*(?:0[xX][0-9a-fA-F]+|\d+)"
)
CHEAT_PATTERNS = (
    ("cheat.pointer-offset", POINTER_OFFSET),
    ("cheat.int-pointer", INT_POINTER),
    ("cheat.byte-index", BYTE_INDEX),
    ("cheat.hex-address", HEX_ADDRESS),
    ("cheat.void-arithmetic", VOID_ARITHMETIC),
)

_REGISTERS = r"(?:v[01]|a[0-3]|t[0-9]|s[0-8]|k[01]|gp|sp|ra|f(?:[12]?\d|3[01]))"
MACHINE_NAME = re.compile(
    r"\b(?:"
    r"(?:p{0,2}(?:u|i|f|d|b|c|s|l|ul|uc|us|ll|ull)?)Var\d+"
    r"|local_(?=[0-9a-fA-F]*\d)[0-9a-fA-F]+"
    r"|param_\d+"
    r"|unaff_\w+"
    r"|extraout_\w+"
    r"|in_(?:" + _REGISTERS + r"|stack_[0-9A-Fa-f]+)"
    r"|field_0x[0-9A-Fa-f]+"
    r"|off_[0-9A-Fa-f]{2,}"
    r"|(?:FUN|DAT|PTR)_[0-9A-Fa-f]{4,}"
    r")\b"
)
REGISTER_LOCAL = re.compile(
    r"(?<![\w.>])(?P<type>[A-Za-z_]\w*)(?P<stars>[ \t]*\*+[ \t]*|[ \t]+)(?P<name>"
    + _REGISTERS
    + r")\b[ \t]*(?=[=;,\[)])"
)
_NOT_A_TYPE = frozenset(
    {"return", "else", "goto", "case", "sizeof", "do", "break", "continue", "default", "if", "while"}
)
# The start of a statement that declares a type name, as `typedef signed char s8;` does.
_TYPEDEF_HEAD = re.compile(r"\s*(?:__extension__\s+)?typedef\b[^()]*")


@dataclass(frozen=True)
class Hit:
    rule: str
    line: int
    text: str


_DEFINE = re.compile(r"[ \t]*#[ \t]*define[ \t]+(?P<name>\w+)(?P<args>\([^)]*\))?(?P<body>.*)", re.S)
_ASM_WORD = re.compile(r"\b(?:__asm__|__asm|asm)\b")


@dataclass(frozen=True)
class Macro:
    """One `#define`: its name, whether it takes arguments, and the words of its body."""

    name: str
    call: bool
    words: frozenset[str]
    asm: bool


def macros(text: str) -> list[Macro]:
    """Every macro a file defines, in any branch of its conditionals."""
    out = []
    for directive in DIRECTIVE.finditer(strip(text)):
        found = _DEFINE.fullmatch(directive.group(0))
        if found:
            body = found.group("body")
            out.append(
                Macro(
                    found.group("name"),
                    found.group("args") is not None,
                    frozenset(re.findall(r"\w+", body)),
                    _ASM_WORD.search(body) is not None,
                )
            )
    return out


def macro_asm_hits(text: str, included: Sequence[Macro] = ()) -> list[Hit]:
    """`cheat.inline-asm`: each use of a macro that expands to assembly, by itself or through another macro.

    `included` is the macros of the headers the file includes. An INCLUDE_ASM stand in is counted by its own rule."""
    known = [m for m in (*included, *macros(text)) if not INCLUDE_ASM.fullmatch(f"{m.name}(")]
    wrapped = {m.name for m in known if m.asm}
    while more := {m.name for m in known if m.name not in wrapped and not wrapped.isdisjoint(m.words)}:
        wrapped |= more
    if not wrapped:
        return []
    bare = {m.name for m in known if m.name in wrapped and not m.call}
    code = DIRECTIVE.sub(blank, strip(text))
    return [
        Hit("cheat.inline-asm", line_of(code, m.start()), _line(text, m.start()))
        for m in re.finditer(r"\b[A-Za-z_]\w*\b(?P<call>\s*\()?", code)
        if (name := m.group(0).rstrip("( \t\n")) in wrapped and (m.group("call") or name in bare)
    ]


def c_hits(text: str, included: Sequence[Macro] = ()) -> list[Hit]:
    """Every cheat in a C or C++ file. FAKEMATCH and NON_MATCHING are read in comments too, and assembly is read
    through the macros of the file and of the headers it includes."""
    code = strip(text)
    hits = macro_asm_hits(text, included)
    spans: list[tuple[int, int]] = []
    for rule, pattern in CHEAT_PATTERNS:
        for match in pattern.finditer(code):
            # A cast already read by an earlier rule is one hit, not two.
            if any(a <= match.start() < b or match.start() <= a < match.end() for a, b in spans):
                continue
            spans.append((match.start(), match.end()))
            hits.append(Hit(rule, line_of(code, match.start()), _line(text, match.start())))
    for rule, pattern, source in (
        ("cheat.inline-asm", INLINE_ASM, code),
        ("cheat.fakematch", FAKEMATCH, text),
        ("cheat.non-matching", NON_MATCHING, text),
    ):
        for match in pattern.finditer(source):
            hits.append(Hit(rule, line_of(source, match.start()), _line(text, match.start())))
    return sorted(hits, key=lambda h: (h.line, h.rule))


_SHELL_LINE = re.compile(r'^(?:#.*|[{}]\s*;?|extern\s*"\s*"\s*\{?)$')


def stub_reason(text: str) -> str:
    """Why a C, C++ or header file is a stub, or an empty string when it holds real code.

    Comments, strings, preprocessor lines and lone braces are not code. A file with fewer than two lines of code
    is a one line stub or a shell of includes and guards.
    """
    lines = [line.strip() for line in strip(text).splitlines() if line.strip()]
    code = [line for line in lines if not _SHELL_LINE.match(line)]
    if len(code) >= 2:
        return ""
    if not code:
        return "no code, only comments, includes, guards and braces"
    return "one line of code, a file holds more than a stub"


def machine_hits(text: str) -> list[Hit]:
    """Every Ghidra or m2c machine name: `uVar1`, `local_20`, `param_1`, `FUN_80001234`, `in_a0` and a bare MIPS
    register used as a local variable name. A typedef of a type such as `s8` declares no local."""
    code = strip(text)
    hits = [Hit("style.machine-name", line_of(code, m.start()), m.group(0)) for m in MACHINE_NAME.finditer(code)]
    statements = DIRECTIVE.sub(blank, code)
    for m in REGISTER_LOCAL.finditer(code):
        if m.group("type") not in _NOT_A_TYPE and not _declares_type(statements, m.start("name")):
            hits.append(Hit("style.machine-name", line_of(code, m.start("name")), m.group("name")))
    return sorted(hits, key=lambda h: (h.line, h.text))


def _declares_type(statements: str, name: int) -> bool:
    """Whether the name at this offset is the one a typedef declares. A member or a parameter inside one is not."""
    start = max(statements.rfind(mark, 0, name) for mark in ";{}") + 1
    return _TYPEDEF_HEAD.fullmatch(statements, start, name) is not None


def asm_hits(text: str) -> list[Hit]:
    hits = [Hit("cheat.macro", line_of(text, m.start()), _line(text, m.start())) for m in MACRO.finditer(text)]
    hits += [Hit("cheat.raw-word", line_of(text, m.start()), _line(text, m.start())) for m in RAW_WORD.finditer(text)]
    hits += [Hit("cheat.incbin", line_of(text, m.start()), _line(text, m.start())) for m in INCBIN.finditer(text)]
    return sorted(hits, key=lambda h: (h.line, h.rule))


def _line(text: str, offset: int) -> str:
    start = text.rfind("\n", 0, offset) + 1
    end = text.find("\n", offset)
    return text[start : end if end >= 0 else len(text)].strip()


def taints(text: str) -> dict[str, list[str]]:
    """The functions of a C file that a cheat touches, with the rules that touch each one."""
    return _assign(text, c_hits(text))


def _assign(text: str, hits: list[Hit]) -> dict[str, list[str]]:
    """Each function of a C file that one of the hits lands in, with the rules of those hits.

    A hit inside a function body taints that function. A hit in the lines just above a definition (comments and
    blank lines only between) taints that definition too.
    """
    if not hits:
        return {}
    code = strip(text)
    lines = text.splitlines()
    out: dict[str, list[str]] = {}
    for definition in definitions(code):
        if not definition.body:
            continue
        first = line_of(code, definition.start)
        last = line_of(code, definition.end)
        above = first - 1
        while above >= 1 and (not lines[above - 1].strip() or lines[above - 1].strip().startswith(("/*", "*", "//"))):
            above -= 1
        for hit in hits:
            if above < hit.line <= last:
                out.setdefault(definition.name, [])
                if hit.rule not in out[definition.name]:
                    out[definition.name].append(hit.rule)
    return out


RAW_FILE = re.compile(r"^(?:code_800|data_800|sub_)", re.I)
DECOMPILER_TEMP = re.compile(r"\b(?:sp(?=[0-9A-F]*\d)[0-9A-F]{2,3}|temp_\w+|var_\w+|arg\d+|phi_\w+)\b")
_PAD_MEMBER = re.compile(r"\b(?:pad|gap|unk|reserved)\w*\s*\[", re.I)


def raw_file_name(name: str) -> bool:
    """A file named for an address or a decompiler label (`code_800...`, `data_800...`, `sub_...`)."""
    return bool(RAW_FILE.match(name))


def temp_hits(text: str) -> list[Hit]:
    """Every decompiler temporary: `spXX`, `temp_*`, `var_*`, `argN` and `phi_*`."""
    code = strip(text)
    return [Hit("style.decompiler-temp", line_of(code, m.start()), m.group(0)) for m in DECOMPILER_TEMP.finditer(code)]


def pad_struct_hits(text: str) -> list[Hit]:
    """Every inline struct or union that stands in for a layout with a `pad`, `gap`, `unk` or `reserved` array."""
    code = strip(text)
    hits: list[Hit] = []
    for match in STRUCT_OPEN.finditer(code):
        open_at = match.end() - 1
        member = _PAD_MEMBER.search(code, open_at, closing_brace(code, open_at))
        if member:
            hits.append(Hit("style.local-pad-struct", line_of(code, match.start()), _line(code, member.start())))
    return hits


PAD_ACCESS = re.compile(r"(?:\.|->)\s*((?:pad|gap)(?:_\w+|\d\w*)?)\b")


def pad_access_hits(text: str) -> list[Hit]:
    """Every read, write or address of a `.pad`, `->pad`, `.gap` or `->gap` field, with or without a suffix.

    No source names a pad field, so a header may split a pad into real fields without breaking a caller.
    """
    code = strip(text)
    return [Hit("style.pad-access", line_of(code, m.start()), m.group(1)) for m in PAD_ACCESS.finditer(code)]


_TAG_BODY = re.compile(r"\b(?:struct|union|enum)\s+(\w+)\s*\{")
_TYPEDEF_NAME = re.compile(r"^[ \t]*typedef\b[^;{}()]*?\b(\w+)\s*;", re.M)
_TYPEDEF_FNPTR = re.compile(r"\btypedef\b[^;{}]*?\(\s*\*\s*(\w+)\s*\)")
_TYPEDEF_BODY = re.compile(r"\}\s*(\w+)\s*;")


def type_names(text: str) -> list[tuple[str, int]]:
    """Each struct, union, enum and typedef name a file defines, once per name, with its line.

    A forward declaration (`struct Foo;`) defines nothing and is not read.
    """
    code = strip(text)
    seen: dict[str, int] = {}
    for pattern in (_TAG_BODY, _TYPEDEF_NAME, _TYPEDEF_FNPTR):
        for m in pattern.finditer(code):
            seen.setdefault(m.group(1), line_of(code, m.start(1)))
    for m in re.finditer(r"\btypedef\s+(?:struct|union|enum)\b[^;{}]*\{", code):
        tail = _TYPEDEF_BODY.match(code, closing_brace(code, m.end() - 1))
        if tail:
            seen.setdefault(tail.group(1), line_of(code, tail.start(1)))
    return sorted(seen.items(), key=lambda kv: kv[1])


_PAD_ARRAY = re.compile(r"\b(?:pad|gap|unk|padding|reserved)\w*\s*\[", re.I)
_SIZEOF_PAD = re.compile(r"\[[^\]\n]*(?:-\s*sizeof\b|\bsizeof\s*\([^)\n]*\)\s*[-+])[^\]\n]*\]")


def pad_array_hits(text: str) -> list[Hit]:
    """The arrays of a struct whose name starts as a pad, and the ones with a `sizeof` arithmetic size."""
    code = strip(text)
    seen: dict[int, Hit] = {}
    for d in struct_defs(code):
        for pattern in (_PAD_ARRAY, _SIZEOF_PAD):
            for m in pattern.finditer(code, d.start, d.end):
                seen.setdefault(m.start(), _header_pad(code, m.start()))
    return [seen[k] for k in sorted(seen)]


def _header_pad(code: str, at: int) -> Hit:
    return Hit("structure.header-pad-struct", line_of(code, at), _line(code, at))


def header_pad_hits(text: str) -> list[Hit]:
    """`structure.header-pad-struct`: a field of a struct or union that stands in for bytes not understood yet.

    That is a `pad`, `gap`, `unk` or `reserved` array, a `sizeof` arithmetic array size, and any array or scalar whose
    name admits it holds nothing known: `unused`, `m_Unread`, `unknown_04`, `dummy2` or `alignmentPad`. A header
    struct names the fields it holds, so a gap is a field not found yet."""
    code = strip(text)
    arrays = pad_array_hits(text)
    known = Counter(h.line for h in arrays)
    hidden = [_header_pad(code, m.at) for m in members(code) if hides_pad(m)]
    # An array that both read is one hit: a line keeps the larger of the two counts.
    extra: list[Hit] = []
    for hit in hidden:
        if known[hit.line]:
            known[hit.line] -= 1
        else:
            extra.append(hit)
    return sorted([*arrays, *extra], key=lambda h: h.line)


def unread_field_hits(text: str, readers: Readers) -> list[Hit]:
    """`structure.header-pad-struct`: a byte array of a header struct that no code of the tree reads.

    The original reads it no more than the tree does, so its name is a guess and it may be a pad. Its own comment
    lists the functions that do touch those bytes, such as a whole struct copy: `@readers Player_Save, Player_Load`.
    A field that `header_pad_hits` already reports is not reported twice."""
    code = strip(text)
    known = {h.line for h in header_pad_hits(text)}
    hits = [Hit("structure.header-pad-struct", line_of(code, m.at), m.name) for m in readers.unread(text)]
    return [h for h in hits if h.line not in known]


_VIEW_NAME = re.compile(r"\w*View")
_VIEW_WRAP = re.compile(
    r"\b(?:u8|s8|char|void|uint8_t|int8_t|uintptr_t|intptr_t|unsigned\s+char)\s*\*"
    r"|\b\w*(?:offset|base|bytes|raw)\w*\b",
    re.I,
)
VIEW_REF = re.compile(r"\b[A-Z]\w*View\b(?!\s*\()")


def view_struct_hits(text: str, header: bool) -> list[Hit]:
    """`structure.view-struct`: in a header, a struct or typedef named `...View` that wraps offsets. In a C file,
    every reference to a View type. A name followed by `(` is a function and is not read. A view stands in for the
    real struct, which belongs in the header."""
    code = strip(text)
    if header:
        return [
            Hit("structure.view-struct", line_of(code, d.start), _line(code, d.start))
            for d in struct_defs(code)
            if any(_VIEW_NAME.fullmatch(n) for n in d.names) and _VIEW_WRAP.search(code, d.start, d.end)
        ]
    return [Hit("structure.view-struct", line_of(code, m.start()), m.group(0)) for m in VIEW_REF.finditer(code)]


PLACEHOLDER_FIELD = re.compile(
    r"\b(?:value|field|unk|member|reserved)_?(?:0x[0-9A-Fa-f]+|[0-9A-Fa-f]*\d[0-9A-Fa-f]*)\b"
)
_SCALAR = r"(?:u8|s8|u16|s16|u32|s32|u64|s64|f32|f64|float|double|int|short|long|char|unsigned(?:\s+\w+)?|u?int\d+_t)"
MEMCPY_PUN = re.compile(r"\b__builtin_memcpy\s*\([^;]*?\bsizeof\s*\(\s*(?:const\s+)?" + _SCALAR + r"\s*\)")


def placeholder_field_hits(text: str) -> list[Hit]:
    """`naming.placeholder-field`: a generic numbered field (`value0`, `field_0x10`, `unk4`, `reserved0`,
    `reserved_0x10`, `reserved0c`) and a raw scalar `__builtin_memcpy` type pun."""
    code = strip(text)
    hits = [
        Hit("naming.placeholder-field", line_of(code, m.start()), m.group(0)) for m in PLACEHOLDER_FIELD.finditer(code)
    ]
    hits += [
        Hit("naming.placeholder-field", line_of(code, m.start()), "__builtin_memcpy") for m in MEMCPY_PUN.finditer(code)
    ]
    return sorted(hits, key=lambda h: (h.line, h.text))


_INCLUDE = re.compile(r'^[ \t]*#[ \t]*include[ \t]*"([^"\n]+)"', re.M)


def _tainted_structs(text: str, library: bool, readers: Readers | None) -> dict[str, list[str]]:
    """The struct and typedef names of a header with the rules of the hits inside each struct.

    A library header keeps the field names its SDK gave it, so only its pad arrays are read. Without `readers` the
    header is judged by itself, and no field is called unread."""
    code = strip(text)
    pads = pad_array_hits(text) if library else header_pad_hits(text)
    if readers is not None and not library:
        pads += unread_field_hits(text, readers)
    hits = [*pads, *view_struct_hits(text, True), *placeholder_field_hits(text), *machine_hits(text)]
    out: dict[str, list[str]] = {}
    for d in struct_defs(code):
        first, last = line_of(code, d.start), line_of(code, d.end)
        rules = sorted({h.rule for h in hits if first <= h.line <= last})
        if rules:
            for name in d.names:
                out[name] = sorted({*out.get(name, []), *rules})
    return out


_IDENT = re.compile(r"\w+")


@dataclass(frozen=True)
class HeaderFacts:
    """What a source takes from a header: its tainted structs and its macros."""

    structs: dict[str, list[str]]
    macros: tuple[Macro, ...]


@dataclass
class TaintCache:
    """What `clean_taints` reads once and reuses: the direct includes of each file, the tainted structs and
    macros of each header and the finished result of each source. A cache is valid while the files on disk do not
    change. `readers` is what the whole tree reads: without it no field is called unread."""

    readers: Readers | None = None

    includes: dict[tuple[Path, Path, tuple[Path, ...]], tuple[Path, ...]] = field(default_factory=dict)
    headers: dict[tuple[Path, tuple[Path, ...]], HeaderFacts] = field(default_factory=dict)
    sources: dict[tuple[Path, str, tuple[Path, ...]], dict[str, list[str]]] = field(default_factory=dict)


def _direct_includes(
    root: Path, current: Path, include_dirs: Sequence[Path], cache: TaintCache | None
) -> tuple[Path, ...]:
    """The files a file includes by quoted path, in the order written, each resolved to the first base that holds it."""
    key = (root, current, tuple(include_dirs))
    if cache is not None and key in cache.includes:
        return cache.includes[key]
    text = current.read_text(encoding="utf-8", errors="replace")
    resolved: list[Path] = []
    for m in _INCLUDE.finditer(text):
        for base in (current.parent, *include_dirs, root):
            candidate = base / m.group(1)
            if candidate.is_file():
                resolved.append(candidate)
                break
    out = tuple(resolved)
    if cache is not None:
        cache.includes[key] = out
    return out


def _referenced_headers(
    root: Path, source: Path, include_dirs: Sequence[Path], cache: TaintCache | None = None
) -> list[Path]:
    """The headers a C file includes by quoted path, followed through their own includes."""
    found: list[Path] = []
    seen: set[Path] = set()
    pending = [source]
    while pending:
        current = pending.pop()
        for candidate in _direct_includes(root, current, include_dirs, cache):
            if candidate not in seen:
                seen.add(candidate)
                found.append(candidate)
                pending.append(candidate)
    return found


def _header_facts(header: Path, roots: Sequence[Path], cache: TaintCache | None) -> HeaderFacts:
    key = (header, tuple(roots))
    if cache is not None and key in cache.headers:
        return cache.headers[key]
    library = any(in_library(header.relative_to(r).as_posix()) for r in roots if header.is_relative_to(r))
    readers = cache.readers if cache is not None else None
    text = header.read_text(encoding="utf-8", errors="replace")
    out = HeaderFacts(_tainted_structs(text, library, readers), tuple(macros(text)))
    if cache is not None:
        cache.headers[key] = out
    return out


def included_macros(root: Path, source: Path, include_dirs: Sequence[Path], cache: TaintCache) -> list[Macro]:
    """The macros of every header a file includes by quoted path, through their own includes too."""
    headers = _referenced_headers(root, source, include_dirs, cache)
    return [m for h in headers for m in _header_facts(h, include_dirs, cache).macros]


def _follow_inlined(code: str, out: dict[str, list[str]]) -> None:
    """Give each function the cheats of the `inline` helpers of its file that it names, through other helpers too.

    The compiler puts such a body inside its caller, so the caller's bytes are only as real as the helper's."""
    bodies = [(d, set(_IDENT.findall(code[d.start : d.end])) - {d.name}) for d in definitions(code) if d.body]
    inlined = {d.name for d, _ in bodies if re.search(r"\b(?:__)?inline(?:__)?\b", d.header_text)}
    grew = bool(inlined)
    while grew:
        grew = False
        for d, words in bodies:
            for helper in sorted(words & inlined):
                gained = [r for r in out.get(helper, []) if r.startswith("cheat.") and r not in out.get(d.name, [])]
                if gained:
                    out.setdefault(d.name, []).extend(gained)
                    grew = True


def clean_taints(
    project_root: Path, source_path: str, include_dirs: Sequence[Path] | None = None, cache: TaintCache | None = None
) -> dict[str, list[str]]:
    """The functions of a C file that are not clean source, with the rules that dirty each one.

    A function is dirty when its body holds a cheat (written out, or through a macro or an inline helper), a
    decompiler temporary, a machine name, a pad access, a local pad struct, a View type reference or a placeholder
    field. It is dirty too when it names a repo struct that is itself dirty: a View struct, a struct with a pad or
    a struct with a placeholder field. A build that matches the bytes of a dirty function counts it fuzzy.

    With a `cache` the headers, their tainted structs and each source's result are computed once and reused. The
    result is the same with or without one, except that only a cache with `readers` can find an unread field.
    """
    path = project_root / source_path
    if not source_path or not path.is_file():
        return {}
    roots = list(include_dirs) if include_dirs is not None else [project_root / "include"]
    key = (project_root, source_path, tuple(roots))
    if cache is not None and key in cache.sources:
        return {name: list(rules) for name, rules in cache.sources[key].items()}
    text = path.read_text(encoding="utf-8", errors="replace")
    facts = [_header_facts(h, roots, cache) for h in _referenced_headers(project_root, path, roots, cache)]
    out = _assign(
        text,
        [
            *c_hits(text, [m for f in facts for m in f.macros]),
            *machine_hits(text),
            *temp_hits(text),
            *pad_access_hits(text),
            *pad_struct_hits(text),
            *view_struct_hits(text, False),
            *placeholder_field_hits(text),
        ],
    )
    _follow_inlined(strip(text), out)
    dirty: dict[str, list[str]] = {}
    for fact in facts:
        for name, rules in fact.structs.items():
            dirty.setdefault(name, rules)
    if dirty:
        code = strip(text)
        for d in definitions(code):
            if not d.body:
                continue
            tokens = set(_IDENT.findall(code[d.start : d.end]))
            if tokens.isdisjoint(dirty.keys()):
                continue
            for name, rules in dirty.items():
                if name in tokens:
                    found = out.setdefault(d.name, [])
                    found += [r for r in rules if r not in found]
    if cache is not None:
        cache.sources[key] = {name: list(rules) for name, rules in out.items()}
    return out
