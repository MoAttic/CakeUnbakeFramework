"""Read C and C++ source the way the guardrails need: code without comments and strings, and its definitions."""

from __future__ import annotations

import re
from dataclasses import dataclass

C_SUFFIXES = (".c", ".h")
CXX_SUFFIXES = (".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx")
ASM_SUFFIXES = (".s", ".S", ".asm", ".inc")
HEADER_SUFFIXES = (".h", ".hpp", ".hh", ".hxx")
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
    ]
)
_DEFINITION = re.compile(
    r"^[ \t]*(?P<head>(?:[A-Za-z_][\w]*[ \t\*\n]+)+?)(?P<name>[A-Za-z_]\w*)\s*"
    r"\((?P<params>[^;{}()]*(?:\([^)]*\)[^;{}()]*)*)\)\s*(?P<end>[{;])",
    re.M,
)


def language(path: str) -> str:
    if path.endswith(ASM_SUFFIXES):
        return "ASM"
    if path.endswith(CXX_SUFFIXES):
        return "C++"
    if path.endswith(C_SUFFIXES):
        return "C"
    return ""


def strip(text: str) -> str:
    """The text with every comment and the inside of every string and character literal blanked.

    Line breaks stay where they were, so a line number in the result is a line number in the source.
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
    depth_at = _depths(code)
    for match in _DEFINITION.finditer(code):
        name = match.group("name")
        head = match.group("head")
        words = head.replace("*", " ").split()
        if name in KEYWORDS or any(w in ("return", "else", "typedef", "=") for w in words) or not words:
            continue
        if depth_at[match.start("name")] != 0:
            continue
        body = match.group("end") == "{"
        end = _close(code, match.end() - 1) if body else match.end()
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
    depth_at = _depths(code)
    for match in _TYPE.finditer(code):
        if depth_at[match.start("kind")] != 0:
            continue
        end = _close(code, match.end() - 1)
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


def _depths(code: str) -> list[int]:
    """The brace depth at every offset. The braces of `extern "C"` and `namespace` blocks add no depth."""
    transparent = {m.end() - 1 for m in _TRANSPARENT.finditer(code)}
    depths = [0] * (len(code) + 1)
    depth = 0
    stack: list[bool] = []
    for i, ch in enumerate(code):
        depths[i] = depth
        if ch == "{":
            stack.append(i in transparent)
            if i not in transparent:
                depth += 1
        elif ch == "}" and stack and not stack.pop():
            depth -= 1
    depths[len(code)] = depth
    return depths


def _close(code: str, open_at: int) -> int:
    depth = 0
    for i in range(open_at, len(code)):
        if code[i] == "{":
            depth += 1
        elif code[i] == "}":
            depth -= 1
            if depth == 0:
                return i + 1
    return len(code)
