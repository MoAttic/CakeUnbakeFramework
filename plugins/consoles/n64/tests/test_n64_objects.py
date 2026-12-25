"""The object passes on synthetic objects."""

from __future__ import annotations

import shutil
import struct
from pathlib import Path

import pytest
import synth
from n64_objects import A, obj, section_of, tool

from cakeunbake.binary.elf import Elf
from cakeunbake.plugin import PluginError
from cakeunbake_n64 import objects

FN = synth.Sym("fn", 0, 16, 1, 2, ".text")
EXT = synth.Sym("ext", 0, 0, 1, 0, "UND")


def test_unrelocate_zeroes_each_field_and_empties_the_relocation_sections() -> None:
    raw = obj(
        words=[0x0C000123, 0x3C020001, 0xDEADBEEF, 0],
        symbols=[FN, EXT],
        relocations=[synth.Rel(".text", 0, 4, "ext"), synth.Rel(".text", 4, 5, "ext"), synth.Rel(".text", 8, 2, "ext")],
    )
    out = objects.unrelocate(raw, "x.o")
    elf = Elf.parse(out)
    words = struct.unpack(">4I", elf.section_bytes(section_of(out, ".text")))
    assert words == (0x0C000000, 0x3C020000, 0, 0)
    assert elf.relocations(section_of(out, ".text")) == []


def test_unrelocate_refuses_an_unknown_relocation_and_a_foreign_file() -> None:
    raw = obj(symbols=[FN, EXT], relocations=[synth.Rel(".text", 0, 3, "ext")])
    with pytest.raises(PluginError, match="relocation type 3"):
        objects.unrelocate(raw, "x.o")
    with pytest.raises(PluginError, match="not a 32-bit big-endian ELF"):
        objects.unrelocate(b"not an object at all" * 5, "x.o")


def test_unrelocate_stops_loading_read_only_data() -> None:
    raw = obj(extra=[synth.Sec(".rodata", flags=A, data=bytes(8))])
    assert section_of(raw, ".rodata").loaded
    assert not section_of(objects.unrelocate(raw, "x.o"), ".rodata").loaded


def test_textcut_moves_the_tail_and_its_symbols_to_a_new_section() -> None:
    raw = obj(
        32,
        name=".text.foo",
        symbols=[synth.Sym("fn_a", 0, 16, 1, 2, ".text.foo"), synth.Sym("fn_b", 20, 12, 1, 2, ".text.foo")],
    )
    out = objects.textcut(raw, "x.o", ["foo:16:bar"])
    elf = Elf.parse(out)
    assert section_of(out, ".text.foo").size == 16 and section_of(out, ".text.bar").size == 16
    found = {s.name: s for s in elf.symbols()}
    assert (found["fn_a"].section, found["fn_a"].value) == (".text.foo", 0)
    assert (found["fn_b"].section, found["fn_b"].value) == (".text.bar", 4)
    assert elf.section_bytes(section_of(out, ".text.bar")) == elf.section_bytes(section_of(raw, ".text.foo"))[16:]


def test_textcut_refuses_what_it_cannot_cut() -> None:
    raw = obj(32, name=".text.foo")
    with pytest.raises(PluginError, match=r"no section \.text\.nope"):
        objects.textcut(raw, "x.o", ["nope:8:x"])
    with pytest.raises(PluginError, match="not more than the cut"):
        objects.textcut(raw, "x.o", ["foo:32:x"])
    held = obj(
        32,
        name=".text.foo",
        symbols=[synth.Sym("fn", 0, 32, 1, 2, ".text.foo"), EXT],
        relocations=[synth.Rel(".text.foo", 0, 4, "ext")],
    )
    with pytest.raises(PluginError, match="still has relocations"):
        objects.textcut(held, "x.o", ["foo:8:x"])


def test_trim_text_cuts_only_zero_tails() -> None:
    zero_tail = obj(16, words=[1, 2, 0, 0])
    assert section_of(objects.trim_text(zero_tail, "x.o", 8), ".text").size == 8
    assert section_of(objects.trim_text(zero_tail, "x.o", 16), ".text").size == 16
    full = obj(16, words=[1, 2, 3, 4])
    assert objects.trim_text(full, "x.o", 8) == full


def pick(tmp_path: Path, draft: bytes, matching: bytes, ld: str = "unused") -> tuple[str, Path]:
    (tmp_path / "raw.o").write_bytes(draft)
    (tmp_path / "match.o").write_bytes(matching)
    out = tmp_path / "pick.o"
    verdict = objects.nm_pick(str(tmp_path / "raw.o"), str(tmp_path / "match.o"), str(out), ld)
    assert (tmp_path / "pick.o.pick").read_text() == verdict + "\n"
    return verdict, out


def short() -> bytes:
    return obj(8, symbols=[synth.Sym("fn", 0, 8, 1, 2, ".text")])


def test_nm_pick_takes_a_draft_of_the_same_shape(tmp_path: Path) -> None:
    matching = obj(words=[1, 2, 3, 4])
    verdict, out = pick(tmp_path, obj(words=[5, 6, 7, 8]), matching)
    assert verdict.startswith("draft ") and out.read_bytes() == obj(words=[5, 6, 7, 8])
    verdict, out = pick(tmp_path, matching, matching)
    assert verdict.startswith("same ") and out.read_bytes() == matching


def test_nm_pick_leaves_out_a_draft_that_grows_or_names_a_new_symbol(tmp_path: Path) -> None:
    matching = obj(16)
    verdict, out = pick(tmp_path, obj(32), matching)
    assert verdict.startswith("left-out .text:16->32") and out.read_bytes() == matching
    stranger = obj(
        16, symbols=[FN, synth.Sym("extra", 0, 0, 1, 0, "UND")], relocations=[synth.Rel(".text", 0, 4, "extra")]
    )
    verdict, out = pick(tmp_path, stranger, matching)
    assert verdict.startswith("left-out undefined extra") and out.read_bytes() == matching


def test_nm_pick_pads_a_shorter_draft_through_the_linker(tmp_path: Path) -> None:
    ld = tool(
        tmp_path / "ld", "import shutil, sys\nshutil.copyfile(sys.argv[-1], sys.argv[sys.argv.index('-o') + 1])\n"
    )
    verdict, out = pick(tmp_path, short(), obj(16), ld)
    assert verdict.startswith("draft-padded 8 bytes, ") and out.exists()


@pytest.mark.skipif(shutil.which("mips-linux-gnu-ld") is None, reason="needs the MIPS GNU linker")
def test_nm_pick_pads_a_shorter_draft_with_the_real_linker(tmp_path: Path) -> None:
    verdict, out = pick(tmp_path, short(), obj(16), "mips-linux-gnu-ld")
    assert verdict.startswith("draft-padded 8 bytes, ")
    assert section_of(out.read_bytes(), ".text").size == 16
