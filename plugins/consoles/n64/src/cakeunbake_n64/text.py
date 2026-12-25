"""The line passes over the compiler's assembly: HI/LO hazard nops and data alignment."""

from __future__ import annotations

import re

from cakeunbake_n64.fsplit import GROUP

HILO_READERS = ("mult", "multu", "dmult", "dmultu", "div", "divu", "ddiv", "ddivu", "mthi", "mtlo")
UNALIGNED = {"word": ".4byte", "half": ".2byte", "short": ".2byte"}
LOOSE_DATA = re.compile(GROUP + r"\Z")
SPELLED = re.compile(r"^r(?=data\Z)")  # the one spelling of the read-only section the compare uses
SET_ORDER = re.compile(r"\.set\s+(noreorder|reorder)\b")
LOCAL_LABEL = re.compile(r"[\w.\x24]+:")


def _instruction(code: str) -> str:
    """The mnemonic of a line of code without its comment, empty for a directive or a label."""
    if not code or code.startswith(".") or LOCAL_LABEL.match(code):
        return ""
    return code.split(None, 1)[0]


def hilo_hazard(text: str) -> str:
    """Put two nops where the compiler placed an mfhi or mflo right before a mult, div, mthi or mtlo.

    The R4000 reads HI and LO late: an mfhi or mflo needs two instructions before the next mult, div, mthi or mtlo.
    The assembler that made the images wrote two nops where the compiler placed the two back to back (it lays the gap
    itself only when one instruction is already between), so here they stay adjacent. The nops go only into
    `.set reorder` text, where the assembler owns the slots.
    """
    out: list[str] = []
    adjacent = False
    reorder = True
    for line in text.splitlines(keepends=True):
        code = line.split("#", 1)[0].strip()
        order = SET_ORDER.match(code)
        word = _instruction(code)
        if order:
            reorder = order.group(1) == "reorder"
        elif word:
            # a three operand mult or div does not write HI and LO
            writes = word in HILO_READERS and (word.startswith("m") or len(code.split(",")) < 3)
            if adjacent and reorder and writes:
                out.append("\tnop\n\tnop\n")
            adjacent = word in ("mfhi", "mflo")
        out.append(line)
    return "".join(out)


def _unalign(line: str) -> str:
    """A word or half directive spelled as unaligned data."""
    found = re.match(r"^(\s*)\.(word|half|short)\b", line)
    return line if not found else found.group(1) + UNALIGNED[found.group(2)] + line[found.end() :]


def _section_of(line: str) -> str | None:
    """The section a directive line opens, or None for any other line."""
    found = re.match(r"\s*\.section\s+\.?(\w+)", line) or re.match(r"\s*\.(text|" + GROUP + r"|bss)\b", line)
    return found.group(1) if found else None


def _over_aligns(line: str, start: int) -> bool:
    """An alignment a section that starts at `start` cannot meet."""
    asked = re.match(r"\s*\.(p2)?align\b\s*(\d*)", line)
    return bool(asked and (start % 4 or (asked.group(2) and start % (1 << int(asked.group(2))))))


def strip_align(text: str, start: int, sections: list[str]) -> str:
    """Drop the alignment a start that is off an 8 byte boundary cannot meet from the data sections of the assembly.

    The assembler pads from the section start, so it would pad where the image, aligned by address, did not. Off a
    word boundary the image packs the data at the byte: all alignment goes and words and halves are spelled as
    unaligned data. `sections` limits that to the named sections: the others start on an 8 byte boundary and keep
    their alignment.
    """
    only = {SPELLED.sub("ro", n) for n in sections if n}
    out: list[str] = []
    section = "text"
    for line in text.splitlines(keepends=True):
        opened = _section_of(line)
        if opened:
            section = opened
        elif LOOSE_DATA.match(section) and (not only or SPELLED.sub("ro", section) in only):
            if _over_aligns(line, start):
                continue
            if start % 4:
                line = _unalign(line)
        out.append(line)
    return "".join(out)
