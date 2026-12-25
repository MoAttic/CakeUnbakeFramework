"""The data file pass and the symbol list check."""

from __future__ import annotations

from pathlib import Path

import pytest
from n64_objects import SYMBOLS

from cakeunbake.plugin import PluginError
from cakeunbake_n64 import data, symbols


def test_fill_data_rewrites_a_data_file_as_its_image_slice(tmp_path: Path) -> None:
    splat = tmp_path / "splat.yaml"
    splat.write_text("segments:\n  - [0x0, data, a]\n  - [0x10, rodata, b]\n  - [0x20]\n")
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "a.s").write_text(
        '.include "macro.inc"\ndlabel first\n/* 0 00000000 */ .word 0\ndlabel second\n/* 8 00000008 */ .word 0\n'
    )
    rom = tmp_path / "rom.bin"
    rom.write_bytes(bytes(range(0x40)))
    assert data.fill_data(folder, rom, splat) == 1
    row = "    .byte " + ", ".join(f"0x{b:02X}" for b in range(8))
    tail = "    .byte " + ", ".join(f"0x{b:02X}" for b in range(8, 16))
    assert (folder / "a.s").read_text() == f'.include "macro.inc"\ndlabel first\n{row}\ndlabel second\n{tail}\n'


def test_splat_check_reports_a_symbol_that_starts_inside_another(tmp_path: Path) -> None:
    path = tmp_path / "symbol_addrs.txt"
    path.write_text(SYMBOLS)
    found = list(symbols.splat_check([path]))
    assert [(o.symbol.name, o.owner.name) for o in found] == [("inner", "big")]
    assert found[0].text() == f"{path}:2: inner at 0x80000110 is inside big at 0x80000100 in {path}:1"


def test_splat_check_keeps_different_address_mappings_apart(tmp_path: Path) -> None:
    path = tmp_path / "symbol_addrs.txt"
    path.write_text("a = 0x80000100; // size:0x20 rom:0x1000\nb = 0x80000110; // size:4 rom:0x9000\n")
    assert list(symbols.splat_check([path])) == []


def test_splat_check_refuses_a_line_it_cannot_read(tmp_path: Path) -> None:
    path = tmp_path / "symbol_addrs.txt"
    path.write_text("what is this\n")
    with pytest.raises(PluginError, match=r"symbol_addrs\.txt:1: invalid symbol definition"):
        list(symbols.splat_check([path]))
