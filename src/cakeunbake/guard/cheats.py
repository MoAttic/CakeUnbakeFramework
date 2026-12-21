"""The cheat and fuzzy match detectors.

A matching build proves the bytes. These prove the source that made them is real C: no inline assembly, no
assembler macros, no FAKEMATCH or NON_MATCHING side, no raw words in tracked assembly and no raw pointer offset
casts that stand in for a struct. The same detection taints a function in the build, so a function that builds
exact only through a cheat counts fuzzy.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from cakeunbake.guard.source import definitions, line_of, strip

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


@dataclass(frozen=True)
class Hit:
    rule: str
    line: int
    text: str


def c_hits(text: str) -> list[Hit]:
    """Every cheat in a C or C++ file. FAKEMATCH and NON_MATCHING are read in comments too."""
    code = strip(text)
    hits: list[Hit] = []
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
    register used as a local variable name."""
    code = strip(text)
    hits = [Hit("style.machine-name", line_of(code, m.start()), m.group(0)) for m in MACHINE_NAME.finditer(code)]
    for m in REGISTER_LOCAL.finditer(code):
        if m.group("type") not in _NOT_A_TYPE:
            hits.append(Hit("style.machine-name", line_of(code, m.start("name")), m.group("name")))
    return sorted(hits, key=lambda h: (h.line, h.text))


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
    """The functions of a C file that a cheat touches, with the rules that touch each one.

    A hit inside a function body taints that function. A hit in the lines just above a definition (comments and
    blank lines only between) taints that definition too.
    """
    hits = c_hits(text)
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
_PAD_MEMBER = re.compile(r"\b(?:pad|gap|unk)\w*\s*\[", re.I)
_STRUCT_OPEN = re.compile(r"\b(?:struct|union)\b[^;{}()]*\{")


def raw_file_name(name: str) -> bool:
    """A file named for an address or a decompiler label (`code_800...`, `data_800...`, `sub_...`)."""
    return bool(RAW_FILE.match(name))


def temp_hits(text: str) -> list[Hit]:
    """Every decompiler temporary: `spXX`, `temp_*`, `var_*`, `argN` and `phi_*`."""
    code = strip(text)
    return [Hit("style.decompiler-temp", line_of(code, m.start()), m.group(0)) for m in DECOMPILER_TEMP.finditer(code)]


def pad_struct_hits(text: str) -> list[Hit]:
    """Every inline struct or union that stands in for a layout with a `pad`, `gap` or `unk` array."""
    code = strip(text)
    hits: list[Hit] = []
    for match in _STRUCT_OPEN.finditer(code):
        open_at = match.end() - 1
        depth = 0
        end = len(code)
        for i in range(open_at, len(code)):
            depth += (code[i] == "{") - (code[i] == "}")
            if depth == 0:
                end = i
                break
        member = _PAD_MEMBER.search(code, open_at, end)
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
        depth, i = 0, m.end() - 1
        while i < len(code):
            depth += (code[i] == "{") - (code[i] == "}")
            if depth == 0:
                break
            i += 1
        tail = _TYPEDEF_BODY.match(code, i)
        if tail:
            seen.setdefault(tail.group(1), line_of(code, tail.start(1)))
    return sorted(seen.items(), key=lambda kv: kv[1])
