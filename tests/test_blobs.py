"""Phase 0 blob coverage and Phase 1 program data coverage."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import N64_DATA_BASE, Tree, n64_rom
from test_guard import build_tree, run_cli, states_of

from cakeunbake.phase1.coverage import (
    Blob,
    blob_coverage,
    data_coverage,
    derive_blobs,
    external_spans,
    read_blobs,
    roundtrip,
    write_blobs,
)
from cakeunbake.phase1.load import load_program
from cakeunbake.phase1.model import Symbol, Unit
from cakeunbake.plugins.n64 import plugin as n64
from cakeunbake.project import load


def spans(*rows: tuple[str, int, int, str]) -> list[Blob]:
    return [Blob(*r) for r in rows]


def test_contiguous_named_spans_cover_the_image_in_any_order() -> None:
    blobs = spans(("b", 0x10, 0x30, "data"), ("a", 0, 0x10, "header"), ("c", 0x30, 0x40, "asset"))
    cov = blob_coverage(blobs, 0x40)
    assert cov.ok and cov.covered == 0x40 and cov.problems() == []
    assert blob_coverage(blobs, None).ok


@pytest.mark.parametrize(
    ("rows", "size", "text"),
    [
        ((("a", 0, 0x10, "x"), ("b", 0x20, 0x40, "x")), 0x40, "gap 0x00000010 to 0x00000020"),
        ((("a", 0x10, 0x40, "x"),), 0x40, "gap 0x00000000 to 0x00000010"),
        ((("a", 0, 0x30, "x"),), 0x40, "gap 0x00000030 to 0x00000040"),
        ((("a", 0, 0x30, "x"), ("b", 0x20, 0x40, "x")), 0x40, "b overlaps a"),
        ((("", 0, 0x40, "x"),), 0x40, "1 unnamed spans"),
        ((("a", 0, 0x20, "x"), ("b", 0x20, 0x20, "x"), ("c", 0x20, 0x40, "x")), 0x40, "1 empty spans"),
        ((("a", 0, 0x50, "x"),), 0x40, "16 bytes past the image"),
    ],
)
def test_each_defect_alone_breaks_coverage(rows: tuple[tuple[str, int, int, str], ...], size: int, text: str) -> None:
    cov = blob_coverage(spans(*rows), size)
    assert not cov.ok and text in cov.problems()


def test_an_unknown_size_still_finds_gaps_inside_the_spans() -> None:
    cov = blob_coverage(spans(("a", 0, 0x10, "x"), ("b", 0x20, 0x30, "x")), None)
    assert cov.gaps == ((0x10, 0x20),) and cov.size is None


def test_derived_spans_cover_the_synthetic_cartridge_and_hash_back(n64_tree: Tree) -> None:
    project = load(n64_tree.root)
    program = load_program(n64, project.versions[0])
    blobs = derive_blobs(program)
    assert blobs[0].name == "header" and blobs[0].start == 0
    cov = blob_coverage(blobs, len(program.data))
    assert cov.ok and cov.covered == len(program.data)
    assert n64.digest(roundtrip(program.data, blobs)) == n64.digest(program.data) == n64_tree.digest
    assert {b.kind for b in blobs} >= {"code", "data"}


def test_the_table_reads_back_what_was_written(tmp_path: Path) -> None:
    blobs = spans(("header", 0, 0x40, "header"), ("movie", 0x40, 0x1000, "media"))
    write_blobs(tmp_path, blobs)
    assert read_blobs(tmp_path) == blobs
    assert external_spans(blobs) == [(0x40, 0x1000)]


def seed_blobs(tree: Tree, mutate: object = None) -> list[Blob]:
    program = load_program(n64, load(tree.root).versions[0])
    blobs = derive_blobs(program)
    if callable(mutate):
        blobs = mutate(blobs)
    write_blobs(load(tree.root).version_dir("us"), blobs)
    return blobs


def test_phase_zero_closes_on_a_full_blob_table(n64_tree: Tree) -> None:
    build_tree(n64_tree)
    seed_blobs(n64_tree)
    got = states_of(n64_tree)[0]
    assert got.done
    assert f"1 blob tables map {len(n64_rom())} of {len(n64_rom())} bytes" in got.detail


def test_phase_zero_stays_open_on_a_gap_and_names_it(n64_tree: Tree) -> None:
    build_tree(n64_tree)
    seed_blobs(n64_tree, lambda blobs: blobs[:-1])
    got = states_of(n64_tree)
    assert not got[0].done and "us gap 0x" in got[0].detail
    assert not got[4].done
    assert run_cli(n64_tree, "phase", "--require", "0") == 1


def test_phase_zero_stays_open_when_the_spans_do_not_hash_back(n64_tree: Tree) -> None:
    build_tree(n64_tree)
    seed_blobs(n64_tree)
    toml = n64_tree.root / "cakeunbake.toml"
    toml.write_text(toml.read_text().replace(n64_tree.digest, "0" * len(n64_tree.digest)))
    got = states_of(n64_tree)[0]
    assert not got.done and "do not hash back to the hash of record" in got.detail


def test_a_tree_without_a_blob_table_keeps_its_phase_zero(n64_tree: Tree) -> None:
    build_tree(n64_tree)
    got = states_of(n64_tree)
    assert got[0].done and "blob tables" not in got[0].detail
    assert "data bytes mapped" not in got[1].detail


def test_a_receipt_with_no_verdict_keeps_phase_zero_open(n64_tree: Tree) -> None:
    build_tree(n64_tree)
    receipt = n64_tree.root / "build" / "us" / "verify.json"
    for text in ("not json", "[]", json.dumps({"match": "yes"}), json.dumps({})):
        receipt.write_text(text)
        got = states_of(n64_tree)[0]
        assert not got.done and "holds no match verdict" in got.detail


def test_a_differing_receipt_fails_phase_zero_only_with_a_blob_table(n64_tree: Tree) -> None:
    build_tree(n64_tree, verified=False)
    assert states_of(n64_tree)[0].done
    seed_blobs(n64_tree)
    got = states_of(n64_tree)[0]
    assert not got.done and "the verify receipt says the rebuild differs" in got.detail


def test_the_blobs_command_writes_then_checks(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_cli(n64_tree, "blobs") == 1
    capsys.readouterr()
    assert run_cli(n64_tree, "blobs", "--write") == 0
    out = capsys.readouterr().out
    assert f"blobs us: {len(n64_rom())} of {len(n64_rom())} bytes" in out
    assert run_cli(n64_tree, "blobs") == 0
    path = load(n64_tree.root).version_dir("us") / "blobs.tsv"
    path.write_text(path.read_text().splitlines()[0] + "\n")
    capsys.readouterr()
    assert run_cli(n64_tree, "blobs") == 1
    assert "gap 0x00000000" in capsys.readouterr().out


DATA_END = N64_DATA_BASE + len(n64_rom()) - 0x1050


def data_units() -> tuple[Unit, ...]:
    """Units for every non-code region of the synthetic cartridge, beside the 16 byte rodata unit build_tree writes."""
    return (
        Unit("data/header.s", "header", 0xB0000000, 0xB0000040, "data"),
        Unit("data/boot.s", "boot", 0xA4000040, 0xA4001000, "data"),
        Unit("data/rodata_rest.s", "rodata", N64_DATA_BASE + 0x10, DATA_END, "rodata"),
    )


def test_data_units_count_beside_code_and_close_at_full_data_coverage(n64_tree: Tree) -> None:
    build_tree(n64_tree, extra_units=data_units())
    seed_blobs(n64_tree)
    got = states_of(n64_tree)
    total = 0x40 + 0xFC0 + len(n64_rom()) - 0x1050
    assert got[1].done and got[4].done
    assert "4 data units, 0 unmapped, 0 data symbols with no unit, " in got[1].detail
    assert f"100.00% of {total} data bytes mapped" in got[1].detail


def test_partial_data_coverage_keeps_phase_one_open_with_a_blob_table(n64_tree: Tree) -> None:
    build_tree(n64_tree, extra_units=data_units()[:2])
    seed_blobs(n64_tree)
    got = states_of(n64_tree)
    total = 0x40 + 0xFC0 + len(n64_rom()) - 0x1050
    assert not got[1].done and f"of {total} data bytes mapped" in got[1].detail
    assert f"100.00% of {total} data bytes" not in got[1].detail
    assert got[0].done and not got[4].done


def test_a_tree_without_a_blob_table_is_not_held_to_data_bytes(n64_tree: Tree) -> None:
    build_tree(n64_tree)
    got = states_of(n64_tree)
    assert got[1].done and "1 data units, 0 unmapped, 0 data symbols with no unit" in got[1].detail


def test_an_unmapped_data_unit_keeps_phase_one_open(n64_tree: Tree) -> None:
    build_tree(n64_tree, extra_units=(Unit("unmapped/data_80000460.s", "rodata", 0x80000460, 0x80000480, "sdata"),))
    got = states_of(n64_tree)[1]
    assert not got.done and "2 data units, 1 unmapped" in got.detail


def test_asset_blobs_are_cut_out_of_the_data_total(n64_tree: Tree) -> None:
    build_tree(n64_tree, extra_units=data_units()[:2])

    def retype(blobs: list[Blob]) -> list[Blob]:
        last = blobs[-1]
        cut = last.start + 0x10
        return [*blobs[:-1], Blob(last.name, last.start, cut, last.kind), Blob("movies", cut, last.end, "asset")]

    seed_blobs(n64_tree, retype)
    got = states_of(n64_tree)
    total = 0x40 + 0xFC0 + 0x10
    assert got[0].done and got[1].done
    assert f"100.00% of {total} data bytes mapped" in got[1].detail


def test_data_symbols_need_a_mapped_unit() -> None:
    units = [Unit("main.c", ".text", 0, 0x10, "code"), Unit("data/data.s", ".data", 0x10, 0x20, "data")]
    placed = [Symbol("gA", 0x10, 4, "data", "data/data.s"), Symbol("gB", 0x4, 4, "data", "main.c")]
    assert data_coverage(units, placed, None, False).complete
    loose = [*placed, Symbol("gC", 0x14, 4, "data", "unmapped/x.s"), Symbol("gD", 0x18, 4, "data", "")]
    got = data_coverage(units, loose, None, False)
    assert got.unplaced_symbols == 2 and not got.complete and got.units == 1
    gone = data_coverage([Unit("unmapped/d.s", ".data", 0, 4, "bss")], [], None, False)
    assert gone.unmapped == 1 and not gone.complete
