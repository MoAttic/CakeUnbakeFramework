"""Read C and C++ source the way the guardrails need: code without comments and strings, and its definitions."""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass, field

from cakeunbake.language import title_of

KEYWORDS = frozenset(
    [
        "if",
        "else",
        "for",
        "while",
        "do",
        "switch",
        "case",
        "return",
        "sizeof",
        "typedef",
        "struct",
        "union",
        "enum",
        "static",
        "extern",
        "const",
        "volatile",
        "inline",
        "register",
        "goto",
        "break",
        "continue",
        "default",
        "__asm__",
        "__asm",
        "asm",
        "__attribute__",
        "__attribute",
    ]
)
_DEFINITION = re.compile(
    r"^[ \t]*(?P<head>(?:[A-Za-z_][\w]*[ \t\*\n]+)+?)(?P<name>[A-Za-z_]\w*)\s*"
    r"\((?P<params>[^;{}()]*(?:\([^)]*\)[^;{}()]*)*)\)\s*(?P<end>[{;])",
    re.M,
)


def language(path: str) -> str:
    """The title of the language plugin that owns this path, or an empty string."""
    return title_of(path)


def in_library(rel: str) -> bool:
    """True for a path under `lib/`, relative to a source or include root: SDK code that keeps its own names."""
    return "lib" in rel.replace("\\", "/").split("/")[:2]


@functools.lru_cache(maxsize=64)
def strip(text: str) -> str:
    """The text with every comment and the inside of every string and character literal blanked.

    Line breaks stay where they were, so a line number in the result is a line number in the source.
    The last texts are kept, since each detector strips the file it reads.
    """
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i))
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append("".join(c if c == "\n" else " " for c in text[i:j]))
            i = j
        elif ch in "\"'":
            j = i + 1
            while j < n and text[j] != ch and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            j = min(j + 1, n)
            out.append(ch + " " * max(0, j - i - 2) + (ch if j - i >= 2 else ""))
            i = j
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


@dataclass(frozen=True)
class Definition:
    name: str
    line: int
    static: bool
    body: bool
    start: int
    end: int
    header_text: str
    params: str = ""


def definitions(code: str) -> list[Definition]:
    """Function definitions (with a body) and prototypes (ending in `;`) of stripped code at file scope."""
    out: list[Definition] = []
    depth_at = depths(code)
    for match in _DEFINITION.finditer(code):
        name = match.group("name")
        head = match.group("head")
        words = head.replace("*", " ").split()
        if name in KEYWORDS or any(w in ("return", "else", "typedef", "=") for w in words) or not words:
            continue
        if depth_at[match.start("name")] != 0:
            continue
        body = match.group("end") == "{"
        end = min(closing_brace(code, match.end() - 1) + 1, len(code)) if body else match.end()
        out.append(
            Definition(
                name,
                line_of(code, match.start("name")),
                "static" in words,
                body,
                match.start(),
                end,
                head,
                match.group("params"),
            )
        )
    return out


_TRANSPARENT = re.compile(r'\b(?:extern\s*"\s*"|namespace(?:\s+[A-Za-z_][\w:]*)*)\s*\{')
_TYPE = re.compile(
    r"^[ \t]*(?P<td>typedef[ \t\n]+)?(?P<kind>struct|union|enum)\b(?:[ \t\n]+class\b)?[ \t\n]*"
    r"(?P<name>[A-Za-z_]\w*)?[ \t\n]*(?::[^{;]*)?\{",
    re.M,
)


@dataclass(frozen=True)
class TypeDefinition:
    kind: str
    name: str
    line: int
    start: int
    end: int
    alias: str = ""


def type_definitions(code: str) -> list[TypeDefinition]:
    """Struct, union and enum definitions (with a body) of stripped code at file scope, typedef aliases included."""
    out: list[TypeDefinition] = []
    depth_at = depths(code)
    for match in _TYPE.finditer(code):
        if depth_at[match.start("kind")] != 0:
            continue
        end = min(closing_brace(code, match.end() - 1) + 1, len(code))
        alias = ""
        if match.group("td"):
            tail = re.match(r"[^;{}]*", code[end:])
            names = re.findall(r"[A-Za-z_]\w*", tail.group(0) if tail else "")
            alias = names[0] if names else ""
        name = match.group("name") or alias
        if not name:
            continue
        kind = "enum" if match.group("kind") == "enum" else "struct"
        line = line_of(code, match.start("kind"))
        out.append(TypeDefinition(kind, name, line, match.start(), end, alias if alias != name else ""))
    return out


_TOKEN = re.compile(r"[{}]|^[ \t]*#[ \t]*(?P<word>if|ifdef|ifndef|elif|elifdef|elifndef|else|endif)\b", re.M)


@dataclass
class _Conditional:
    """One open `#if` group: the open braces before it and those at the end of each branch read so far."""

    before: tuple[bool, ...]
    ends: list[tuple[bool, ...]] = field(default_factory=list)

    def after(self) -> tuple[bool, ...]:
        """The open braces that hold after `#endif`.

        Only one branch is ever compiled. Branches that disagree come from a brace that a later group of the same
        condition balances, so the branch that moved the depth furthest wins, and the first one on a tie.
        """
        return max(self.ends, key=lambda end: abs(len(end) - len(self.before)))


def _branch(groups: list[_Conditional], word: str, braces: tuple[bool, ...]) -> tuple[bool, ...]:
    """The open braces after one conditional directive, with the stack of open groups kept in step."""
    if word.startswith("if"):
        groups.append(_Conditional(braces))
        return braces
    if not groups:
        return braces
    groups[-1].ends.append(braces)
    return groups.pop().after() if word == "endif" else groups[-1].before


def depths(code: str) -> list[int]:
    """The brace depth at every offset. The braces of `extern "C"` and `namespace` blocks add no depth.

    Every branch of a preprocessor conditional starts from the depth before the conditional.
    """
    transparent = {m.end() - 1 for m in _TRANSPARENT.finditer(code)}
    depths: list[int] = []
    braces: tuple[bool, ...] = ()
    groups: list[_Conditional] = []
    for token in _TOKEN.finditer(code):
        at, word = token.start(), token.group("word")
        depths += [braces.count(True)] * (at + 1 - len(depths))
        if word is None:
            braces = (*braces, at not in transparent) if code[at] == "{" else braces[:-1]
        else:
            braces = _branch(groups, word, braces)
    return depths + [braces.count(True)] * (len(code) + 1 - len(depths))


def closing_brace(code: str, open_at: int) -> int:
    """The offset of the brace that closes the one at `open_at` in stripped code, or the length of the code.

    A block that opens inside a branch of a preprocessor conditional never closes in a sibling branch. A block that
    each branch closes for itself ends at the last of those braces.
    """
    braces: tuple[bool, ...] = ()
    groups: list[_Conditional] = []
    sibling = 0
    closed = len(code)
    for token in _TOKEN.finditer(code, open_at):
        at, word = token.start(), token.group("word")
        if sibling:
            sibling += (word or "").startswith("if") - (word == "endif")
        elif word is None:
            if code[at] == "{" and (braces or at == open_at):
                braces = (*braces, True)
            elif code[at] == "}" and braces:
                braces = braces[:-1]
                closed = at
        elif not groups and word.startswith("el"):
            sibling = 1
        else:
            braces = _branch(groups, word, braces)
        if not braces and not groups:
            return closed
    return len(code)
