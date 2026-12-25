"""A tree that keeps its own map columns, its own report reader and its own build: what the framework holds to.

- A map that lacks a column the framework reads is refused by name, never a traceback.
- A recipe rewrite keeps every extra column of the maps in the file's own order.
- progress.json and docs/map-<v>.json pass the checks the site's reader makes.
- `[guard.budget]` holds a rule name as it holds a placeholder prefix.
- `[proof] command` runs the tree's own build for the rename proof.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import Tree, seed_n64_build, seed_n64_map, seed_proof, seed_ps2_build, seed_ps2_map
from test_guard import write
from test_n64 import PLAYER_C, PLAYER_H
from test_n64 import run as run_n64
from test_ps2 import MAIN_C, MAIN_H

from cakeunbake import tsv
from cakeunbake.guard.lint import budget_table, lint
from cakeunbake.phase1.model import read_symbols, read_units
from cakeunbake.plugins.n64 import plugin as n64
from cakeunbake.project import ProjectError, load
from cakeunbake.recipe.run import apply_all, renameproof
from cakeunbake.recipe.steps import Step, append


def mapped(tree: Tree) -> None:
    assert run_n64(tree, "dig") == 0
    seed_n64_map(tree)


def rewrite_columns(path: Path, columns: list[str], fill: dict[str, Any]) -> None:
    """The table with its columns put in this order, each new column filled from `fill` by the row."""
    rows = tsv.read(path)
    tsv.write(path, columns, [{**r, **{k: f(r) for k, f in fill.items()}} for r in rows])


# A foreign map is refused by name.


def test_a_map_without_region_or_kind_is_refused_by_name(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    mapped(n64_tree)
    root = n64_tree.root
    units = root / "versions" / "us" / "units.tsv"
    rows = tsv.read(units)
    tsv.write(units, ["path", "section", "start", "end"], [{**r, "section": r["region"]} for r in rows])
    with pytest.raises(ProjectError, match=r"units\.tsv: missing columns region, kind\. .*holds path, section"):
        read_units(root / "versions" / "us")
    capsys.readouterr()
    assert run_n64(n64_tree, "phase") == 1
    assert run_n64(n64_tree, "recipe", "status") == 0
    append(root / "recipes" / "main.toml", Step("move", {"from": "a.c", "to": "b.c"}))
    assert run_n64(n64_tree, "recipe", "status") == 1
    assert run_n64(n64_tree, "recipe", "apply") == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err and "KeyError" not in err
    assert err.count("missing columns region, kind") == 3
    assert str(units) in err


def test_a_symbols_table_without_unit_is_refused_by_name(n64_tree: Tree) -> None:
    mapped(n64_tree)
    folder = n64_tree.root / "versions" / "us"
    rewrite_columns(folder / "symbols.tsv", ["name", "address", "size", "kind"], {})
    with pytest.raises(ProjectError, match=r"symbols\.tsv: missing columns unit\."):
        read_symbols(folder)


# A recipe rewrite keeps extra columns.

UNIT_ORDER = ["path", "object", "binary_name", "region", "start", "end", "kind"]
SYMBOL_ORDER = ["name", "address", "size", "kind", "unit", "binding"]


def test_recipe_steps_keep_every_extra_column(n64_tree: Tree) -> None:
    mapped(n64_tree)
    root = n64_tree.root
    folder = root / "versions" / "us"
    rewrite_columns(folder / "units.tsv", UNIT_ORDER, {"object": lambda r: "0", "binary_name": lambda r: r["path"]})
    rewrite_columns(folder / "symbols.tsv", SYMBOL_ORDER, {"binding": lambda r: "global"})
    project = load(root)
    first = read_units(folder)[0]
    assert dict(first.extra) == {"object": "0", "binary_name": first.path}
    recipe = root / "recipes" / "main.toml"
    append(recipe, Step("name", {"from": "func_80000420", "to": "PlayerHelper"}))
    append(recipe, Step("move", {"from": first.path, "to": "game/player.c"}))
    append(recipe, Step("split", {"unit": "game/player.c", "at": 0x80000420, "to": "game/helper.c"}))
    assert apply_all(project, recipe)[-1] == "recipe main.toml: 3 steps applied"

    assert tsv.columns(folder / "units.tsv") == UNIT_ORDER
    assert tsv.columns(folder / "symbols.tsv") == SYMBOL_ORDER
    units = {u["path"]: u for u in tsv.read(folder / "units.tsv")}
    assert units["game/player.c"]["binary_name"] == first.path and units["game/player.c"]["object"] == "0"
    assert units["game/helper.c"]["binary_name"] == first.path and units["game/helper.c"]["start"] == "0x80000420"
    symbols = {s["name"]: s for s in tsv.read(folder / "symbols.tsv")}
    assert symbols["PlayerHelper"]["unit"] == "game/helper.c" and symbols["PlayerHelper"]["binding"] == "global"
    assert all(s["binding"] == "global" for s in symbols.values())


def test_a_rewrite_with_no_file_writes_the_framework_columns_then_the_extras(tmp_path: Path) -> None:
    from cakeunbake.phase1.model import Unit, write_units

    write_units(tmp_path, [Unit("a.c", "main", 0x10, 0x20, "code", (("object", "3"),))])
    assert tsv.columns(tmp_path / "units.tsv") == ["path", "region", "start", "end", "kind", "object"]
    assert read_units(tmp_path) == [Unit("a.c", "main", 0x10, 0x20, "code", (("object", "3"),))]


# The report the site reads.


def site_progress(progress: dict[str, Any]) -> None:
    """The checks the site's progress reader makes: schema 2 carts whose parts fit in the image."""
    assert progress["schema"] == 2 and isinstance(progress["carts"], list)
    for cart in progress["carts"]:
        for part in ("code", "data", "functions"):
            assert isinstance(cart[part]["matched"], int) and isinstance(cart[part]["total"], int)
            assert 0 <= cart[part]["matched"] <= cart[part]["total"]
        blobs, header = cart["blobs"], cart["header"]
        assert 0 <= blobs["decoded"] <= blobs["decoded"] + blobs["estimate"] <= blobs["total"]
        assert cart.get("kind") in (None, "disc")
        if cart.get("kind") == "disc":
            assert header["kind"] == "elf"
            for field in ("name", "game_id", "country", "release"):
                assert isinstance(header[field], str), field
            for field in ("bytes", "entry_point", "sections", "segments"):
                assert isinstance(header[field], int) and header[field] >= 0, field
        else:
            for field in ("release", "page_size", "pulse_width", "latency"):
                assert isinstance(header["pi"][field], int), field
            for field in ("clock_rate", "entry_point", "crc1", "crc2", "version", "bytes"):
                assert isinstance(header[field], int) and 0 <= header[field] <= 0xFFFFFFFF, field
            for field in ("release", "name", "game_id", "country"):
                assert isinstance(header[field], str), field
        rom_data = cart["data"]["total"] - cart["data"]["packed"]["total"]
        rom_code = cart["code"]["total"] - cart["code"]["packed"]["total"]
        whole = rom_code + rom_data + cart["packed_rom"]["total"] + blobs["total"] + header["bytes"]
        assert whole <= cart["rom_size"]


def site_map(doc: dict[str, Any]) -> None:
    """The checks the site's map reader makes: schema 1, functions, blobs and spans inside the image."""
    assert doc["schema"] == 1
    size = doc["rom_size"]
    assert size > 0 and isinstance(doc["fns"], list) and isinstance(doc["blobs"], list)
    for name, rom, length, percent, path, line in doc["fns"]:
        assert isinstance(name, str) and isinstance(percent, float) and 0 <= percent <= 100
        assert rom >= 0 and length >= 0 and rom + length <= size
        assert path is not None or line is None
        assert line is None or (isinstance(line, int) and line > 0)
    for kind in ("data", "platform"):
        for start, end in doc["spans"][kind]:
            assert 0 <= start <= end <= size


def test_the_n64_report_passes_the_site_reader(n64_tree: Tree) -> None:
    mapped(n64_tree)
    root = n64_tree.root
    write(root, "src/game/player.c", PLAYER_C)
    write(root, "include/game/player.h", PLAYER_H)
    seed_n64_build(n64_tree)
    for step in ("verify", "report"):
        assert run_n64(n64_tree, step) == 0, step
    progress = json.loads((root / "progress.json").read_text())
    site_progress(progress)
    cart = progress["carts"][0]
    assert "kind" not in cart and cart["id"] == "NSYE"
    assert cart["header"]["name"] == "SYNTHETIC TEST" and cart["header"]["country"] == "North America"
    assert cart["header"]["pi"] == {"release": 3, "page_size": 7, "pulse_width": 0x12, "latency": 0x40}
    assert cart["header"]["bytes"] == 0x1000 and cart["header"]["crc1"] == 0x12345678
    code = cart["code"]
    assert code["total"] == 0x50 and code["matched"] == code["exact"] + code["fuzzy"]
    assert cart["blobs"]["total"] == cart["rom_size"] - 0x1000 - 0x50 - cart["data"]["total"]
    doc = json.loads((root / "docs" / "Artifacts" / "map-us.json").read_text())
    site_map(doc)
    assert doc["spans"]["platform"] == [[0, 0x1000]]
    assert doc["spans"]["data"][0][0] == 0x1050


def test_the_ps2_report_passes_the_site_reader(ps2_tree: Tree) -> None:
    root = ps2_tree.root
    assert run_n64(ps2_tree, "dig") == 0
    seed_ps2_map(ps2_tree)
    seed_ps2_build(ps2_tree)
    write(root, "src/main.c", MAIN_C)
    write(root, "include/main.h", MAIN_H)
    for step in ("verify", "report"):
        assert run_n64(ps2_tree, step) == 0, step
    progress = json.loads((root / "progress.json").read_text())
    site_progress(progress)
    cart = progress["carts"][0]
    assert cart["kind"] == "disc" and cart["id"] == "SLUS-00001"
    header = cart["header"]
    assert (header["name"], header["country"], header["release"]) == ("Synthetic2", "North America", "1.00")
    assert header["bytes"] == 52 + 32 * header["segments"]
    assert cart["data"]["exact"] == 8 and cart["functions"]["matched"] == 2
    site_map(json.loads((root / "docs" / "Artifacts" / "map-us.json").read_text()))


def test_the_ps2_report_refuses_a_version_without_country(ps2_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    root = ps2_tree.root
    toml = root / "cakeunbake.toml"
    toml.write_text(toml.read_text().replace('country = "North America"\n', ""))
    assert run_n64(ps2_tree, "dig") == 0
    seed_ps2_map(ps2_tree)
    seed_ps2_build(ps2_tree)
    capsys.readouterr()
    assert run_n64(ps2_tree, "report") == 1
    assert "version us: country is required; set country in its [[version]] table" in capsys.readouterr().err


def test_a_tree_with_its_own_build_feeds_the_report(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    mapped(n64_tree)
    root = n64_tree.root
    build = root / "build" / "us"
    build.mkdir(parents=True)
    tsv.write(build / "functions.tsv", ["name", "address", "size", "state", "score", "source"], [])
    capsys.readouterr()
    assert run_n64(n64_tree, "report") == 1
    assert "functions.tsv: missing columns unit." in capsys.readouterr().err
    rows = [("PlayerUpdate", "0x80000400", 32, "game/player.c", "exact", "1.000", "src/game/player.c")]
    tsv.write(build / "functions.tsv", ["name", "address", "size", "unit", "state", "score", "source"], rows)
    assert run_n64(n64_tree, "report") == 1
    assert "data-exact.json is not there" in capsys.readouterr().err
    (build / "data-exact.json").write_text("[]\n")
    assert run_n64(n64_tree, "report") == 0
    cart = json.loads((root / "progress.json").read_text())["carts"][0]
    assert cart["functions"] == {"matched": 1, "exact": 1, "fuzzy": 0, "total": 1}
    assert cart["hash"]["match"] is False


# Rule budgets.

TANGLED_C = (
    "extern int gScore;\n"
    "extern int gLives;\n"
    'void TickOne(void) { __asm__("nop"); }\n'
    'void TickTwo(void) { __asm__("nop"); }\n'
    '#include "tick.h"\n'
)


def budgets(root: Path, lines: str) -> None:
    with open(root / "cakeunbake.toml", "a") as handle:
        handle.write("\n[guard.budget]\n" + lines)


def test_a_rule_budget_holds_its_findings(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    root = n64_tree.root
    write(root, "src/game/tick.c", TANGLED_C)
    budgets(root, '"header.unit-extern" = 2\n')
    report = lint(load(root), n64)
    assert [f.rule for f in report.errors] == ["cheat.inline-asm"] * 2
    assert sorted(f.rule for f in report.findings) == ["cheat.inline-asm"] * 2 + ["header.unit-extern"] * 2
    assert "2 errors, 2 under budget" in report.lines()[-1]
    assert run_n64(n64_tree, "lint") == 1
    capsys.readouterr()
    assert run_n64(n64_tree, "phase") == 1
    out = capsys.readouterr().out
    assert "structure.layout: the versions folder is missing" in out
    assert "2 lint errors and 2 findings under budget" in out
    assert "phase 2 recreate: open" in out and "2 cheats" in out


def test_a_rule_over_its_budget_fails_every_finding(n64_tree: Tree) -> None:
    root = n64_tree.root
    write(root, "src/game/tick.c", TANGLED_C)
    budgets(root, '"header.unit-extern" = 1\n')
    report = lint(load(root), n64)
    assert sorted(f.rule for f in report.errors) == [
        "budget.header.unit-extern",
        "cheat.inline-asm",
        "cheat.inline-asm",
        "header.unit-extern",
        "header.unit-extern",
    ]
    assert run_n64(n64_tree, "lint") == 1


def test_an_unknown_budget_key_is_refused_by_name() -> None:
    assert budget_table({"func_": 3, "naming": {"function": 2}, "header.owner": 0}) == {
        "func_": 3,
        "naming.function": 2,
        "header.owner": 0,
    }
    with pytest.raises(ProjectError, match=r"guard\.budget keys cheat\.inline_asm, nope are not known"):
        budget_table({"cheat": {"inline_asm": 1}, "nope": 2})
    with pytest.raises(ProjectError, match=r"guard\.budget header\.owner must be a count"):
        budget_table({"header.owner": -1})
    with pytest.raises(ProjectError, match=r"guard\.budget func_ must be a count"):
        budget_table({"func_": True})


# The rename proof through a tree's own build.


def own_build(root: Path, script: str) -> None:
    write(root, "tools/own_build.py", script)
    with open(root / "cakeunbake.toml", "a") as handle:
        handle.write(f'\n[proof]\ncommand = ["{sys.executable}", "tools/own_build.py"]\n')


def test_renameproof_runs_the_tree_own_build(n64_tree: Tree) -> None:
    mapped(n64_tree)
    root = n64_tree.root
    seed_proof(n64_tree)
    project = load(root)
    assert project.proof == (sys.executable, "tools/own_build.py", str(n64_tree.dump), "us.z64")
    append(root / "recipes" / "main.toml", Step("name", {"from": "func_80000420", "to": "PlayerHelper"}))
    lines = renameproof(project, n64, root / "recipes" / "main.toml")
    assert lines[-1].startswith("renameproof us: ") and "unchanged" in lines[-1]
    assert (root / "build" / "own-build.log").read_text() == "built\nbuilt\n"
    assert any(s["name"] == "PlayerHelper" for s in tsv.read(root / "versions" / "us" / "symbols.tsv"))


def test_renameproof_refuses_an_own_build_that_writes_no_image(n64_tree: Tree) -> None:
    mapped(n64_tree)
    root = n64_tree.root
    seed_n64_build(n64_tree)
    assert (root / "build" / "us" / "us.z64").is_file()
    own_build(root, "print('nothing built')\n")
    append(root / "recipes" / "main.toml", Step("name", {"from": "func_80000420", "to": "PlayerHelper"}))
    symbols_before = (root / "versions" / "us" / "symbols.tsv").read_text()
    with pytest.raises(ProjectError, match=r"us\.z64 is not there after .*own_build\.py: the proof command writes it"):
        renameproof(load(root), n64, root / "recipes" / "main.toml")
    assert (root / "versions" / "us" / "symbols.tsv").read_text() == symbols_before


# Phase 0, before any build table.


def test_a_phase_zero_tree_reports_without_build_tables(n64_tree: Tree) -> None:
    root = n64_tree.root
    toml = root / "cakeunbake.toml"
    toml.write_text(toml.read_text() + "\n[guard]\nphase = 0\n")
    assert run_n64(n64_tree, "report") == 0
    cart = json.loads((root / "progress.json").read_text())["carts"][0]
    assert cart["functions"] == {"matched": 0, "exact": 0, "fuzzy": 0, "total": 0}
    assert cart["data"]["exact"] == 0 and cart["units"] == {"total": 0, "unmapped": 0}
    assert cart["code"]["total"] == 0x50


@pytest.mark.parametrize("claim", ["", "\n[guard]\nphase = 1\n"])
def test_a_tree_past_phase_zero_needs_its_build_tables(
    n64_tree: Tree, claim: str, capsys: pytest.CaptureFixture[str]
) -> None:
    toml = n64_tree.root / "cakeunbake.toml"
    toml.write_text(toml.read_text() + claim)
    assert run_n64(n64_tree, "report") == 1
    assert "functions.tsv is not there" in capsys.readouterr().err
