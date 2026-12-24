"""The fields of a struct: how they are declared, which names hide a pad, and which ones no code reads.

A pad passes for a field when it takes a name that says nothing about what it holds, such as `unused`, `m_Unread` or
`dummy4`. `hides_pad` reads the name by its words, so `reservedCount`, `unreadMessages`, `paddr` and `joypad` stay
real names. A pad can also take a name that sounds real. `Readers` finds those once a tree is all source: a byte
array that nothing names was never read by the original either, so its declaration lists what does touch it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from cakeunbake.guard.source import closing_brace, definitions, depths, strip

STRUCT_OPEN = re.compile(r"\b(?:struct|union)\b[^;{}()]*\{")


@dataclass(frozen=True)
class StructDef:
    """A struct or union with a body: its names (tag and typedef alias) and its span in the stripped code."""

    names: tuple[str, ...]
    start: int
    end: int


def struct_defs(code: str) -> list[StructDef]:
    """Every struct and union with a body in stripped code, nested ones included, with its tag and alias."""
    out: list[StructDef] = []
    for match in STRUCT_OPEN.finditer(code):
        close = closing_brace(code, match.end() - 1)
        names: list[str] = []
        tag = re.match(r"(?:struct|union)\s+(\w+)", match.group(0))
        if tag:
            names.append(tag.group(1))
        before = code[: match.start()]
        stmt = before[max(before.rfind(";"), before.rfind("}"), before.rfind("{")) + 1 :]
        end = close
        if re.search(r"\btypedef\b", stmt):
            alias = re.match(r"\}\s*(\w+)\s*;", code[close:])
            if alias:
                names.append(alias.group(1))
                end = close + alias.end()
        out.append(StructDef(tuple(names), match.start(), end))
    return out


@dataclass(frozen=True)
class Member:
    """One declared field: its type with any stars, its name, whether it is an array, and where its name starts."""

    type: str
    name: str
    array: bool
    at: int
    union: bool = False


DIRECTIVE = re.compile(r"^[ \t]*#(?:[^\n\\]|\\\n|\\.)*", re.M)
_BRACKETS = re.compile(r"\[([^\]]*)\]")
_ATTRIBUTE = re.compile(r"\b(?:__attribute__|__declspec|alignas|_Alignas)\s*\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)")
_ACCESS_LABEL = re.compile(r"\b(?:public|private|protected)\s*:(?!:)")
_FUNCTION_POINTER = re.compile(r"\(\s*\*+\s*(?:const\s+)?(\w+)\s*(\[\s*\])?\s*\)\s*\(")
_DECLARATOR = re.compile(
    r"(?P<type>.*?)(?P<name>[A-Za-z_]\w*)\s*(?P<array>(?:\[\s*\]\s*)*)(?::(?!:)[^:]*)?(?:=.*)?", re.S
)
_NOT_A_FIELD = re.compile(r"\s*(?:typedef|using|friend|template)\b")


def blank(match: re.Match[str]) -> str:
    return re.sub(r"[^\n]", " ", match.group(0))


def _statement_members(text: str, at: int, union: bool) -> list[Member]:
    """The fields that one declaration of a struct body declares. A method and a macro line declare none."""
    if _NOT_A_FIELD.match(text):
        return []
    pointer = _FUNCTION_POINTER.search(text)
    if pointer:
        return [Member("(*)()", pointer.group(1), bool(pointer.group(2)), at + pointer.start(1), union)]
    if "(" in text:
        return []
    out: list[Member] = []
    base = ""
    offset = 0
    for piece in text.split(","):
        found = _DECLARATOR.fullmatch(piece.rstrip())
        if found:
            kind = found.group("type")
            if not base:
                base = kind.replace("*", " ").strip()
                if not base:
                    return []
            stars = "*" * kind.count("*")
            out.append(
                Member(
                    " ".join(base.split()) + stars,
                    found.group("name"),
                    bool(found.group("array")),
                    at + offset + found.start("name"),
                    union,
                )
            )
        offset += len(piece) + 1
    return out


def members(code: str) -> list[Member]:
    """Every field that the structs and unions of stripped code declare, each once, in the order written."""
    depth = depths(code)
    plain = DIRECTIVE.sub(blank, code)
    out: list[Member] = []
    for match in STRUCT_OPEN.finditer(code):
        open_at = match.end() - 1
        close = closing_brace(code, open_at)
        inside = depth[open_at] + 1
        # A nested body is blanked down to its opening brace: its own fields are read from its own struct.
        body = "".join(
            ch if depth[i] <= inside or ch == "\n" else " "
            for i, ch in enumerate(plain[open_at + 1 : close], open_at + 1)
        )
        for blanked in (_ATTRIBUTE, _ACCESS_LABEL):
            body = blanked.sub(blank, body)
        body = _BRACKETS.sub(lambda m: "[" + " " * len(m.group(1)) + "]", body)
        union = match.group(0).startswith("union")
        start = 0
        for stop in re.finditer(r"[;{]", body):
            piece = body[start : stop.start()]
            if stop.group(0) == "{" and "(" not in piece:
                continue  # A nested type: its own declarators follow the brace.
            if stop.group(0) == ";":
                out += _statement_members(piece, open_at + 1 + start, union)
            start = stop.end()
    return sorted(out, key=lambda m: m.at)


_STEMS = ("padding", "pad", "gap", "unknown", "unk", "unused", "unread", "reserved", "dummy", "spacer", "filler")
_LAYOUT = frozenset({"padding", "pad", "gap", "dummy", "spacer", "filler"})
"""The stems that are also things: a controller pad, a list dummy or a widget spacer is a struct or points at one."""
_ANY_STEM = "|".join([*_STEMS, *(s.capitalize() for s in _STEMS), *(s.upper() for s in _STEMS)])
_PREFIX = r"_*(?:[a-z]_+(?:[a-z]{1,2}(?=[A-Z]))?)?"
_HIDDEN = re.compile(rf"{_PREFIX}(?P<stems>(?:(?:{_ANY_STEM})_*)+)(?P<rest>.*)", re.S)
_OFFSET = re.compile(r"(?:0[xX])?[0-9A-F]+|(?:0x)?[0-9a-f]*\d[0-9a-f]*|[a-f]{1,2}|[a-f][A-F]")
_WORDS = re.compile(r"0[xX][0-9A-Fa-f]+|\d[0-9A-Fa-f]*|[A-Z]+(?![a-z])|[A-Z]?[a-z]+")
_UNIT_WORDS = frozenset(
    {
        "byte",
        "half",
        "halfword",
        "short",
        "word",
        "long",
        "int",
        "float",
        "double",
        "vector",
        "pointer",
        "ptr",
        "field",
        "first",
        "second",
        "third",
        "fourth",
        "fifth",
        "prefix",
        "suffix",
        "tail",
        "trailer",
        "header",
    }
)
_BULK_WORDS = frozenset(
    {
        "bytes",
        "halfwords",
        "shorts",
        "words",
        "floats",
        "pointers",
        "fields",
        "elements",
        "data",
        "space",
        "area",
        "block",
    }
)
_PLACE_WORDS = frozenset({"before", "after", "between"})
_ALIGN_PAD = re.compile(
    rf"{_PREFIX}(?:\w*(?:[Aa]lign(?:ment)?|[Ss]tride)_?)(?:[Pp]ad(?:ding)?|[Ff]ill(?:er)?)(?:_?\d+)?"
)
_LAST_PAD = re.compile(
    r"\w*?(?:[a-z0-9](?:Padding|Filler|Spacer|Unused|Unread)|_(?:padding|filler|spacer|unused|unread))"
)
_ARITHMETIC = re.compile(
    r"n?v?[usfUSF](?:8|16|32|64|128)|u?int(?:\d+)?(?:_t)?|UINT\d*|INT\d*|char|short|long|float|double|signed|unsigned"
    r"|_?[Bb]ool|BOOL|byte|BYTE|word|WORD|DWORD|u?char|ushort|ulong|undefined\d*|u_(?:char|short|int|long)|size_t"
)
_BYTE = re.compile(r"[us]8|v[us]8|u?int8_t|char|u_char|uchar|byte|BYTE|undefined1?")
_QUALIFIER = frozenset({"const", "volatile", "mutable", "static", "register"})


def _type_words(kind: str) -> list[str]:
    return [w for w in re.findall(r"\w+", kind) if w not in _QUALIFIER]


def _holds_bits(kind: str) -> bool:
    """True for a number or a `void *`: a type that says nothing about what it holds."""
    words = _type_words(kind)
    if "*" in kind:
        return words == ["void"]
    return bool(words) and all(_ARITHMETIC.fullmatch(w) for w in words)


def _holds_bytes(kind: str) -> bool:
    words = [w for w in _type_words(kind) if w not in ("signed", "unsigned")]
    return "*" not in kind and len(words) == 1 and _BYTE.fullmatch(words[0]) is not None


def _is_offset(word: str) -> bool:
    return _OFFSET.fullmatch(word) is not None or re.fullmatch(r"[A-H]", word) is not None


def _says_nothing(stems: str, rest: str, array: bool) -> bool:
    """True when what follows the stem is only an offset, a unit of storage or a place beside another field."""
    if not rest:
        return True
    if _OFFSET.fullmatch(rest):
        return True
    glued = rest[0].islower() and not stems.endswith("_")
    if glued or (rest[0].isupper() and stems.rstrip("_").isupper() and not stems.endswith("_")):
        return False
    words = [w if _is_offset(w) else w.lower() for w in _WORDS.findall(rest)]
    if words and words[0] in _PLACE_WORDS:
        return array or stems.strip("_").lower() not in _LAYOUT
    allowed = _UNIT_WORDS | _BULK_WORDS if array else _UNIT_WORDS
    return all(w in allowed or _is_offset(w) for w in words)


def hides_pad(member: Member) -> bool:
    """True when the name of a field admits a pad: a stem such as `unused` or `pad`, in any case and behind any
    prefix, with nothing after it that says what the field holds. An array may also end in one (`slotPadding`).
    A struct written in place is judged by its own fields."""
    if "{" in member.type:
        return False
    if _ALIGN_PAD.fullmatch(member.name) and _holds_bits(member.type):
        return True
    if member.array and _holds_bytes(member.type) and _LAST_PAD.fullmatch(member.name):
        return True
    found = _HIDDEN.fullmatch(member.name)
    if found is None:
        return False
    stems = found.group("stems")
    if not _says_nothing(stems, found.group("rest"), member.array):
        return False
    parts = {p.lower() for p in re.findall(_ANY_STEM, stems)}
    return member.array or not parts <= _LAYOUT or _holds_bits(member.type)


READERS_TAG = re.compile(r"@readers\s+(\w+(?:\s*,\s*\w+)*)")
_NAME = re.compile(r"[A-Za-z_]\w*")
_FILLED = re.compile(r"=\s*\{(?!\s*(?:0\s*,?\s*)?\})")
_INCLUDE_ASM = re.compile(r"\bINCLUDE_(?:ASM|RODATA|DATA)\s*\(")


class Readers:
    """What the whole tree reads, to tell a field from a pad with a borrowed name.

    A field is read when any code names it outside its own declaration. Only a tree that is all source can answer:
    while `complete` is false, or an INCLUDE_ASM stand in is left, a reader may still be assembly and nothing is
    called unread. Each file is read once, and only the files that hold a name in question are parsed.
    """

    def __init__(self, paths: Iterable[Path], complete: bool) -> None:
        self._paths = list(paths)
        self._complete = complete
        self._texts: dict[Path, str] | None = None
        self._code: dict[Path, str] = {}
        self._names: dict[Path, dict[str, int]] = {}
        self._read: dict[str, bool] = {}
        self._functions: dict[str, list[str]] | None = None
        self._filled: frozenset[str] | None = None
        self._defined: dict[str, int] = {}

    def _sources(self) -> dict[Path, str]:
        if self._texts is None:
            self._texts = {p: p.read_text(encoding="utf-8", errors="replace") for p in self._paths}
            if any(_INCLUDE_ASM.search(strip(t)) for t in self._texts.values() if "INCLUDE_" in t):
                self._complete = False
        return self._texts

    def _stripped(self, path: Path) -> str:
        if path not in self._code:
            self._code[path] = strip(self._sources()[path])
        return self._code[path]

    def reads(self, name: str) -> bool:
        """True when code of the tree names this field outside a struct body's own declarations."""
        if name not in self._read:
            word = re.compile(rf"\b{name}\b")
            self._read[name] = any(
                self._uses(p).get(name, 0) > 0 for p, t in self._sources().items() if name in t and word.search(t)
            )
        return self._read[name]

    def _uses(self, path: Path) -> dict[str, int]:
        """How often a file names each word, less the times it only declares a field of that name."""
        if path not in self._names:
            code = self._stripped(path)
            count: dict[str, int] = {}
            for m in _NAME.finditer(code):
                count[m.group(0)] = count.get(m.group(0), 0) + 1
            for member in members(code):
                count[member.name] -= 1
            self._names[path] = count
        return self._names[path]

    def _bodies(self) -> dict[str, list[str]]:
        """Each function the tree defines or declares, with the text of its definitions."""
        if self._functions is None:
            self._functions = {}
            for path in self._sources():
                code = self._stripped(path)
                for d in definitions(code):
                    bodies = self._functions.setdefault(d.name, [])
                    if d.body:
                        bodies.append(code[d.start : d.end])
        return self._functions

    def _data_types(self) -> frozenset[str]:
        """The words of every declaration that writes a value out in braces, and the types those types hold.

        The bytes of such a struct are in the source for anyone to read, so its fields hide nothing."""
        if self._filled is None:
            holds: dict[str, set[str]] = {}
            pending: set[str] = set()
            for path in self._sources():
                code = self._stripped(path)
                for d in struct_defs(code):
                    words = set(_NAME.findall(code[d.start : d.end]))
                    for name in d.names:
                        self._defined[name] = self._defined.get(name, 0) + 1
                        holds.setdefault(name, set()).update(words)
                for m in _FILLED.finditer(code):
                    start = max(code.rfind(ch, 0, m.start()) for ch in ";{}") + 1
                    pending |= set(_NAME.findall(code[start : m.start()]))
            seen: set[str] = set()
            while pending:
                name = pending.pop()
                if name not in seen:
                    seen.add(name)
                    pending |= holds.get(name, set()) - seen
            self._filled = frozenset(seen)
        return self._filled

    def _used(self, names: set[str]) -> bool:
        """True when the tree names one of these types anywhere but where it defines it. An unused type lays out
        nothing that a function could be graded on."""
        return any(
            sum(self._uses(p).get(n, 0) for p, t in self._sources().items() if n in t) > self._defined.get(n, 0)
            for n in names
        )

    def _proven(self, listed: list[str], names: set[str]) -> bool:
        """True when each listed reader is a function of the tree, and any body it has names the field or struct."""
        bodies = self._bodies()
        return bool(listed) and all(
            n in bodies and all(names & set(_NAME.findall(body)) for body in bodies[n]) for n in listed
        )

    def unread(self, text: str) -> list[Member]:
        """The byte arrays of a header's structs that no code reads and that list no proven `@readers`."""
        if not self._complete:
            return []
        self._sources()
        if not self._complete:
            return []
        code = strip(text)
        found = [
            m for m in members(code) if m.array and not m.union and _holds_bytes(m.type) and not self.reads(m.name)
        ]
        if not found:
            return []
        defs = struct_defs(code)
        out: list[Member] = []
        for m in found:
            around = [d for d in defs if d.start < m.at < d.end]
            names = {n for d in around for n in d.names}
            if m.name.startswith("_") and any(n.startswith("_") for n in names):
                continue  # C keeps such names for its own library: this is `_reent` or `__sFILE`, not a guess.
            given = any(_FILLED.search(code[d.end : _statement_end(code, d.end)]) for d in around)
            if given or names & self._data_types() or not self._used(names):
                continue
            if not self._proven(_listed_readers(text, m.at), {m.name, *names}):
                out.append(m)
        return out


def _statement_end(code: str, at: int) -> int:
    """The end of the declaration that a struct body belongs to, far enough to see a value it is given."""
    end = code.find(";", at)
    return end if end >= 0 else len(code)


def _listed_readers(text: str, at: int) -> list[str]:
    """The functions a field's own comment lists after `@readers`: on its line, or in the comment right above it."""
    line = text.rfind("\n", 0, at) + 1
    end = text.find("\n", at)
    note = text[at : end if end >= 0 else len(text)]
    above = text[:line].rstrip()
    opened = above.rfind("/*")
    if above.endswith("*/") and not above[above.rfind("\n", 0, opened) + 1 : opened].strip():
        note += above[opened:]
    else:
        for previous in reversed(above.splitlines()):
            if not previous.lstrip().startswith("//"):
                break
            note += previous
    found = READERS_TAG.search(note)
    return re.split(r"\s*,\s*", found.group(1)) if found else []
