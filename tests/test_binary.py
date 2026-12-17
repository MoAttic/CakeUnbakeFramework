from __future__ import annotations

import pytest
import synth

from cakeunbake.binary.elf import Elf, ElfError
from cakeunbake.binary.iso9660 import Iso9660, IsoError
from cakeunbake.binary.mips import (
    R_MIPS_26,
    R_MIPS_32,
    R_MIPS_HI16,
    R_MIPS_LO16,
    Fixup,
    RelocationError,
    apply_relocations,
    branch_target,
    function_bounds,
    jump_target,
    mask_relocated,
    similarity,
    words,
)


def test_elf_reads_both_byte_orders() -> None:
    for little in (True, False):
        spec = synth.ElfSpec(
            little=little,
            entry=0x1000,
            sections=[synth.Sec(".text", flags=6, addr=0x1000, data=synth.pack(synth.leaf(1), little))],
            symbols=[synth.Sym("f", 0x1000, 12, 1, 2, ".text")],
        )
        elf = Elf.parse(synth.build_elf(spec))
        assert elf.little is little
        assert elf.entry == 0x1000
        text = elf.section(".text")
        assert text is not None and text.code and text.loaded
        assert words(elf.section_bytes(text), little)[1] == synth.JR_RA
        assert [s.name for s in elf.symbols() if s.name] == ["f"]
        assert elf.offset_of(0x1004) == text.offset + 4
        assert elf.section_at(0x1008) == text


def test_elf_refuses_other_files() -> None:
    with pytest.raises(ElfError):
        Elf.parse(b"not an elf at all" * 4)
    with pytest.raises(ElfError):
        Elf.parse(b"\x7fELF\x02" + bytes(60))


def test_relocatable_object_relocations() -> None:
    spec = synth.ElfSpec(
        little=False,
        relocatable=True,
        sections=[synth.Sec(".text", flags=6, data=synth.pack(synth.caller(None), False))],
        symbols=[synth.Sym("f", 0, 32, 1, 2, ".text"), synth.Sym("g", 0, 0, 1, 0, "UND")],
        relocations=[synth.Rel(".text", 8, R_MIPS_26, "g")],
    )
    elf = Elf.parse(synth.build_elf(spec))
    text = elf.section(".text")
    assert text is not None
    relocs = elf.relocations(text)
    assert len(relocs) == 1 and relocs[0].offset == 8 and relocs[0].type == R_MIPS_26
    assert elf.symbols()[relocs[0].symbol].name == "g"


def test_function_bounds_split_on_return_and_padding() -> None:
    code = synth.caller(0x80000420) + synth.leaf(1) + [0] + synth.leaf(2) + [0, 0, 0]
    bounds = function_bounds(synth.pack(code, False), 0x80000400, False)
    assert [(b.start, b.end) for b in bounds] == [
        (0x80000400, 0x80000420),
        (0x80000420, 0x8000042C),
        (0x80000430, 0x8000043C),
    ]


def test_function_bounds_follow_branches_past_a_return() -> None:
    beq_forward = 0x10000004  # beq zero, zero, +4 words: lands after the first jr ra
    code = [beq_forward, 0, synth.JR_RA, 0, 0x24020001, 0, synth.JR_RA, 0]
    bounds = function_bounds(synth.pack(code, True), 0x1000, True)
    assert [(b.start, b.end) for b in bounds] == [(0x1000, 0x1020)]


def test_function_bounds_keep_known_starts() -> None:
    code = [0x24020001, 0x24020002, synth.JR_RA, 0]
    bounds = function_bounds(synth.pack(code, True), 0x2000, True, starts=[0x2004])
    assert [(b.start, b.end) for b in bounds] == [(0x2000, 0x2004), (0x2004, 0x2010)]


def test_branch_and_jump_targets() -> None:
    assert branch_target(0x1000FFFF, 0x100) == 0x100
    assert branch_target(0x24020001, 0x100) is None
    assert jump_target(synth.jal(0x80000420), 0x80000400) == 0x80000420
    assert jump_target(0, 0) is None


def test_relocations_apply_like_a_linker() -> None:
    body = bytearray(synth.pack([0x0C000000, 0x3C040000, 0x24840004, 0x00000008], False))
    apply_relocations(
        body,
        [
            Fixup(0, R_MIPS_26, 0x80001234),
            Fixup(4, R_MIPS_HI16, 0x8000FFF0),
            Fixup(8, R_MIPS_LO16, 0x8000FFF0),
            Fixup(12, R_MIPS_32, 0x80000000),
        ],
        False,
    )
    values = words(bytes(body), False)
    assert values[0] == synth.jal(0x80001234)
    hi, lo = synth.hi_lo(0x8000FFF4)
    assert values[1] & 0xFFFF == hi and values[2] & 0xFFFF == lo
    assert values[3] == 0x80000008


def test_relocations_refuse_a_lone_hi16_and_unknown_types() -> None:
    with pytest.raises(RelocationError):
        apply_relocations(bytearray(4), [Fixup(0, R_MIPS_HI16, 0x1000)], True)
    with pytest.raises(RelocationError):
        apply_relocations(bytearray(4), [Fixup(0, 99, 0x1000)], True)


def test_mask_and_similarity() -> None:
    a = synth.pack([synth.jal(0x80001000), 1, 2], False)
    b = synth.pack([synth.jal(0x80002000), 1, 2], False)
    assert mask_relocated(a, {0: R_MIPS_26}, False) == mask_relocated(b, {0: R_MIPS_26}, False)
    assert similarity(a, a, False) == 1.0
    assert 0.5 < similarity(a, b, False) < 1.0
    assert similarity(a, b"", False) == 0.0


def test_iso_reads_files_and_raw_sectors() -> None:
    disc = synth.iso({"SYSTEM.CNF": b"BOOT2 = cdrom0:\\A.ELF;1\r\n", "A.ELF": b"x" * 3000})
    volume = Iso9660(disc)
    assert sorted(e.path for e in volume.files()) == ["A.ELF", "SYSTEM.CNF"]
    assert volume.read("a.elf") == b"x" * 3000
    raw = bytearray()
    for i in range(len(disc) // 2048):
        raw += synth_raw_sector(disc[i * 2048 : (i + 1) * 2048])
    assert Iso9660(bytes(raw)).read("A.ELF") == b"x" * 3000
    with pytest.raises(FileNotFoundError):
        volume.read("missing")
    with pytest.raises(IsoError):
        Iso9660(bytes(40000))


def synth_raw_sector(user: bytes) -> bytes:
    return b"\x00" + b"\xff" * 10 + b"\x00" + bytes(3) + b"\x01" + user + bytes(288)
