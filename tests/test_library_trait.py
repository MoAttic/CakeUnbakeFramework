"""The library trait of the check umbrella: a shared library is never held to the rules of a game port."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import Tree

from cakeunbake.cli import main
from cakeunbake.guard import umbrella, wiki

NOT_A_PORT = "a library repository, not a game port"
PORT_FAMILIES = ("release", "cache", "spec")
STATIC = "project(Widget VERSION 0.1.0 LANGUAGES C)\nadd_library(widget STATIC src/widget.c)\n"


def seed(root: Path, cmake: str, header: str | None = "include/widget/widget.h") -> Path:
    files = {"CMakeLists.txt": cmake, "src/widget.c": "int widget_count(void) { return 1; }\n"}
    if header:
        files[header] = "#pragma once\nint widget_count(void);\n"
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


@pytest.mark.parametrize(
    "cmake",
    [
        STATIC,
        "project(Widget)\nadd_library(widget_core STATIC a.c)\nadd_library(widget INTERFACE)\n",
        "project(widget C)\nadd_library(${PROJECT_NAME} src/widget.c)\n",
        'project(\n    "Widget"\n    LANGUAGES C)\nadd_library(\n    widget\n    SHARED src/widget.c)\n',
        STATIC + "add_executable(widget_pack tools/pack.c)\nadd_executable(test_widget tests/test_widget.c)\n",
        STATIC + "# add_executable(widget main.c)\n#[[\nadd_executable(widget main.c)\n]]\n",
    ],
    ids=["static", "interface", "project-name-variable", "split-lines", "tools-and-tests", "commented-executable"],
)
def test_a_library_named_after_its_project_with_public_headers_is_a_library(tmp_path: Path, cmake: str) -> None:
    assert umbrella.detect(seed(tmp_path, cmake)) == umbrella.Traits(decomp=False, port=False, library=True)


@pytest.mark.parametrize(
    "cmake",
    [
        "project(Widget)\nadd_library(widget_core STATIC a.c)\nadd_executable(widget_game main.c)\n",
        "project(Widget)\nif(ANDROID)\nadd_library(widget SHARED m.c)\nelse()\nadd_executable(widget m.c)\nendif()\n",
        "project(Widget)\nadd_library(widget STATIC IMPORTED)\n",
        "project(Widget)\nadd_library(widget MODULE plugin.c)\n",
        "project(Widget)\n# add_library(widget STATIC a.c)\n",
        "add_library(widget STATIC a.c)\n",
    ],
    ids=["other-names", "executable-of-that-name", "imported", "module", "commented-library", "no-project"],
)
def test_a_tree_that_does_not_ship_its_project_as_a_library_stays_a_port(tmp_path: Path, cmake: str) -> None:
    assert umbrella.detect(seed(tmp_path, cmake)) == umbrella.Traits(decomp=False, port=True, library=False)


@pytest.mark.parametrize("header", [None, "include/other/widget.h", "include/widget/notes.txt"])
def test_a_library_target_with_no_public_headers_stays_a_port(tmp_path: Path, header: str | None) -> None:
    assert umbrella.detect(seed(tmp_path, STATIC, header)) == umbrella.Traits(decomp=False, port=True, library=False)


def test_a_decomp_is_never_a_library(n64_tree: Tree) -> None:
    seed(n64_tree.root, STATIC)
    assert umbrella.detect(n64_tree.root) == umbrella.Traits(decomp=True, port=True, library=False)


def test_a_library_skips_the_game_port_families_with_the_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seed(tmp_path, STATIC)
    main(["--project", str(tmp_path), "check"])
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "check: decomp no, port no, library yes"
    for name in (*PORT_FAMILIES, "wiki.anatomy"):
        assert f"{name}: skipped, {NOT_A_PORT}" in out
    for rule in ("release.", "cache.", "spec.", "wiki.anatomy:"):
        assert not [line for line in out if f": {rule}" in line]


def test_a_library_still_runs_hygiene_quality_and_the_general_wiki_rules(tmp_path: Path) -> None:
    seed(tmp_path, STATIC)
    (tmp_path / "game.z64").write_bytes(b"x")
    (tmp_path / "tool.py").write_text("x = 1\n")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "bad-name.md").write_text("The page MUST load.\n")
    found = {o.name: {f.rule for f in o.findings} for o in umbrella.run(tmp_path)}
    assert {"hygiene.rom", "hygiene.stray-language"} <= found["hygiene"]
    assert {"quality.warnings", "quality.clang-tidy", "quality.sanitizers"} <= found["quality"]
    assert {"wiki.filename", "wiki.home", "wiki.meta", "wiki.sync"} <= found["wiki"]


def test_a_port_still_runs_every_game_port_family(tmp_path: Path) -> None:
    seed(tmp_path, "project(Widget)\nadd_executable(widget src/widget.c)\n")
    outcomes = {o.name: o for o in umbrella.run(tmp_path)}
    for name in (*PORT_FAMILIES, "quality", "wiki"):
        assert outcomes[name].skipped == "" and outcomes[name].findings
    assert "wiki.anatomy" not in outcomes
    assert "wiki.anatomy" in {f.rule for f in outcomes["wiki"].findings}


def test_the_wiki_guard_leaves_out_only_the_anatomy_pages(tmp_path: Path) -> None:
    seed(tmp_path, STATIC)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "loose.svg").write_text("<svg/>\n")
    whole = wiki.check(tmp_path)
    general = wiki.check(tmp_path, anatomy=False)
    assert [f for f in whole if f.rule != "wiki.anatomy"] == general
    assert len(whole) - len(general) == 2 and "wiki.artifacts" in {f.rule for f in general}
