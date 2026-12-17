from __future__ import annotations

from pathlib import Path

import pytest
from conftest import Tree, seed_n64_map, seed_proof
from test_n64 import PLAYER_C, PLAYER_H, run

from cakeunbake import tsv
from cakeunbake.project import load
from cakeunbake.recipe.run import apply_all, status_lines
from cakeunbake.recipe.steps import RecipeError, Step, append, rename_tokens, status
from cakeunbake.recipe.steps import load as load_recipe


def mapped(tree: Tree) -> None:
    assert run(tree, "dig") == 0
    seed_n64_map(tree)


def test_rename_tokens_skip_literals() -> None:
    text = 'Foo(); x = "Foo"; FooBar(); y = Foo; /* Foo */'
    renamed, count = rename_tokens(text, "Foo", "Baz")
    assert renamed == 'Baz(); x = "Foo"; FooBar(); y = Baz; /* Baz */'
    assert count == 3


def test_recipe_file_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "recipes" / "main.toml"
    append(path, Step("name", {"from": "func_80000400", "to": "PlayerUpdate"}))
    append(path, Step("split", {"unit": "a.c", "at": 0x80000430, "to": "b.c"}))
    append(path, Step("struct", {"header": "include/a.h", "name": "Actor", "fields": ["s32 hp;", "f32 x;"]}))
    steps = load_recipe(path)
    assert [s.op for s in steps] == ["name", "split", "struct"]
    assert steps[1].fields["at"] == 0x80000430
    assert steps[2].describe() == "struct Actor in include/a.h"
    path.write_text('[[step]]\nop = "explode"\n')
    with pytest.raises(RecipeError):
        load_recipe(path)


def test_status_and_apply(n64_tree: Tree) -> None:
    mapped(n64_tree)
    root = n64_tree.root
    project = load(root)
    (root / "src" / "unmapped").mkdir(parents=True)
    (root / "src" / "unmapped" / "main_80000400.c").write_text(PLAYER_C.replace("PlayerHelper", "func_80000420"))
    (root / "include" / "unmapped").mkdir(parents=True)
    (root / "include" / "unmapped" / "main_80000400.h").write_text(PLAYER_H)
    (root / "src" / "unmapped" / "user.c").write_text('#include "unmapped/main_80000400.h"\n')
    recipe = root / "recipes" / "main.toml"
    append(recipe, Step("name", {"from": "func_80000420", "to": "PlayerHelper"}))
    append(recipe, Step("move", {"from": "unmapped/main_80000400.s", "to": "game/player.c"}))
    append(recipe, Step("type", {"from": "s32", "to": "Score"}))
    append(recipe, Step("struct", {"header": "include/game/actor.h", "name": "Actor", "fields": ["Score hp;"]}))
    assert [line.split(":")[1].strip() for line in status_lines(project, recipe)[:-1]] == ["pending"] * 4
    lines = apply_all(project, recipe)
    assert lines[-1] == "recipe main.toml: 4 steps applied"
    assert all(status(project, s) == "applied" for s in load_recipe(recipe))
    assert (root / "src" / "game" / "player.c").is_file()
    assert (root / "include" / "game" / "player.h").is_file()
    assert '#include "game/player.h"' in (root / "src" / "unmapped" / "user.c").read_text()
    source = (root / "src" / "game" / "player.c").read_text()
    assert "PlayerHelper" in source and "func_80000420" not in source and "Score PlayerHelper" in source
    header = (root / "include" / "game" / "actor.h").read_text()
    assert header.startswith("#ifndef ACTOR_H") and "typedef struct Actor {\n    Score hp;\n} Actor;" in header
    units = tsv.read(root / "versions" / "us" / "units.tsv")
    assert units[0]["path"] == "game/player.c"
    symbols = {s["name"]: s["unit"] for s in tsv.read(root / "versions" / "us" / "symbols.tsv")}
    assert symbols["PlayerHelper"] == "game/player.c"
    assert apply_all(project, recipe) == ["recipe main.toml: 0 steps applied"]


def test_blocked_steps_refuse(n64_tree: Tree) -> None:
    mapped(n64_tree)
    project = load(n64_tree.root)
    assert status(project, Step("name", {"from": "func_80000400", "to": "EnemyThink"})).startswith("blocked")
    assert status(project, Step("name", {"from": "func_80000400", "to": "not an ident"})).startswith("blocked")
    assert status(project, Step("move", {"from": "nowhere.c", "to": "x.c"})).startswith("blocked")
    assert status(project, Step("split", {"unit": "nowhere.c", "at": 1, "to": "x.c"})).startswith("blocked")
    recipe = n64_tree.root / "recipes" / "main.toml"
    append(recipe, Step("name", {"from": "func_80000400", "to": "EnemyThink"}))
    with pytest.raises(RecipeError, match="blocked"):
        apply_all(project, recipe)


def test_renameproof_puts_every_file_back_when_bytes_change(n64_tree: Tree) -> None:
    mapped(n64_tree)
    seed_proof(n64_tree)
    root = n64_tree.root
    assert run(n64_tree, "recipe", "name", "func_80000400", "PlayerUpdate") == 0
    assert run(n64_tree, "recipe", "name", "func_80000420", "PlayerHelper") == 0
    assert run(n64_tree, "recipe", "move", "unmapped/main_80000400.s", "game/player.c") == 0
    assert run(n64_tree, "recipe", "renameproof") == 0
    (root / "src" / "game").mkdir(parents=True)
    (root / "src" / "game" / "player.c").write_text(PLAYER_C)
    before = (root / "src" / "game" / "player.c").read_text()
    units_before = (root / "versions" / "us" / "units.tsv").read_text()
    symbols_before = (root / "versions" / "us" / "symbols.tsv").read_text()
    assert run(n64_tree, "recipe", "name", "PlayerUpdate", "BadName") == 0
    assert run(n64_tree, "recipe", "renameproof") == 1
    assert (root / "src" / "game" / "player.c").read_text() == before
    assert (root / "versions" / "us" / "units.tsv").read_text() == units_before
    assert (root / "versions" / "us" / "symbols.tsv").read_text() == symbols_before
    assert run(n64_tree, "recipe", "status") == 0


def test_renameproof_without_a_proof_command_is_named(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    mapped(n64_tree)
    assert run(n64_tree, "recipe", "name", "func_80000400", "PlayerUpdate") == 0
    assert run(n64_tree, "recipe", "renameproof") == 1
    assert "set [proof] command" in capsys.readouterr().err
