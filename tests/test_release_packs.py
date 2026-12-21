"""The release rules for packs, the install manifest, host hotkeys and the strings a player reads."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_release import seed

from cakeunbake.cli import main
from cakeunbake.guard.release import check

MANIFEST = json.dumps({"pack_schema_version": 3, "user_bucket": "user"})
PACK = 'edition = "us"\nname = "base"\n'
PACK_READER = (
    "int PackLoad(const char *edition) {\n"
    "    int version = pack_schema_version;\n"
    "    return version + (edition != 0);\n"
    "}\n"
)


def rules(root: Path) -> list[str]:
    return sorted({f.rule for f in check(root)})


def seed_packs(root: Path) -> None:
    seed(root)
    (root / "packaging" / "install-manifest.json").write_text(MANIFEST)
    (root / "packs" / "base").mkdir(parents=True)
    (root / "packs" / "base" / "pack.toml").write_text(PACK)
    (root / "shim" / "packs.c").write_text(PACK_READER)


def test_a_tree_without_packs_has_no_pack_rules(tmp_path: Path) -> None:
    seed(tmp_path)
    assert check(tmp_path) == []


def test_a_tree_with_packs_that_holds_every_rule_passes(tmp_path: Path) -> None:
    seed_packs(tmp_path)
    assert check(tmp_path) == []


def test_a_pack_folder_alone_breaks_the_manifest_rules(tmp_path: Path) -> None:
    seed(tmp_path)
    (tmp_path / "packs" / "base").mkdir(parents=True)
    found = sorted((f.rule, f.path) for f in check(tmp_path))
    assert found == [
        ("release.install-manifest", "packaging"),
        ("release.install-manifest", "src"),
        ("release.pack-edition", "packs/base"),
    ]


def test_the_manifest_needs_the_schema_version_and_the_user_bucket(tmp_path: Path) -> None:
    seed_packs(tmp_path)
    manifest = tmp_path / "packaging" / "install-manifest.json"
    manifest.write_text(json.dumps({"user_bucket": "user"}))
    assert [f.message for f in check(tmp_path)] == ["pack_schema_version is not set"]
    manifest.write_text(json.dumps({"pack_schema_version": 3}))
    assert [(f.rule, f.message) for f in check(tmp_path)] == [
        ("release.user-bucket", "the manifest does not name the user_bucket")
    ]


def test_the_sources_must_read_the_schema_version(tmp_path: Path) -> None:
    seed_packs(tmp_path)
    (tmp_path / "shim" / "packs.c").write_text("int PackLoad(void) {\n    return 1;\n}\n")
    assert [(f.rule, f.path) for f in check(tmp_path)] == [("release.install-manifest", "src")]


def test_a_pack_manifest_needs_an_edition_key(tmp_path: Path) -> None:
    seed_packs(tmp_path)
    (tmp_path / "packs" / "base" / "pack.toml").write_text('name = "base"\n')
    assert [(f.rule, f.path) for f in check(tmp_path)] == [("release.pack-edition", "packs/base")]


def test_a_json_pack_manifest_with_an_edition_passes(tmp_path: Path) -> None:
    seed_packs(tmp_path)
    (tmp_path / "packs" / "base" / "pack.toml").unlink()
    (tmp_path / "packs" / "base" / "pack.json").write_text('{\n  "edition": "us"\n}\n')
    assert check(tmp_path) == []


@pytest.mark.parametrize("command", ["rm -rf $PREFIX/user", "file(REMOVE_RECURSE ${dir}/user)", "shutil.rmtree(user)"])
def test_nothing_may_remove_the_user_bucket(tmp_path: Path, command: str) -> None:
    seed_packs(tmp_path)
    (tmp_path / "packaging" / "clean.sh").write_text(f"{command}\n")
    found = [(f.rule, f.path.split(":")[0]) for f in check(tmp_path)]
    assert found == [("release.user-bucket", "packaging")]


@pytest.mark.parametrize("word", ["legacy", "fallback", "compat", "deprecated"])
def test_a_legacy_fallback_in_pack_code_is_refused(tmp_path: Path, word: str) -> None:
    seed_packs(tmp_path)
    (tmp_path / "shim" / "packs.c").write_text(
        PACK_READER + f"/* pack {word} path */\nint Old(void) {{\n    return 0;\n}}\n"
    )
    assert [f.rule for f in check(tmp_path)] == ["release.legacy-fallback"]


@pytest.mark.parametrize(
    "line",
    [
        "int k = SDLK_F1;",
        "int k = GLFW_KEY_F1;",
        "int k = SDL_SCANCODE_F1;",
        'const char *k = "F1";',
        "/* L1 + R1 opens the host menu */",
        "int k = L1+R1;",
    ],
)
def test_a_banned_host_hotkey_is_refused(tmp_path: Path, line: str) -> None:
    seed(tmp_path)
    (tmp_path / "shim" / "input.c").write_text(f"void Poll(void) {{\n    {line}\n}}\n")
    assert [(f.rule, f.path) for f in check(tmp_path)] == [("release.hotkey", "shim/input.c:2")]


def test_other_function_keys_are_fine(tmp_path: Path) -> None:
    seed(tmp_path)
    (tmp_path / "shim" / "input.c").write_text("void Poll(void) {\n    int k = SDLK_F11 + SDLK_F10;\n}\n")
    assert check(tmp_path) == []


@pytest.mark.parametrize("name", ["Shimmy", "CakeUnbake", "TestBench", "ButlerMaster", "shimmy"])
def test_an_internal_toolkit_name_in_a_ui_string_is_refused(tmp_path: Path, name: str) -> None:
    seed(tmp_path)
    (tmp_path / "shim" / "menu.c").write_text(f'void Draw(void) {{\n    Text("Powered by {name}");\n}}\n')
    assert [(f.rule, f.path) for f in check(tmp_path)] == [("release.ui-leak", "shim/menu.c:2")]


def test_a_one_word_ui_string_is_read_but_an_identifier_or_include_is_not(tmp_path: Path) -> None:
    seed(tmp_path)
    (tmp_path / "shim" / "menu.c").write_text(
        '#include "shimmy_firstrun.h"\nvoid Draw(void) {\n    Text("Shimmy");\n    Load("shimmy_cache/x");\n}\n'
    )
    assert [(f.rule, f.path) for f in check(tmp_path)] == [("release.ui-leak", "shim/menu.c:3")]


def test_the_release_command_reports_the_new_rules(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    seed(tmp_path)
    (tmp_path / "shim" / "menu.c").write_text('void Draw(void) {\n    Text("Shimmy");\n}\n')
    assert main(["--project", str(tmp_path), "release", "check"]) == 1
    assert "release.ui-leak" in capsys.readouterr().out
