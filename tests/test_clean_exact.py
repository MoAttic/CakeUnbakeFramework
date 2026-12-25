"""Clean code folded into exact versus fuzzy grading: dirty byte exact functions count fuzzy, clean ones stay exact."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import N64_UNMATCHED, Row, Tree, seed_n64_build, seed_n64_map
from test_n64 import run

from cakeunbake.guard.cheats import (
    TaintCache,
    clean_taints,
    header_pad_hits,
    pad_struct_hits,
    placeholder_field_hits,
    view_struct_hits,
)
from cakeunbake.guard.lint import RULES, budget_table, lint
from cakeunbake.guard.phase import RECREATE_RULES, phases
from cakeunbake.phase1.grade import grade
from cakeunbake.plugins.n64 import plugin as n64
from cakeunbake.project import ProjectError, load

SOURCE = "src/game/player.c"
HEADER = "include/game/player.h"

CLEAN_H = """#ifndef GAME_PLAYER_H
#define GAME_PLAYER_H

typedef struct Player {
    f32 speed;
    s32 health;
} Player;

void PlayerUpdate(Player *player);

#endif
"""

CLEAN_C = """#include "game/player.h"

/**
 * Updates the player once per frame.
 * @param player the player to update
 */
void PlayerUpdate(Player *player) {
    player->health = 3;
}
"""

VIEW_H = """#ifndef GAME_PLAYER_H
#define GAME_PLAYER_H

typedef struct PlayerView {
    u8 *base;
    s32 offset;
} PlayerView;

void PlayerUpdate(PlayerView *player);

#endif
"""

VIEW_C = CLEAN_C.replace("Player *player", "PlayerView *player").replace("player->health = 3;", "player->offset = 3;")

PAD_H = CLEAN_H.replace("    f32 speed;\n", "    f32 speed;\n    u8 pad_0004[0x20];\n")
SIZEOF_PAD_H = CLEAN_H.replace("    f32 speed;\n", "    f32 speed;\n    u8 fill[0x40 - sizeof(f32)];\n")
VALUE_H = CLEAN_H.replace("s32 health;", "s32 value0;")
VALUE_C = CLEAN_C.replace("player->health", "player->value0")
RESERVED_ARRAY_H = CLEAN_H.replace("    f32 speed;\n", "    f32 speed;\n    u8 reserved[0x20];\n")
RESERVED_HEX_ARRAY_H = CLEAN_H.replace("    f32 speed;\n", "    f32 speed;\n    u8 reserved_0004[0x20];\n")
RESERVED_FIELD_H = CLEAN_H.replace("s32 health;", "s32 reservedF8;")
RESERVED_FIELD_C = CLEAN_C.replace("player->health", "player->reservedF8")
RESERVED_INLINE_C = CLEAN_C.replace(
    "    player->health = 3;\n",
    "    struct {\n        u8 reserved[8];\n        s32 x;\n    } local;\n    player->health = 3;\n",
)
CHEAT_C = CLEAN_C.replace("player->health = 3;", "*(s32 *)((u8 *)player + 0x10) = 3;")
MACHINE_C = CLEAN_C.replace("player->health = 3;", "s32 uVar1 = 3;\n    player->health = uVar1;")
TEMP_C = CLEAN_C.replace("player->health = 3;", "s32 temp_v0 = 3;\n    player->health = temp_v0;")

DIRTY = {
    "view-struct": (VIEW_H, VIEW_C, "structure.view-struct"),
    "header-pad-struct": (PAD_H, CLEAN_C, "structure.header-pad-struct"),
    "sizeof-pad": (SIZEOF_PAD_H, CLEAN_C, "structure.header-pad-struct"),
    "value0-field": (VALUE_H, VALUE_C, "naming.placeholder-field"),
    "reserved-array": (RESERVED_ARRAY_H, CLEAN_C, "structure.header-pad-struct"),
    "reserved-hex-array": (RESERVED_HEX_ARRAY_H, CLEAN_C, "structure.header-pad-struct"),
    "reserved-field": (RESERVED_FIELD_H, RESERVED_FIELD_C, "naming.placeholder-field"),
    "reserved-inline-struct": (CLEAN_H, RESERVED_INLINE_C, "style.local-pad-struct"),
    "cheat-cast": (CLEAN_H, CHEAT_C, "cheat.pointer-offset"),
    "machine-name": (CLEAN_H, MACHINE_C, "style.machine-name"),
    "decompiler-temp": (CLEAN_H, TEMP_C, "style.decompiler-temp"),
}

ROWS: list[Row] = [("PlayerUpdate", 0x80000400, 32, "game/player.c", "exact", 1.0, SOURCE), *N64_UNMATCHED[1:]]


def build(tree: Tree, header: str, source: str) -> None:
    root = tree.root
    (root / "src" / "game").mkdir(parents=True, exist_ok=True)
    (root / "include" / "game").mkdir(parents=True, exist_ok=True)
    (root / SOURCE).write_text(source)
    (root / HEADER).write_text(header)


def graded(tree: Tree) -> tuple[dict[str, int], float]:
    assert run(tree, "report") == 0
    progress = json.loads((tree.root / "progress.json").read_text())
    functions = progress["carts"][0]["functions"]
    doc = json.loads((tree.root / "docs" / "Artifacts" / "map-us.json").read_text())
    return functions, doc["fns"][0][3]


@pytest.fixture
def graded_tree(n64_tree: Tree) -> Tree:
    assert run(n64_tree, "dig") == 0
    seed_n64_map(n64_tree)
    seed_n64_build(n64_tree, ROWS)
    return n64_tree


def test_clean_byte_exact_function_stays_exact(graded_tree: Tree) -> None:
    build(graded_tree, CLEAN_H, CLEAN_C)
    assert clean_taints(graded_tree.root, SOURCE) == {}
    functions, percent = graded(graded_tree)
    assert functions["exact"] == 1 and functions["fuzzy"] == 0
    assert percent == 100.0


@pytest.mark.parametrize("case", sorted(DIRTY))
def test_dirty_byte_exact_function_demotes_to_fuzzy_and_cleaning_restores_exact(graded_tree: Tree, case: str) -> None:
    header, source, rule = DIRTY[case]
    build(graded_tree, header, source)
    assert rule in clean_taints(graded_tree.root, SOURCE)["PlayerUpdate"]
    functions, percent = graded(graded_tree)
    assert functions["exact"] == 0 and functions["fuzzy"] == 1
    assert 99.0 <= percent < 100.0
    build(graded_tree, CLEAN_H, CLEAN_C)
    functions, percent = graded(graded_tree)
    assert functions["exact"] == 1 and functions["fuzzy"] == 0
    assert percent == 100.0


PINS = {
    "asm": 'register s32 next asm("$3") = 3;',
    "asm-spaced": 'register s32 next asm ("$3") = 3;',
    "gnu-asm": 'register s32 next __asm__("$3") = 3;',
    "short-asm": 'register s32 next __asm("$3") = 3;',
    "pointer": 'register s32 *next asm("a0");',
    "own-line": 'register s32 next\n        asm("$3") = 3;',
}


def exact_share(tree: Tree) -> str:
    """The share of exact functions that the phase command reads for the proof phase."""
    detail = phases(load(tree.root), n64, [])[3].detail
    return next(part for part in detail.split(", ") if part.endswith("functions exact"))


@pytest.mark.parametrize("spelling", sorted(PINS))
def test_a_register_pin_counts_fuzzy_in_lint_report_and_phase_alike(graded_tree: Tree, spelling: str) -> None:
    pinned = CLEAN_C.replace("player->health = 3;", PINS[spelling] + "\n    player->health = 3;")
    build(graded_tree, CLEAN_H, pinned)
    assert [f.path for f in lint(load(graded_tree.root), n64).errors if f.rule == "cheat.inline-asm"] == [SOURCE]
    assert clean_taints(graded_tree.root, SOURCE) == {"PlayerUpdate": ["cheat.inline-asm"]}
    functions, percent = graded(graded_tree)
    assert functions["exact"] == 0 and functions["fuzzy"] == 1
    assert 99.0 <= percent < 100.0
    assert exact_share(graded_tree) == "0.00% of 4 functions exact"
    build(graded_tree, CLEAN_H, CLEAN_C)
    functions, _ = graded(graded_tree)
    assert functions["exact"] == 1
    assert exact_share(graded_tree) == "25.00% of 4 functions exact"


@pytest.mark.parametrize("case", sorted(DIRTY))
def test_phase_grades_a_dirty_function_as_the_report_does(graded_tree: Tree, case: str) -> None:
    header, source, _rule = DIRTY[case]
    build(graded_tree, header, source)
    assert exact_share(graded_tree) == "0.00% of 4 functions exact"


def test_grade_demotes_only_exact_rows_of_dirty_functions_and_keeps_the_input(graded_tree: Tree) -> None:
    pinned = CLEAN_C.replace("player->health = 3;", PINS["asm"]) + "\nvoid Other(void) {\n}\n"
    build(graded_tree, CLEAN_H, pinned)
    rows = [
        {"name": name, "state": state, "score": "0.9", "source": source}
        for name, state, source in (
            ("PlayerUpdate", "exact", SOURCE),
            ("PlayerUpdate", "unmatched", SOURCE),
            ("PlayerUpdate", "exact", ""),
            ("Other", "exact", SOURCE),
        )
    ]
    before = [dict(r) for r in rows]
    got = grade(load(graded_tree.root), rows, TaintCache())
    assert [r["state"] for r in got] == ["fuzzy", "unmatched", "exact", "exact"]
    assert {r["score"] for r in got} == {"0.9"}
    assert rows == before


def test_demotion_keeps_the_fuzzy_score_of_the_function(graded_tree: Tree) -> None:
    build(graded_tree, CLEAN_H, MACHINE_C)
    seed_n64_build(graded_tree, [("PlayerUpdate", 0x80000400, 32, "game/player.c", "exact", 0.9, SOURCE), *ROWS[1:]])
    _functions, percent = graded(graded_tree)
    assert percent == 90.0


def test_a_dirty_neighbour_does_not_demote_a_clean_function(graded_tree: Tree) -> None:
    both = (
        CLEAN_C
        + "\n/**\n * Reads it.\n * @return the value\n */\n"
        + "s32 Other(void) {\n    s32 uVar1 = 1;\n    return uVar1;\n}\n"
    )
    build(graded_tree, CLEAN_H, both)
    assert clean_taints(graded_tree.root, SOURCE) == {"Other": ["style.machine-name"]}
    functions, _ = graded(graded_tree)
    assert functions["exact"] == 1


def test_a_missing_source_or_empty_source_path_taints_nothing(tmp_path: Path) -> None:
    assert clean_taints(tmp_path, "src/none.c") == {}
    assert clean_taints(tmp_path, "") == {}


def test_a_header_struct_the_function_does_not_name_does_not_taint_it(tmp_path: Path) -> None:
    (tmp_path / "include").mkdir()
    (tmp_path / "src").mkdir()
    (tmp_path / "include" / "a.h").write_text(
        "typedef struct Padded {\n    u8 pad[8];\n} Padded;\ntypedef struct Whole {\n    s32 x;\n} Whole;\n"
    )
    (tmp_path / "src" / "a.c").write_text('#include "a.h"\n\nvoid UsesWhole(Whole *w) {\n    w->x = 1;\n}\n')
    assert clean_taints(tmp_path, "src/a.c") == {}


def test_detectors() -> None:
    assert [h.rule for h in view_struct_hits(VIEW_H, True)] == ["structure.view-struct"]
    assert view_struct_hits(CLEAN_H, True) == []
    assert view_struct_hits("typedef struct TextView {\n    s32 rows;\n} TextView;\n", True) == []
    assert [h.text for h in view_struct_hits(VIEW_C, False)] == ["PlayerView"]
    assert [h.line for h in header_pad_hits(PAD_H)] == [6]
    assert len(header_pad_hits(SIZEOF_PAD_H)) == 1
    assert header_pad_hits(CLEAN_H) == []
    names = [
        h.text for h in placeholder_field_hits("s32 value0;\ns32 value1;\ns32 field_0x10;\ns32 unk4;\nf32 speed;\n")
    ]
    assert names == ["value0", "value1", "field_0x10", "unk4"]
    pun = "void F(f32 *a, u32 *b) {\n    __builtin_memcpy(a, b, sizeof(u32));\n}\n"
    assert [h.rule for h in placeholder_field_hits(pun)] == ["naming.placeholder-field"]
    assert placeholder_field_hits("__builtin_memcpy(&dst, &src, sizeof(Vec3));\n") == []


@pytest.mark.parametrize(
    "code",
    [
        "Camera_SetView(cam);\n",
        "void Player_UpdateView(Player *p);\n",
        "void Player_UpdateView(Player *p) {\n    p->health = 3;\n}\n",
        "UpdateView(cam);\n",
        "UpdateView (cam);\n",
        "UpdateView\n(cam);\n",
    ],
)
def test_a_function_name_ending_in_view_is_not_a_view_reference(code: str) -> None:
    assert view_struct_hits(code, False) == []


@pytest.mark.parametrize(
    "code",
    [
        "PlayerView *p;\n",
        "x = (PlayerView *)y;\n",
        "n = sizeof(PlayerView);\n",
        "struct PlayerView v;\n",
        "void Camera_SetView(PlayerView *p);\n",
    ],
)
def test_a_view_type_reference_is_a_hit(code: str) -> None:
    assert [(h.rule, h.text) for h in view_struct_hits(code, False)] == [("structure.view-struct", "PlayerView")]


@pytest.mark.parametrize(
    "name",
    [
        "reserved0",
        "reserved_0x10",
        "reserved0c",
        "reservedF8",
        "reserved20A",
        "reservedb4c",
        "unk0c",
        "unkb4c",
        "value0",
        "field_0x10",
        "unk4",
    ],
)
def test_reserved_and_hex_placeholder_scalars_are_hits(name: str) -> None:
    hits = placeholder_field_hits(f"s32 {name};\n")
    assert [(h.rule, h.text) for h in hits] == [("naming.placeholder-field", name)]


@pytest.mark.parametrize("name", ["reserved", "reservedCount", "reserved_face", "value_added", "field_c"])
def test_real_identifiers_are_not_placeholder_fields(name: str) -> None:
    assert placeholder_field_hits(f"s32 {name};\n") == []


def test_reserved_arrays_are_hits_in_header_structs_and_inline_c_structs() -> None:
    assert [h.line for h in header_pad_hits(RESERVED_ARRAY_H)] == [6]
    assert len(header_pad_hits(RESERVED_HEX_ARRAY_H)) == 1
    assert header_pad_hits("typedef struct A {\n    s32 reservedCount;\n} A;\n") == []
    assert [h.rule for h in pad_struct_hits(RESERVED_INLINE_C)] == ["style.local-pad-struct"]
    assert pad_struct_hits(CLEAN_C) == []


def test_reserved_dodges_demote_to_fuzzy_through_clean_taints(graded_tree: Tree) -> None:
    build(graded_tree, RESERVED_FIELD_H, RESERVED_FIELD_C)
    assert "naming.placeholder-field" in clean_taints(graded_tree.root, SOURCE)["PlayerUpdate"]
    functions, _ = graded(graded_tree)
    assert functions["exact"] == 0 and functions["fuzzy"] == 1
    build(graded_tree, RESERVED_ARRAY_H, CLEAN_C)
    assert "structure.header-pad-struct" in clean_taints(graded_tree.root, SOURCE)["PlayerUpdate"]
    build(graded_tree, CLEAN_H, RESERVED_INLINE_C)
    assert "style.local-pad-struct" in clean_taints(graded_tree.root, SOURCE)["PlayerUpdate"]


def test_the_new_rules_are_known_phase_two_rules() -> None:
    labels = dict(RECREATE_RULES)
    for rule in ("structure.view-struct", "structure.header-pad-struct", "naming.placeholder-field"):
        assert rule in RULES
        assert rule in labels.values()


@pytest.mark.parametrize("rule", ["structure.view-struct", "structure.header-pad-struct", "naming.placeholder-field"])
def test_the_clean_rules_take_a_budget_but_cheats_do_not(rule: str) -> None:
    assert budget_table({rule: 3}) == {rule: 3}
    with pytest.raises(ProjectError, match="cannot be above zero"):
        budget_table({"cheat.pointer-offset": 1})
    with pytest.raises(ProjectError, match="cannot be above zero"):
        budget_table({"structure.stub-file": 1})


def test_lint_reports_the_clean_rules_and_a_budget_holds_them(graded_tree: Tree) -> None:
    build(graded_tree, PAD_H.replace("s32 health;", "s32 value0;"), VALUE_C)
    found = {f.rule for f in lint(load(graded_tree.root), n64).errors}
    assert {"structure.header-pad-struct", "naming.placeholder-field"} <= found
    with open(graded_tree.root / "cakeunbake.toml", "a") as handle:
        handle.write('\n[guard.budget]\n"structure.header-pad-struct" = 5\n"naming.placeholder-field" = 5\n')
    report = lint(load(graded_tree.root), n64)
    assert not {f.rule for f in report.errors} & {"structure.header-pad-struct", "naming.placeholder-field"}
    assert any(f.rule == "structure.header-pad-struct" and not f.error for f in report.findings)


def test_lint_flags_a_view_struct_and_its_reference(graded_tree: Tree) -> None:
    build(graded_tree, VIEW_H, VIEW_C)
    lines = [f for f in lint(load(graded_tree.root), n64).errors if f.rule == "structure.view-struct"]
    assert {f.path for f in lines} == {HEADER.replace("/", "/"), SOURCE}
