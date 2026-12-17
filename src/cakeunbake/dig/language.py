"""The language of a source path, read from its suffix."""

from __future__ import annotations

_LANGUAGES = {
    ".c": "C",
    ".h": "C",
    ".cpp": "C++",
    ".cc": "C++",
    ".cxx": "C++",
    ".hpp": "C++",
    ".s": "ASM",
    ".asm": "ASM",
    ".inc": "ASM",
    ".dsm": "ASM",
    ".vsm": "ASM",
    ".vcl": "ASM",
}


def language_of(path: str) -> str:
    lower = path.lower()
    dot = lower.rfind(".")
    if dot < 0:
        return ""
    if path[dot:] == ".S":
        return "ASM"
    return _LANGUAGES.get(lower[dot:], "")
