"""Tests for objdiff report.proto v2 JSON output."""

from __future__ import annotations

import json

from conftest import Tree, seed_n64_build, seed_n64_map

from cakeunbake.cli import main
from cakeunbake.phase1.report import UnitFunction, build_objdiff_report


def test_build_objdiff_report_schema_v2() -> None:
    report = build_objdiff_report(
        ["game/player.c", "lib/ultra/os.c"],
        [
            UnitFunction("PlayerUpdate", 0x80000400, 32, "game/player.c", "exact", 1.0, "src/game/player.c"),
            UnitFunction("PlayerHelper", 0x80000420, 16, "game/player.c", "fuzzy", 0.75, "src/game/player.c"),
            UnitFunction("osInitialize", 0x80000440, 16, "lib/ultra/os.c", "exact", 1.0, "src/lib/ultra/os.c"),
        ],
        total_data=64,
        matched_data=16,
    )
    assert report["version"] == 2
    m = report["measures"]
    assert m["total_code"] == "64"
    assert m["matched_code"] == "48"
    assert m["matched_code_percent"] == 75.0
    assert m["total_data"] == "64"
    assert m["matched_data"] == "16"
    assert m["matched_data_percent"] == 25.0
    assert m["total_functions"] == 3
    assert m["matched_functions"] == 2
    assert m["total_units"] == 2
    assert m["complete_units"] == 1
    assert m["complete_code"] == "16"
    assert m["fuzzy_match_percent"] == 93.75

    by_unit = {u["name"]: u for u in report["units"]}
    assert by_unit["game/player.c"]["metadata"]["complete"] is False
    assert by_unit["game/player.c"]["metadata"]["progress_categories"] == ["game"]
    assert by_unit["lib/ultra/os.c"]["metadata"]["complete"] is True
    assert by_unit["lib/ultra/os.c"]["metadata"]["progress_categories"] == ["sdk"]
    assert by_unit["game/player.c"]["functions"][0]["metadata"]["virtual_address"] == str(0x80000400)
    assert by_unit["game/player.c"]["functions"][1]["fuzzy_match_percent"] == 75.0

    by_cat = {c["id"]: c for c in report["categories"]}
    assert by_cat["game"]["measures"]["total_functions"] == 2
    assert by_cat["sdk"]["measures"]["complete_units"] == 1


def test_report_command_writes_objdiff_file(n64_tree: Tree) -> None:
    root = n64_tree.root
    seed_n64_map(n64_tree)
    seed_n64_build(n64_tree)
    for step in ("verify", "report"):
        assert main(["--project", str(root), step]) == 0
    path = root / "docs" / "Artifacts" / "report-us.json"
    assert path.is_file()
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert doc["version"] == 2
    assert doc["measures"]["total_functions"] == 4
    assert doc["measures"]["matched_functions"] == 0
    assert len(doc["units"]) == 1
    assert len(doc["units"][0]["functions"]) == 4
