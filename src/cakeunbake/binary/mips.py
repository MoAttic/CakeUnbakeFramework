"""MIPS words: the function bounds of a run of code and the relocations a linker applies.

Both consoles of the framework run a MIPS processor, so this layer is shared. The byte order is a parameter.
"""

from __future__ import annotations

import difflib
import struct
from collections.abc import Iterable
from dataclasses import dataclass

JR_RA = 0x03E00008
R_MIPS_NONE = 0
R_MIPS_32 = 2
R_MIPS_26 = 4
R_MIPS_HI16 = 5
R_MIPS_LO16 = 6
RELOCATION_NAMES = {
    R_MIPS_32: "R_MIPS_32",
    R_MIPS_26: "R_MIPS_26",
    R_MIPS_HI16: "R_MIPS_HI16",
    R_MIPS_LO16: "R_MIPS_LO16",
}
_BRANCH_OPS = {4, 5, 6, 7, 20, 21, 22, 23}
_REGIMM_BRANCHES = {0, 1, 2, 3, 16, 17, 18, 19}


class RelocationError(ValueError):
    """A relocation the linker of the framework does not apply."""


def words(data: bytes, little: bool) -> list[int]:
    count = len(data) // 4
    return list(struct.unpack(("<" if little else ">") + "I" * count, data[: count * 4]))


def pack_words(values: Iterable[int], little: bool) -> bytes:
    items = list(values)
    return struct.pack(("<" if little else ">") + "I" * len(items), *items)


def branch_target(word: int, pc: int) -> int | None:
    """The target of a conditional branch at pc, or None when the word is no branch."""
    op = word >> 26
    rt = (word >> 16) & 0x1F
    rs = (word >> 21) & 0x1F
    is_branch = op in _BRANCH_OPS or (op == 1 and rt in _REGIMM_BRANCHES) or (op in (17, 18) and rs == 8)
    if not is_branch:
        return None
    offset = word & 0xFFFF
    if offset & 0x8000:
        offset -= 0x10000
    return (pc + 4 + (offset << 2)) & 0xFFFFFFFF


def jump_target(word: int, pc: int) -> int | None:
    """The target of a j or jal at pc, or None."""
    if word >> 26 not in (2, 3):
        return None
    return ((pc + 4) & 0xF0000000) | ((word & 0x3FFFFFF) << 2)


def is_call(word: int) -> bool:
    return word >> 26 == 3


@dataclass(frozen=True)
class Bound:
    start: int
    end: int


def function_bounds(data: bytes, base: int, little: bool, starts: Iterable[int] = ()) -> list[Bound]:
    """The functions of a run of code that starts at address `base`.

    A function ends at the delay slot of a `jr $ra` when no branch inside it reaches past that point. Zero words
    after a function are alignment and belong to no function. A known start (a symbol or a call target) always
    opens a new function. The result is ordered and covers no byte twice.
    """
    values = words(data, little)
    end_addr = base + len(values) * 4
    known = {s for s in starts if base <= s < end_addr}
    for i, word in enumerate(values):
        if is_call(word):
            target = jump_target(word, base + i * 4)
            if target is not None and base <= target < end_addr:
                known.add(target)
    out: list[Bound] = []
    i = 0
    while i < len(values):
        if values[i] == 0 and base + i * 4 not in known:
            i += 1
            continue
        start = i
        reach = base + i * 4
        j = i
        while j < len(values):
            pc = base + j * 4
            if j > start and pc in known:
                break
            target = branch_target(values[j], pc)
            if target is not None and target > reach:
                reach = target
            if values[j] == JR_RA and pc + 8 > reach:
                j += 2
                break
            j += 1
        j = min(j, len(values))
        out.append(Bound(base + start * 4, base + j * 4))
        i = j
    return out


@dataclass(frozen=True)
class Fixup:
    """One relocation to apply: the offset in the bytes, its type, the target address and an explicit addend."""

    offset: int
    type: int
    target: int
    addend: int | None = None


def apply_relocations(data: bytearray, fixups: list[Fixup], little: bool) -> None:
    """Apply MIPS relocations in place with the o32 rules for REL (implicit addend) and RELA entries."""
    end = "<" if little else ">"

    def get(offset: int) -> int:
        value: int = struct.unpack_from(end + "I", data, offset)[0]
        return value

    def put(offset: int, value: int) -> None:
        struct.pack_into(end + "I", data, offset, value & 0xFFFFFFFF)

    pending_hi: list[Fixup] = []
    for fix in fixups:
        word = get(fix.offset)
        if fix.type == R_MIPS_NONE:
            continue
        if fix.type == R_MIPS_32:
            addend = word if fix.addend is None else fix.addend
            put(fix.offset, fix.target + addend)
        elif fix.type == R_MIPS_26:
            addend = (word & 0x3FFFFFF) << 2 if fix.addend is None else fix.addend
            put(fix.offset, (word & 0xFC000000) | (((fix.target + addend) >> 2) & 0x3FFFFFF))
        elif fix.type == R_MIPS_HI16:
            pending_hi.append(fix)
        elif fix.type == R_MIPS_LO16:
            lo = word & 0xFFFF
            lo_signed = lo - 0x10000 if lo & 0x8000 else lo
            matched = [h for h in pending_hi if h.target == fix.target]
            pending_hi = [h for h in pending_hi if h.target != fix.target]
            for hi in matched:
                hi_word = get(hi.offset)
                full = ((hi_word & 0xFFFF) << 16) + lo_signed if hi.addend is None else hi.addend
                value = hi.target + full
                put(hi.offset, (hi_word & 0xFFFF0000) | (((value + 0x8000) >> 16) & 0xFFFF))
            addend = lo_signed if fix.addend is None else fix.addend
            put(fix.offset, (word & 0xFFFF0000) | ((fix.target + addend) & 0xFFFF))
        else:
            raise RelocationError(f"relocation type {fix.type} at 0x{fix.offset:x} is not applied")
    if pending_hi:
        raise RelocationError(f"R_MIPS_HI16 at 0x{pending_hi[0].offset:x} has no R_MIPS_LO16 after it")


def mask_relocated(data: bytes, offsets: dict[int, int], little: bool) -> bytes:
    """The bytes with the fields each relocation writes cleared, for a compare that ignores where things landed."""
    out = bytearray(data)
    end = "<" if little else ">"
    masks = {R_MIPS_26: 0xFC000000, R_MIPS_HI16: 0xFFFF0000, R_MIPS_LO16: 0xFFFF0000, R_MIPS_32: 0}
    for offset, kind in offsets.items():
        if offset + 4 <= len(out):
            value = struct.unpack_from(end + "I", out, offset)[0]
            struct.pack_into(end + "I", out, offset, value & masks.get(kind, 0xFFFFFFFF))
    return bytes(out)


def similarity(left: bytes, right: bytes, little: bool) -> float:
    """How alike two runs of code are, word by word. Equal bytes give exactly 1 and any difference stays below it."""
    if left == right:
        return 1.0
    a, b = words(left, little), words(right, little)
    if not a or not b:
        return 0.0
    return min(difflib.SequenceMatcher(a=a, b=b, autojunk=False).ratio(), 0.999)
