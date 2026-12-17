"""The data directive assembler: the bytes of a split assembly file without any external tool.

A split writes each function and each run of data as directives (`.word`, `.half`, `.byte`, `.space`, `.ascii`),
with the instruction text kept as a comment. This assembler reads exactly that form, so a build of a fresh split
needs no cross toolchain. An instruction line is refused by name: hand written assembly goes through the
toolchain of the console plugin.
"""

from __future__ import annotations

import ast
import re
import struct
from dataclasses import dataclass, field

_LABEL = re.compile(r"^([A-Za-z_.$][\w.$]*):")
_NUMBER = re.compile(r"^-?(0x[0-9a-fA-F]+|0b[01]+|0o[0-7]+|\d+)$")
_IGNORED = {".globl", ".global", ".local", ".type", ".size", ".set", ".ent", ".end", ".fmask", ".mask", ".frame"}
_IGNORED |= {".weak", ".hidden", ".file", ".loc", ".option", ".abicalls", ".previous", ".nan", ".module"}
_SIZES = {".word": 4, ".4byte": 4, ".long": 4, ".half": 2, ".short": 2, ".2byte": 2, ".byte": 1, ".quad": 8}
_SECTION_ALIASES = {".text": ".text", ".data": ".data", ".rdata": ".rodata", ".bss": ".bss", ".sdata": ".sdata"}


class AsmError(ValueError):
    """A line the data directive assembler does not take. The message names the file line."""


@dataclass
class Assembled:
    sections: dict[str, bytearray] = field(default_factory=dict)
    labels: dict[str, tuple[str, int]] = field(default_factory=dict)

    def section(self, name: str) -> bytes:
        return bytes(self.sections.get(name, b""))


def _strip_comment(line: str) -> str:
    out = []
    quoted = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == '"' and (i == 0 or line[i - 1] != "\\"):
            quoted = not quoted
        if not quoted and (ch == "#" or line.startswith("//", i)):
            break
        out.append(ch)
        i += 1
    return "".join(out).strip()


def _split_args(text: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    quoted = False
    for i, ch in enumerate(text):
        if ch == '"' and (i == 0 or text[i - 1] != "\\"):
            quoted = not quoted
        if ch == "," and not quoted:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
    if current or parts:
        parts.append("".join(current).strip())
    return [p for p in parts if p]


def _value(token: str, labels: dict[str, tuple[str, int]], bases: dict[str, int], where: str) -> int:
    if _NUMBER.match(token):
        return int(token, 0)
    if token in labels:
        section, offset = labels[token]
        return bases.get(section, 0) + offset
    raise AsmError(f"{where}: {token!r} is not a number or a label of this file")


def _remove_block_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)


def assemble(text: str, little: bool, bases: dict[str, int] | None = None, name: str = "<asm>") -> Assembled:
    """Assemble data directives. `bases` gives the address of each section for label values inside `.word`."""
    bases = bases or {}
    lines = _remove_block_comments(text).splitlines()
    result = Assembled()
    for pass_number in (1, 2):
        sections: dict[str, bytearray] = {}
        current = ".text"
        for number, raw in enumerate(lines, 1):
            where = f"{name}:{number}"
            line = _strip_comment(raw)
            while True:
                match = _LABEL.match(line)
                if not match:
                    break
                if pass_number == 1:
                    if match.group(1) in result.labels:
                        raise AsmError(f"{where}: label {match.group(1)} is defined twice")
                    result.labels[match.group(1)] = (current, len(sections.setdefault(current, bytearray())))
                line = line[match.end() :].strip()
            if not line:
                continue
            head = re.split(r"\s+", line, maxsplit=1)[0]
            rest = line[len(head) :].strip()
            buf = sections.setdefault(current, bytearray())
            if head in _SECTION_ALIASES:
                current = _SECTION_ALIASES[head]
            elif head in (".section", ".pushsection"):
                current = _split_args(rest)[0] if rest else ".text"
            elif head == ".popsection":
                current = ".text"
            elif head in _IGNORED:
                continue
            elif head in _SIZES:
                width = _SIZES[head]
                for token in _split_args(rest):
                    value = _value(token, result.labels, bases, where) if pass_number == 2 else 0
                    buf += (value & ((1 << (8 * width)) - 1)).to_bytes(width, "little" if little else "big")
            elif head in (".space", ".skip", ".zero"):
                args = _split_args(rest)
                fill = int(args[1], 0) if len(args) > 1 else 0
                buf += bytes([fill & 0xFF]) * int(args[0], 0)
            elif head in (".align", ".p2align", ".balign"):
                amount = int(_split_args(rest)[0], 0)
                step = amount if head == ".balign" else 1 << amount
                while step and len(buf) % step:
                    buf.append(0)
            elif head in (".ascii", ".asciz", ".string"):
                for token in _split_args(rest):
                    if not (token.startswith('"') and token.endswith('"')):
                        raise AsmError(f"{where}: {head} takes quoted text")
                    raw_text = ast.literal_eval("b" + token)
                    buf += raw_text + (b"\x00" if head != ".ascii" else b"")
            elif head == ".float":
                for token in _split_args(rest):
                    buf += struct.pack("<f" if little else ">f", float(token))
            elif head.startswith("."):
                raise AsmError(f"{where}: directive {head} is not one the data assembler takes")
            else:
                raise AsmError(
                    f"{where}: instruction {head} is not assembled here; hand written assembly goes through "
                    "the plugin toolchain"
                )
        if pass_number == 2:
            result.sections = sections
    return result
