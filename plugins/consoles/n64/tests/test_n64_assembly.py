"""The assembly passes: HI/LO nops, data alignment and the function split."""

from __future__ import annotations

from cakeunbake_n64 import fsplit, text


def test_hilo_hazard_pads_an_adjacent_read_and_write() -> None:
    source = "\tmfhi\t$2\n\tmult\t$3,$4\n"
    assert text.hilo_hazard(source) == "\tmfhi\t$2\n\tnop\n\tnop\n\tmult\t$3,$4\n"
    assert text.hilo_hazard("\tmflo\t$2\n\tmtlo\t$3\n") == "\tmflo\t$2\n\tnop\n\tnop\n\tmtlo\t$3\n"


def test_hilo_hazard_leaves_a_gap_noreorder_and_three_operand_mult_alone() -> None:
    gap = "\tmfhi\t$2\n\taddu\t$5,$5,$5\n\tmult\t$3,$4\n"
    assert text.hilo_hazard(gap) == gap
    frozen = "\t.set\tnoreorder\n\tmfhi\t$2\n\tmult\t$3,$4\n\t.set\treorder\n"
    assert text.hilo_hazard(frozen) == frozen
    three = "\tmflo\t$2\n\tdiv\t$3,$4,$5\n"
    assert text.hilo_hazard(three) == three


def test_strip_align_drops_alignment_off_the_boundary_and_unaligns_words() -> None:
    source = ".data\n.align 3\n.word 1\n.half 2\n"
    assert text.strip_align(source, 4, []) == ".data\n.word 1\n.half 2\n"
    assert text.strip_align(source, 1, []) == ".data\n.4byte 1\n.2byte 2\n"
    assert text.strip_align(source, 0, []) == source
    assert text.strip_align(".text\n.align 3\n", 1, []) == ".text\n.align 3\n"


def test_strip_align_limits_itself_to_named_sections() -> None:
    source = ".data\n.align 3\n.section .rdata\n.align 3\n.word 1\n"
    assert text.strip_align(source, 1, ["rdata"]) == ".data\n.align 3\n.section .rdata\n.4byte 1\n"


def test_fsplit_gives_functions_and_globals_their_own_sections() -> None:
    source = '.section .func_a,"ax",@progbits\nfunc_a:\n\tjr\t$31\n.section .rdata\nmsg:\n\t.asciz "hi"\n'
    assert fsplit.fsplit(source, {}) == (
        '.section\t.text.func_a,"ax",@progbits\nfunc_a:\n\tjr\t$31\n'
        '.section\t.rdata.msg,"a",@progbits\nmsg:\n\t.asciz "hi"\n'
    )


def test_fsplit_hands_a_pool_to_the_function_whose_code_names_it() -> None:
    source = (
        '.section .func_a,"ax",@progbits\nfunc_a:\n\tlui\t$2,%hi(.LC0)\n'
        ".section .rdata\n.LC0:\n\t.word 1\n\t.align 3\n\t.double 2\n"
    )
    out = fsplit.fsplit(source, {})
    assert '.section\t.rdata.literals_func_a,"a",@progbits' in out
    assert "\t.weak __align8_literals_func_a" not in out
    first_aligned = '.section .f,"ax"\nf:\n\tla\t$2,.LC1\n.section .rdata\n.LC1:\n\t.align 3\n\t.double 2\n'
    assert "\t.weak __align8_literals_f\n\t.set __align8_literals_f, 0" in fsplit.fsplit(first_aligned, {})


def test_fsplit_spells_out_the_pad_of_a_block_the_image_holds_off_an_eight() -> None:
    source = '.section .f,"ax"\nf:\n\tjr\t$31\n.section .rdata\nbig:\n\t.word 1\n\t.align 3\n\t.word 2\n'
    out = fsplit.fsplit(source, {"big": 0})
    assert "\t.space 4" in out and ".align 3" not in out
    untouched = fsplit.fsplit(source, {})
    assert ".align 3" in untouched and ".space" not in untouched


def test_fsplit_splits_a_data_block_at_each_source_global() -> None:
    source = '.section .f,"ax"\nf:\n\tjr\t$31\n.data\nfirst:\n\t.word 1\nsecond:\n\t.word 2\n'
    out = fsplit.fsplit(source, {})
    assert '.section\t.data.first,"aw",@progbits\nfirst:' in out
    assert '.section\t.data.second,"aw",@progbits\nsecond:' in out
