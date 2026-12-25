"""The `build/<v>/blobs-decoded.json` read by the report: exact and estimated blob bytes, map blobs and overview."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest
from conftest import Tree, seed_n64_build, seed_n64_map
from test_n64 import run as run_n64

from cakeunbake.phase1.load import load_program
from cakeunbake.phase1.report import Decoded, Measured, measure, read_decoded, readme_block, svg, write_reports
from cakeunbake.plugins.n64 import plugin as n64
from cakeunbake.project import ProjectError, load

# The synthetic cartridge: header 0..0x1000, code 0x1000..0x1050, data 0x1050..0x10D0, then the blob tail.
HEAD, CODE_END, DATA_END, TAIL = 0x1000, 0x1050, 0x10D0, 0x200
ROM_END = DATA_END + TAIL


def entry(start: int, end: int, name: str = "", kind: str = "blob", exact: bool = True) -> dict[str, Any]:
    return {"start": start, "end": end, "name": name or f"blob_{start:08X}", "kind": kind, "exact": exact}


def measured(tree: Tree, blobs: Any = None, *, raw: str | None = None) -> tuple[Measured, Path]:
    assert run_n64(tree, "dig") == 0
    seed_n64_map(tree)
    seed_n64_build(tree)
    project = load(tree.root)
    version = project.versions[0]
    program = load_program(n64, version)
    program = dataclasses.replace(program, data=program.data + bytes(TAIL))
    path = project.build / version.name / "blobs-decoded.json"
    if raw is not None:
        path.write_text(raw, encoding="utf-8")
    elif blobs is not None:
        path.write_text(json.dumps(blobs), encoding="utf-8")
    return measure(project, n64, version, program), path


def counts(decoded: int, estimate: int = 0) -> dict[str, int]:
    return {"decoded": decoded, "estimate": estimate, "total": TAIL}


def test_absent_file_leaves_blobs_undecoded(n64_tree: Tree) -> None:
    m, path = measured(n64_tree)
    assert not path.exists()
    assert m.cart["blobs"] == counts(0)
    assert m.blobs == []
    assert m.spans["exact"] == []
    assert read_decoded(path, HEAD, ROM_END, []) == Decoded([], [])


@pytest.mark.parametrize(
    "makefile", ["blobs-decoded: $(VERSIONS:%=blobs-decoded-%)\n", "all:\n\ttrue\nblobs-decoded :: all\n"]
)
def test_makefile_target_requires_the_file(n64_tree: Tree, makefile: str) -> None:
    (n64_tree.root / "Makefile").write_text(makefile, encoding="utf-8")
    with pytest.raises(ProjectError, match=r"blobs-decoded\.json is not there"):
        measured(n64_tree)


@pytest.mark.parametrize(
    "makefile",
    [".PHONY: report blobs-decoded\n", "blobs-decoded := no\n", "# blobs-decoded: later\n", "blobs-decoded-us: x\n"],
)
def test_makefile_without_the_target_declares_nothing(n64_tree: Tree, makefile: str) -> None:
    (n64_tree.root / "Makefile").write_text(makefile, encoding="utf-8")
    assert not load(n64_tree.root).blobs_declared


def declare(tree: Tree, value: str) -> None:
    path = tree.root / "cakeunbake.toml"
    text = path.read_text(encoding="utf-8")
    line = f"blobs_decoded = {value}\n"
    with_key = text.replace("[report]\n", f"[report]\n{line}", 1)
    path.write_text(with_key if with_key != text else f"{text}\n[report]\n{line}", encoding="utf-8")


def test_report_key_requires_the_file_and_counts_it_when_there(n64_tree: Tree) -> None:
    declare(n64_tree, "true")
    with pytest.raises(ProjectError, match=r"declares blob decoding"):
        measured(n64_tree)
    m, _ = measured(n64_tree, [entry(DATA_END, DATA_END + 0x20)])
    assert m.cart["blobs"] == counts(0x20)


@pytest.mark.parametrize("value", ["false", "1", '"yes"'])
def test_report_key_takes_only_true(n64_tree: Tree, value: str) -> None:
    declare(n64_tree, value)
    with pytest.raises(ProjectError, match=r"blobs_decoded is true or left out"):
        load(n64_tree.root)


def test_report_command_writes_nothing_without_the_file(n64_tree: Tree) -> None:
    assert run_n64(n64_tree, "dig") == 0
    seed_n64_map(n64_tree)
    seed_n64_build(n64_tree)
    declare(n64_tree, "true")
    assert run_n64(n64_tree, "report") != 0
    assert not (n64_tree.root / "progress.json").exists()


def test_entries_become_named_blob_entries(n64_tree: Tree) -> None:
    m, _ = measured(n64_tree, [entry(0x10D0, 0x10F0), entry(0x1100, 0x1120)])
    assert m.cart["blobs"] == counts(0x40)
    assert m.blobs == [["blob_000010D0", 0x10D0, 0x20, "blob"], ["blob_00001100", 0x1100, 0x20, "blob"]]
    assert (0x10D0, 0x10F0) in m.spans["exact"]
    assert (0x1100, 0x1120) in m.spans["exact"]


def test_estimates_count_apart_and_shade_as_fuzzy(n64_tree: Tree) -> None:
    m, _ = measured(n64_tree, [entry(0x10D0, 0x10F0), entry(0x1100, 0x1180, exact=False)])
    assert m.cart["blobs"] == counts(0x20, 0x80)
    assert m.spans["exact"] == [(0x10D0, 0x10F0)]
    assert m.spans["fuzzy"] == [(0x1100, 0x1180)]
    assert [b[1] for b in m.blobs] == [0x10D0, 0x1100]


@pytest.mark.parametrize("flip", [False, True])
def test_an_exact_span_wins_over_an_estimate_in_any_order(n64_tree: Tree, flip: bool) -> None:
    rows = [entry(0x10D0, 0x1130, "guess", exact=False), entry(0x10F0, 0x1110, "proof")]
    m, _ = measured(n64_tree, rows[::-1] if flip else rows)
    assert m.cart["blobs"] == counts(0x20, 0x40)
    assert m.blobs == [
        ["guess", 0x10D0, 0x20, "blob"],
        ["proof", 0x10F0, 0x20, "blob"],
        ["guess", 0x1110, 0x20, "blob"],
    ]


def test_the_blobs_row_marks_the_estimate_with_a_tilde(n64_tree: Tree) -> None:
    m, _ = measured(n64_tree, [entry(DATA_END, DATA_END + 0x80), entry(DATA_END + 0x80, DATA_END + 0x100, exact=False)])
    block = readme_block(load(n64_tree.root), n64, [m.cart])
    assert "<code>blobs     [█████▒▒▒▒▒░░░░░░░░░░]  25.00% (~50.00%)  128 of 512</code>" in block


def test_named_objects_keep_name_and_kind(n64_tree: Tree) -> None:
    objects = [entry(0x1100, 0x1180, "textures", "asset"), entry(0x10D0, 0x1100, "music", "media")]
    m, _ = measured(n64_tree, objects)
    assert m.blobs == [["music", 0x10D0, 0x30, "media"], ["textures", 0x1100, 0x80, "asset"]]
    assert m.cart["blobs"]["decoded"] == 0xB0
    assert sum(b - a for a, b in m.spans["exact"]) == 0xB0


def test_overlapping_spans_merge_without_double_count(n64_tree: Tree) -> None:
    m, _ = measured(n64_tree, [entry(0x10D0, 0x1100), entry(0x10F0, 0x1130), entry(0x1130, 0x1140)])
    assert m.blobs == [
        ["blob_000010D0", 0x10D0, 0x30, "blob"],
        ["blob_000010F0", 0x1100, 0x30, "blob"],
        ["blob_00001130", 0x1130, 0x10, "blob"],
    ]
    assert m.cart["blobs"]["decoded"] == 0x70


def test_same_name_overlap_joins_into_one_entry(n64_tree: Tree) -> None:
    same = [entry(0x10D0, 0x1100, "pack", "asset"), entry(0x10F0, 0x1140, "pack", "asset")]
    m, _ = measured(n64_tree, same)
    assert m.blobs == [["pack", 0x10D0, 0x70, "asset"]]


def test_out_of_bounds_spans_clamp_to_head_and_rom_size(n64_tree: Tree) -> None:
    m, _ = measured(n64_tree, [entry(ROM_END - 0x10, ROM_END + 0x5000), entry(DATA_END - 0x10, DATA_END + 0x10)])
    assert m.blobs == [["blob_000010C0", DATA_END, 0x10, "blob"], ["blob_000012C0", ROM_END - 0x10, 0x10, "blob"]]
    assert m.cart["blobs"]["decoded"] == 0x20


def test_everything_out_of_bounds_decodes_nothing(n64_tree: Tree) -> None:
    m, _ = measured(n64_tree, [entry(ROM_END, ROM_END + 0x100), entry(0, 0), entry(0x9000, 0x9100)])
    assert m.blobs == []
    assert m.cart["blobs"]["decoded"] == 0
    assert m.spans["exact"] == []


def test_whole_image_never_exceeds_blobs_total(n64_tree: Tree) -> None:
    m, _ = measured(n64_tree, [entry(0, 10**9)])
    assert m.blobs == [["blob_00000000", DATA_END, TAIL, "blob"]]
    assert m.cart["blobs"]["decoded"] == m.cart["blobs"]["total"] == TAIL


def test_header_overlap_is_cut_away(n64_tree: Tree) -> None:
    m, _ = measured(n64_tree, [entry(0x0, 0x10D0 + 0x10)])
    assert m.blobs == [["blob_00000000", DATA_END, 0x10, "blob"]]
    assert all(a >= HEAD for a, _ in m.spans["exact"])


def test_code_overlap_is_cut_away(n64_tree: Tree) -> None:
    m, _ = measured(n64_tree, [entry(0x1040, 0x1060, "x", "asset")])
    assert m.blobs == []
    assert m.cart["blobs"]["decoded"] == 0


def test_data_overlap_is_cut_away_and_blob_tail_kept(n64_tree: Tree) -> None:
    m, _ = measured(n64_tree, [entry(0x1060, 0x10E0, "x", "asset")])
    assert m.blobs == [["x", DATA_END, 0x10, "asset"]]
    assert m.cart["blobs"]["decoded"] == 0x10


def test_span_across_code_and_data_keeps_only_blob_bytes(n64_tree: Tree) -> None:
    m, _ = measured(n64_tree, [entry(0x1020, DATA_END + 0x40)])
    assert m.blobs == [["blob_00001020", DATA_END, 0x40, "blob"]]
    for a, b in m.spans["exact"]:
        assert a >= DATA_END and b <= ROM_END


def test_decoded_spans_reach_overview_svg(n64_tree: Tree) -> None:
    plain, _ = measured(n64_tree)
    marked = dataclasses.replace(plain, spans={"exact": [(0, ROM_END)], "fuzzy": []})
    assert svg(ROM_END, plain.spans) != svg(ROM_END, marked.spans)
    decoded, _ = measured(n64_tree, [entry(DATA_END, ROM_END)])
    assert svg(ROM_END, decoded.spans) != svg(ROM_END, plain.spans)


def test_map_json_carries_blobs_and_empty_when_absent(n64_tree: Tree) -> None:
    m, _ = measured(n64_tree, [entry(0x10D0, 0x10F0, "tex", "asset")])
    project = load(n64_tree.root)
    write_reports(project, n64, [m])
    doc = json.loads((n64_tree.root / "docs" / "Artifacts" / "map-us.json").read_text())
    assert doc["blobs"] == [["tex", 0x10D0, 0x20, "asset"]]
    progress = json.loads((n64_tree.root / "progress.json").read_text())
    assert progress["carts"][0]["blobs"] == counts(0x20)

    empty = dataclasses.replace(m, blobs=[])
    write_reports(project, n64, [empty])
    assert json.loads((n64_tree.root / "docs" / "Artifacts" / "map-us.json").read_text())["blobs"] == []


GOOD = '"start": 1, "end": 2, "name": "n", "kind": "asset"'


@pytest.mark.parametrize(
    "raw",
    [
        "not json",
        '{"start": 1}',
        "[[1, 2]]",
        "[7]",
        "[{" + GOOD + "}]",
        "[{" + GOOD + ', "exact": 1}]',
        '[{"start": 1, "end": 2, "exact": true}]',
        '[{"start": "a", "end": 2, "name": "n", "kind": "asset", "exact": true}]',
        '[{"start": 1.5, "end": 2, "name": "n", "kind": "asset", "exact": true}]',
        '[{"start": true, "end": 2, "name": "n", "kind": "asset", "exact": true}]',
        '[{"start": 10, "end": 5, "name": "n", "kind": "asset", "exact": true}]',
        '[{"start": 1, "end": 2, "name": "", "kind": "asset", "exact": true}]',
        '[{"start": 1, "end": 2, "name": "n", "kind": 7, "exact": true}]',
    ],
)
def test_malformed_file_fails_fast(tmp_path: Path, raw: str) -> None:
    path = tmp_path / "blobs-decoded.json"
    path.write_text(raw, encoding="utf-8")
    with pytest.raises(ProjectError):
        read_decoded(path, HEAD, ROM_END, [])
