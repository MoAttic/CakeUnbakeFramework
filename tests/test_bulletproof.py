"""The bulletproof guardrails: machine names, pointer hacks, stubs, budgets, phase layout, hygiene, quality, the
check umbrella and the pre-push hook."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
from conftest import Tree
from test_guard import build_tree, write

from cakeunbake.cli import main
from cakeunbake.guard import hygiene, quality, umbrella
from cakeunbake.guard.cheats import c_hits, machine_hits, stub_reason
from cakeunbake.guard.lint import budget_table, lint
from cakeunbake.guard.phase import claimed_phase, phases, structure_findings
from cakeunbake.phase1.coverage import Blob, write_blobs
from cakeunbake.plugins.n64 import plugin as n64
from cakeunbake.project import ProjectError, load

# Strings that name a private host or a tool are built in pieces so this file is clean itself.
PRIVATE_IP = ".".join(("10", "1", "2", "3"))
LAN_HOST = "nas" + "." + "lan"
HOST_FOLDER = "/" + "home" + "/someone/game"
AI_TRAILER = "Co-Authored-By: " + "Cla" + "ude <noreply@example.com>"


def hit_rules(text: str) -> list[str]:
    return [h.rule for h in c_hits(text)]


# Machine names.


def test_ghidra_and_m2c_names_are_machine_names() -> None:
    text = (
        "void F(s32 param_1) {\n"
        "    s32 uVar1; s32 iVar2; f32 fVar3; u8 *puVar4; s32 local_10; s32 in_a0; s32 unaff_s0;\n"
        "    s32 extraout_v0; s32 field_0x10; s32 off_10; FUN_80001234(); DAT_80004000 = 1;\n"
        "}\n"
    )
    found = {h.text for h in machine_hits(text)}
    assert found == {
        "param_1", "uVar1", "iVar2", "fVar3", "puVar4", "local_10", "in_a0", "unaff_s0", "extraout_v0",
        "field_0x10", "off_10", "FUN_80001234", "DAT_80004000",
    }  # fmt: skip
    assert {h.rule for h in machine_hits(text)} == {"style.machine-name"}


def test_a_bare_mips_register_as_a_local_is_a_machine_name() -> None:
    text = "void F(void) {\n    s32 v0;\n    u8 *a1 = 0;\n    return v0;\n}\n"
    assert [(h.text, h.line) for h in machine_hits(text)] == [("v0", 2), ("a1", 3)]


def test_a_typedef_of_a_register_like_type_name_is_not_a_machine_name() -> None:
    ultratypes = (
        "#ifndef _ULTRATYPES_H_\n"
        "#define _ULTRATYPES_H_\n"
        "typedef signed char\t\t\ts8;\t/* signed 8-bit */\n"
        "typedef unsigned char u8;\n"
        "typedef volatile signed char s8;\n"
        "__extension__ typedef signed long long s8;\n"
        "typedef signed char\n"
        "    s8;\n"
        "#if defined(_LANGUAGE_C)\n"
        "typedef signed char *s8;\n"
        "#endif\n"
        "#endif\n"
    )
    assert machine_hits(ultratypes) == []


def test_a_register_named_local_or_member_next_to_a_typedef_is_a_machine_name() -> None:
    text = (
        "typedef signed char s8;\n"
        "void F(void) {\n"
        "    int s8 = 0;\n"
        "    s32 v0;\n"
        "}\n"
        "typedef struct { s32 a1; } Pair;\n"
        "typedef void (*Callback)(s32 a2);\n"
    )
    assert [(h.text, h.line) for h in machine_hits(text)] == [("s8", 3), ("v0", 4), ("a1", 6), ("a2", 7)]


def test_real_names_are_not_machine_names() -> None:
    clean = (
        "void F(s32 count) { s32 local_count = 1; s32 in_use = 2; s32 myVar1 = 3; s32 offset = 4; s32 t = a0 + 1; }\n"
        'void G(void) { puts("uVar1 param_1 FUN_80001234"); /* local_10 */ }\n'
    )
    assert machine_hits(clean) == []


# Pointer offset hacks.


def test_byte_array_struct_indexing_is_a_cheat() -> None:
    assert hit_rules("x = ((u8 *)p)[0x10];") == ["cheat.byte-index"]
    assert hit_rules("x = ((const char *)actor)[16];") == ["cheat.byte-index"]
    assert hit_rules("x = table[0x10];") == []


def test_a_raw_hex_address_cast_is_a_cheat() -> None:
    assert hit_rules("x = *(s32 *)0x80001234;") == ["cheat.hex-address"]
    assert hit_rules("*(volatile u32 *)0xA4000000 = 1;") == ["cheat.hex-address"]
    assert hit_rules("p = (Actor *)0x80001234;") == ["cheat.hex-address"]
    assert hit_rules("p = (void *)0;") == []


def test_void_and_byte_pointer_arithmetic_is_a_cheat() -> None:
    assert hit_rules("q = (void *)base + 8;") == ["cheat.void-arithmetic"]
    assert hit_rules("q = (u8 *)base + 0x10;") == ["cheat.void-arithmetic"]
    assert hit_rules("q = (char *)base - 4;") == ["cheat.void-arithmetic"]


def test_one_cast_is_one_hit() -> None:
    assert hit_rules("x = *(s32 *)((u8 *)actor + 0x10);") == ["cheat.pointer-offset"]


# Stub files.


def test_a_stub_file_has_fewer_than_two_lines_of_code() -> None:
    assert "one line" in stub_reason("void F(void) { }\n")
    assert "one line" in stub_reason("/* big comment */\nint x;\n")
    assert "no code" in stub_reason('#pragma once\n#include "a.h"\n#ifdef X\n#endif\n')
    assert "no code" in stub_reason('extern "C" {\n}\n')
    assert "no code" in stub_reason("")
    assert stub_reason("void F(void) {\n}\n\nvoid G(void) {\n}\n") == ""
    assert stub_reason("typedef struct {\n    int x;\n} Vec;\n") == ""


def test_lint_rejects_stub_files_of_every_kind(n64_tree: Tree) -> None:
    root = n64_tree.root
    write(root, "src/game/one.c", "void One(void) { }\n", pad=False)
    write(root, "src/game/two.cpp", "int Two(void) { return 2; }\n", pad=False)
    write(root, "include/game/three.h", "void Three(void);\n", pad=False)
    write(root, "include/game/empty.h", "#pragma once\n", pad=False)
    write(root, "src/game/real.c", "void RealA(void) {\n}\n\nvoid RealB(void) {\n}\n")
    report = lint(load(root), n64)
    stubs = sorted(f.path for f in report.errors if f.rule == "structure.stub-file")
    assert stubs == ["include/game/empty.h", "include/game/three.h", "src/game/one.c", "src/game/two.cpp"]


def test_lint_reads_the_new_cheats_and_machine_names(n64_tree: Tree) -> None:
    root = n64_tree.root
    write(
        root,
        "src/game/hack.c",
        "void Hack(Actor *a) {\n    s32 uVar1 = ((u8 *)a)[4];\n    *(s32 *)0x80001234 = uVar1;\n}\n",
    )
    rules = sorted({f.rule for f in lint(load(root), n64).errors})
    assert {"cheat.byte-index", "cheat.hex-address", "style.machine-name"} <= set(rules)


# Cheat budgets are never waived.


@pytest.mark.parametrize(
    "rule",
    [
        "cheat.inline-asm",
        "cheat.pointer-offset",
        "cheat.byte-index",
        "cheat.hex-address",
        "cheat.void-arithmetic",
        "style.machine-name",
        "structure.stub-file",
    ],
)
def test_a_budget_above_zero_for_an_unwaivable_rule_is_refused(rule: str) -> None:
    with pytest.raises(ProjectError, match="cannot be above zero"):
        budget_table({rule: 1})
    assert budget_table({rule: 0}) == {rule: 0}


def test_the_toml_cannot_waive_a_cheat(n64_tree: Tree) -> None:
    root = n64_tree.root
    write(root, "src/game/a.c", 'void Alpha(void) {\n    __asm__("nop");\n}\n\nvoid Beta(void) {\n}\n')
    with open(root / "cakeunbake.toml", "a") as handle:
        handle.write('\n[guard.budget]\n"cheat.inline-asm" = 5\n')
    with pytest.raises(ProjectError, match="cannot be above zero"):
        lint(load(root), n64)


# Phase structure.


def layout(tree: Tree, **kwargs: object) -> list[tuple[str, str]]:
    build_tree(tree, **kwargs)  # type: ignore[arg-type]
    project = load(tree.root)
    states = phases(project, n64, [])
    return [(f.rule, f.path) for f in structure_findings(project, states)]


def test_a_canonical_tree_has_no_structure_findings(n64_tree: Tree) -> None:
    assert layout(n64_tree) == []


def test_a_source_file_in_the_root_is_stray(n64_tree: Tree) -> None:
    (n64_tree.root / "dump.c").write_text("int x;\n")
    (n64_tree.root / "start.s").write_text("nop\n")
    assert layout(n64_tree) == [("structure.root-source", "dump.c"), ("structure.root-source", "start.s")]


def test_an_uppercase_source_file_in_the_root_is_stray(n64_tree: Tree) -> None:
    (n64_tree.root / "DUMP.H").write_text("int x;\n")
    assert layout(n64_tree) == [("structure.root-source", "DUMP.H")]


def test_the_layout_names_one_folder_per_phase_artifact(n64_tree: Tree) -> None:
    (n64_tree.root / "phase2").mkdir()
    (n64_tree.root / "Stage-3").mkdir()
    (n64_tree.root / "recipe.toml").write_text("")
    found = layout(n64_tree)
    assert ("structure.layout", "phase2") in found
    assert ("structure.layout", "Stage-3") in found
    assert ("structure.layout", "recipe.toml") in found


def test_a_missing_versions_folder_is_a_layout_finding(n64_tree: Tree) -> None:
    build_tree(n64_tree)
    project = load(n64_tree.root)
    states = phases(project, n64, [])
    (n64_tree.root / "versions" / "us").rename(n64_tree.root / "versions" / "kept")
    found = [(f.rule, f.path) for f in structure_findings(project, states)]
    assert found == [("structure.layout", "versions/us")]


def write_claim(tree: Tree, claim: object) -> None:
    with open(tree.root / "cakeunbake.toml", "a") as handle:
        handle.write(f"\n[guard]\nphase = {json.dumps(claim)}\n")


def test_a_phase_claim_needs_every_earlier_phase_done(n64_tree: Tree) -> None:
    write_claim(n64_tree, 2)
    found = layout(n64_tree, dug=False)
    assert found == [("phase.out-of-order", "cakeunbake.toml")]


def test_a_phase_claim_is_fine_when_the_earlier_phases_are_done(n64_tree: Tree) -> None:
    write_claim(n64_tree, 3)
    assert layout(n64_tree) == []


def test_a_claim_of_phase_zero_never_conflicts(n64_tree: Tree) -> None:
    write_claim(n64_tree, 0)
    assert layout(n64_tree, dug=False) == []


def test_a_blob_table_stands_for_the_dig_only_without_the_dump(n64_tree: Tree) -> None:
    write_claim(n64_tree, 1)
    build_tree(n64_tree, dug=False)
    size = n64_tree.dump.stat().st_size
    write_blobs(n64_tree.root / "versions" / "us", [Blob("rom", 0, size, "code")])
    project = load(n64_tree.root)
    states = phases(project, n64, [])
    assert states[0].detail.startswith("0 of 1 versions dug")
    assert [f.rule for f in structure_findings(project, states)] == ["phase.out-of-order"]
    n64_tree.dump.unlink()
    states = phases(project, n64, [])
    assert states[0].done and states[0].detail.startswith("1 of 1 versions dug")
    assert structure_findings(project, states) == []


@pytest.mark.parametrize("claim", [7, -1, "two", True])
def test_a_malformed_claim_fails_fast(n64_tree: Tree, claim: object) -> None:
    write_claim(n64_tree, claim)
    with pytest.raises(ProjectError, match=r"guard\.phase"):
        claimed_phase(load(n64_tree.root))


def test_phase_command_fails_on_a_stray_root_source(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    build_tree(n64_tree)
    assert main(["--project", str(n64_tree.root), "phase"]) == 0
    (n64_tree.root / "dump.c").write_text("int x;\n")
    capsys.readouterr()
    assert main(["--project", str(n64_tree.root), "phase"]) == 1
    assert "structure.root-source" in capsys.readouterr().out


# Hygiene.


def test_a_rom_or_a_game_binary_is_refused(tmp_path: Path) -> None:
    (tmp_path / "game.z64").write_bytes(b"x")
    (tmp_path / "disc.iso").write_bytes(b"x")
    (tmp_path / "magic.dat").write_bytes(bytes.fromhex("80371240") + b"rest")
    (tmp_path / "game.exe").write_bytes(b"MZ\0\0")
    (tmp_path / "big.dat").write_bytes(b"\0" * (hygiene.LARGE_BINARY + 1))
    (tmp_path / "small.dat").write_bytes(b"\0\1\2")
    (tmp_path / "COPYING.LIB").write_text("GNU LIBRARY GENERAL PUBLIC LICENSE\n")
    (tmp_path / "ok.c").write_text("int x;\n")
    found = {(f.rule, f.path) for f in hygiene.check(tmp_path)}
    assert found == {
        ("hygiene.rom", "game.z64"),
        ("hygiene.rom", "disc.iso"),
        ("hygiene.rom", "magic.dat"),
        ("hygiene.game-binary", "game.exe"),
        ("hygiene.game-binary", "big.dat"),
    }


@pytest.mark.parametrize("suffix", ["", "d", "s", "or"])
def test_the_banned_word_is_refused_in_any_text_file(tmp_path: Path, suffix: str) -> None:
    word = "exca" + "vate" + suffix
    (tmp_path / "notes.txt").write_text(f"ok\nwe {word} it\n")
    (tmp_path / "fine.txt").write_text("we dig it\n")
    assert [(f.rule, f.path) for f in hygiene.check(tmp_path)] == [("hygiene.banned-word", "notes.txt:2")]


RULING = "rul" + "ing"


@pytest.mark.parametrize(
    "text", [f"{RULING} 2187", f"{RULING.upper()} 5", f"see {RULING.title()} #12 here", f"{RULING}-9"]
)
def test_an_internal_ruling_number_is_refused_in_any_tracked_text(tmp_path: Path, text: str) -> None:
    (tmp_path / "notes.md").write_text(f"ok\nper {text}\n")
    assert [(f.rule, f.path) for f in hygiene.check(tmp_path)] == [("hygiene.internal-ruling", "notes.md:2")]


@pytest.mark.parametrize("text", [f"the {RULING} is final", f"a {RULING}s page", "ruled 3 times"])
def test_a_ruling_without_digits_is_fine(tmp_path: Path, text: str) -> None:
    (tmp_path / "notes.md").write_text(text + "\n")
    assert hygiene.check(tmp_path) == []


def test_an_internal_ruling_number_in_a_commit_message_is_refused() -> None:
    for message in (f"feat(guard): follow {RULING} 2187\n", f"feat(guard): add\n\n{RULING.upper()} 7\n"):
        assert "hygiene.internal-ruling" in [f.rule for f in hygiene.message_findings("a" * 40, message)]
    assert hygiene.message_findings("a" * 40, f"feat(guard): the {RULING} stands\n") == []


def test_the_internal_ruling_rule_cannot_be_waived(tmp_path: Path) -> None:
    (tmp_path / "cakeunbake.toml").write_text(f'[waive]\n"hygiene.internal-ruling" = 5\n# {RULING} 1\n')
    assert [f.rule for f in hygiene.check(tmp_path)] == ["hygiene.internal-ruling"]


def test_the_iso9660_magic_is_a_rom(tmp_path: Path) -> None:
    (tmp_path / "disc.dat").write_bytes(bytes(0x8001) + b"CD001" + bytes(16))
    assert [f.rule for f in hygiene.check(tmp_path)] == ["hygiene.rom"]


def test_private_hosts_and_host_paths_are_refused(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text(f"see {LAN_HOST} now\n")
    (tmp_path / "b.txt").write_text(f"\nserver {PRIVATE_IP}\n")
    (tmp_path / "c.sh").write_text(f"cd {HOST_FOLDER}\n")
    (tmp_path / "d.md").write_text("see example.org and 8.8.8.8\n")
    found = {(f.rule, f.path) for f in hygiene.check(tmp_path)}
    assert found == {
        ("hygiene.private-host", "a.md:1"),
        ("hygiene.private-host", "b.txt:2"),
        ("hygiene.private-host", "c.sh:1"),
    }


def test_scripting_languages_are_refused_in_a_port_repo_only(tmp_path: Path) -> None:
    for name in ("tool.py", "run.js", "x.rb", "y.lua", "z.ps1", "w.bat", "build.sh", "main.c"):
        (tmp_path / name).write_text("x\n")
    assert hygiene.check(tmp_path) == []
    found = sorted(f.path for f in hygiene.check(tmp_path, port=True))
    assert found == ["run.js", "tool.py", "w.bat", "x.rb", "y.lua", "z.ps1"]


@pytest.mark.parametrize(
    ("message", "rules"),
    [
        ("feat(guard): add a thing\n", []),
        ("feat(guard)!: break a thing\n", []),
        ("add a thing\n", ["hygiene.commit-format"]),
        ("Feat(guard): add\n", ["hygiene.commit-format"]),
        ("feat: no scope\n", ["hygiene.commit-format"]),
        ("feat(guard): " + "x" * 100 + "\n", ["hygiene.commit-format"]),
        ("feat(guard): add\n\nwith a body\n", ["hygiene.commit-format"]),
        (f"feat(guard): add\n\n{AI_TRAILER}\n", ["hygiene.commit-format", "hygiene.ai-trailer"]),
        ("feat(guard): add\n\nGenerated with a tool\n", ["hygiene.commit-format", "hygiene.ai-trailer"]),
    ],
)
def test_commit_messages(message: str, rules: list[str]) -> None:
    assert [f.rule for f in hygiene.message_findings("a" * 40, message)] == rules


def git_run(root: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.org"}
    env |= {"GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.org", "GIT_CONFIG_GLOBAL": os.devnull}
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True, env=env)
    return done.stdout


def test_commits_are_read_from_a_real_repository(tmp_path: Path) -> None:
    git_run(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "a.txt").write_text("a\n")
    git_run(tmp_path, "add", ".")
    git_run(tmp_path, "commit", "-q", "-m", "feat(core): start")
    git_run(tmp_path, "checkout", "-q", "-b", "work")
    (tmp_path / "b.txt").write_text("b\n")
    git_run(tmp_path, "add", ".")
    git_run(tmp_path, "commit", "-q", "-m", "wip things")
    assert hygiene.commit_range(tmp_path) == ["main..HEAD"]
    assert [f.rule for f in hygiene.check(tmp_path)] == ["hygiene.commit-format"]
    git_run(tmp_path, "commit", "-q", "--amend", "-m", "fix(core): finish")
    assert hygiene.check(tmp_path) == []


def test_a_tracked_rom_in_a_repository_is_found_but_an_untracked_one_is_not(tmp_path: Path) -> None:
    git_run(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "ok.txt").write_text("ok\n")
    (tmp_path / "loose.z64").write_bytes(b"x")
    git_run(tmp_path, "add", "ok.txt")
    git_run(tmp_path, "commit", "-q", "-m", "feat(core): start")
    assert hygiene.check(tmp_path) == []
    git_run(tmp_path, "add", "-f", "loose.z64")
    assert [(f.rule, f.path) for f in hygiene.check(tmp_path)] == [("hygiene.rom", "loose.z64")]


# Quality.

CMAKE = """\
cmake_minimum_required(VERSION 3.28)
project(game C)
set(CMAKE_C_STANDARD 23)
add_compile_options(-Wall -Wextra -Wpedantic -Werror)
enable_testing()
add_test(NAME unit COMMAND unit_tests)
set_tests_properties(unit PROPERTIES TIMEOUT 0.1)
"""
PRESETS = json.dumps(
    {
        "configurePresets": [
            {"name": "asan", "cacheVariables": {"CMAKE_C_FLAGS": "-fsanitize=address"}},
            {"name": "ubsan", "cacheVariables": {"CMAKE_C_FLAGS": "-fsanitize=undefined"}},
        ]
    }
)
TIDY = "Checks: 'bugprone-*,clang-analyzer-*'\nWarningsAsErrors: '*'\n"
CI = "jobs:\n  sanitize:\n    steps:\n      - run: cmake --preset asan && cmake --preset ubsan\n"


def seed_quality(root: Path) -> None:
    (root / "CMakeLists.txt").write_text(CMAKE)
    (root / "CMakePresets.json").write_text(PRESETS)
    (root / ".clang-tidy").write_text(TIDY)
    (root / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
    (root / ".github" / "workflows" / "ci.yml").write_text(CI)
    (root / "include").mkdir(exist_ok=True)
    (root / "include" / "game.h").write_text("#pragma once\nint GameTick(int dt);\n")
    (root / "tests" / "unit").mkdir(parents=True, exist_ok=True)
    (root / "tests" / "unit" / "test_game.c").write_text(
        '#include "game.h"\nint mock_open(void);\nint main(void) { return mock_open() + GameTick(1); }\n'
    )


def quality_rules(root: Path) -> list[str]:
    return sorted({f.rule for f in quality.check(root)})


def test_a_quality_tree_that_holds_every_rule_passes(tmp_path: Path) -> None:
    seed_quality(tmp_path)
    assert quality.check(tmp_path) == []


def test_an_empty_tree_breaks_the_quality_rules(tmp_path: Path) -> None:
    assert quality_rules(tmp_path) == ["quality.clang-tidy", "quality.sanitizers", "quality.warnings"]


@pytest.mark.parametrize(
    ("needle", "replacement"), [("-Wall ", ""), ("-Wextra ", ""), ("-Wpedantic ", ""), (" -Werror", "")]
)
def test_each_missing_warning_flag_is_a_finding(tmp_path: Path, needle: str, replacement: str) -> None:
    seed_quality(tmp_path)
    (tmp_path / "CMakeLists.txt").write_text(CMAKE.replace(needle, replacement))
    assert quality_rules(tmp_path) == ["quality.warnings"]


def test_msvc_strict_warnings_are_accepted(tmp_path: Path) -> None:
    seed_quality(tmp_path)
    (tmp_path / "CMakeLists.txt").write_text(CMAKE.replace("-Wall -Wextra -Wpedantic -Werror", "/W4 /WX"))
    assert quality.check(tmp_path) == []


def test_clang_tidy_needs_checks_and_warnings_as_errors(tmp_path: Path) -> None:
    seed_quality(tmp_path)
    (tmp_path / ".clang-tidy").write_text("Checks: 'bugprone-*'\n")
    assert [f.message for f in quality.check(tmp_path)] == ["WarningsAsErrors must be '*'"]
    (tmp_path / ".clang-tidy").write_text("WarningsAsErrors: '*'\n")
    assert [f.message for f in quality.check(tmp_path)] == ["no Checks are named"]
    (tmp_path / ".clang-tidy").unlink()
    assert quality_rules(tmp_path) == ["quality.clang-tidy"]


def test_sanitizer_presets_and_ci_are_both_needed(tmp_path: Path) -> None:
    seed_quality(tmp_path)
    (tmp_path / "CMakePresets.json").write_text(PRESETS.replace("fsanitize=undefined", "fno-common"))
    assert [f.message for f in quality.check(tmp_path)] == ["no undefined behavior sanitizer preset"]
    (tmp_path / "CMakePresets.json").write_text(PRESETS.replace("fsanitize=address", "fno-common"))
    assert [f.message for f in quality.check(tmp_path)] == ["no address sanitizer preset"]
    seed_quality(tmp_path)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text("jobs: {}\n")
    assert [f.message for f in quality.check(tmp_path)] == ["no CI job runs a sanitizer preset"]


@pytest.mark.parametrize(
    ("timeout", "ok"), [("0.1", True), ("0.05", True), ("1", False), ("30", False), ("0.2", False)]
)
def test_unit_test_timeouts_are_at_most_100_ms(tmp_path: Path, timeout: str, ok: bool) -> None:
    seed_quality(tmp_path)
    (tmp_path / "CMakeLists.txt").write_text(CMAKE.replace("TIMEOUT 0.1", f"TIMEOUT {timeout}"))
    assert (quality.check(tmp_path) == []) is ok
    if not ok:
        assert quality_rules(tmp_path) == ["quality.test-timeout"]


def test_unit_tests_without_a_timeout_are_refused(tmp_path: Path) -> None:
    seed_quality(tmp_path)
    (tmp_path / "CMakeLists.txt").write_text(CMAKE.replace("set_tests_properties(unit PROPERTIES TIMEOUT 0.1)\n", ""))
    assert quality_rules(tmp_path) == ["quality.test-timeout"]


@pytest.mark.parametrize(
    "call",
    ['fopen("x", "r")', "socket(1, 2, 3)", "usleep(5)", 'system("ls")', 'getenv("HOME")', "SDL_Init(0)", "open(p, 0)"],
)
def test_real_io_in_a_unit_test_is_refused(tmp_path: Path, call: str) -> None:
    seed_quality(tmp_path)
    (tmp_path / "tests" / "unit" / "test_io.c").write_text(f"int main(void) {{\n    {call};\n    return 0;\n}}\n")
    found = [(f.rule, f.path) for f in quality.check(tmp_path)]
    assert found == [("quality.mocked-io", "tests/unit/test_io.c:2")]


def test_a_mocked_call_and_a_comment_are_not_real_io(tmp_path: Path) -> None:
    seed_quality(tmp_path)
    (tmp_path / "tests" / "unit" / "test_ok.c").write_text(
        'int main(void) {\n    /* fopen("x") */ ops->read(1); mock_fopen(); return 0;\n}\n'
    )
    assert quality.check(tmp_path) == []


@pytest.mark.parametrize(
    "line",
    [
        "#ifdef __cplusplus",
        'extern "C" {',
        "namespace x {",
        "template <class T>",
        "#include <vector>",
        "#include <cstdint>",
    ],
)
def test_a_declared_c23_header_has_no_cplusplus(tmp_path: Path, line: str) -> None:
    seed_quality(tmp_path)
    (tmp_path / "include" / "bad.h").write_text(f"#pragma once\n{line}\nint Bad(void);\n")
    found = [f for f in quality.check(tmp_path) if f.rule == "quality.c23-header"]
    assert [f.path for f in found] == ["include/bad.h:2"]


def test_a_cplusplus_header_suffix_is_refused_under_c23(tmp_path: Path) -> None:
    seed_quality(tmp_path)
    (tmp_path / "include" / "x.hpp").write_text("#pragma once\n")
    assert [(f.rule, f.path) for f in quality.check(tmp_path)] == [("quality.c23-header", "include/x.hpp")]


def test_an_uppercase_header_is_read_under_c23(tmp_path: Path) -> None:
    seed_quality(tmp_path)
    (tmp_path / "include" / "BAD.H").write_text("#pragma once\nnamespace x {\n}\n")
    (tmp_path / "include" / "X.HPP").write_text("#pragma once\n")
    found = [(f.rule, f.path) for f in quality.check(tmp_path)]
    assert found == [("quality.c23-header", "include/BAD.H:2"), ("quality.c23-header", "include/X.HPP")]


def test_headers_are_free_when_c23_is_not_declared(tmp_path: Path) -> None:
    seed_quality(tmp_path)
    (tmp_path / "CMakeLists.txt").write_text(CMAKE.replace("set(CMAKE_C_STANDARD 23)\n", ""))
    (tmp_path / "include" / "x.h").write_text('#ifdef __cplusplus\nextern "C" {\n#endif\n')
    assert quality.check(tmp_path) == []


# The umbrella and the CLI.


def test_traits_are_read_from_the_files(tmp_path: Path, n64_tree: Tree) -> None:
    assert umbrella.detect(tmp_path) == umbrella.Traits(decomp=False, port=False, library=False)
    (tmp_path / "CMakeLists.txt").write_text("project(x)\n")
    assert umbrella.detect(tmp_path) == umbrella.Traits(decomp=False, port=True, library=False)
    assert umbrella.detect(n64_tree.root) == umbrella.Traits(decomp=True, port=False, library=False)


def test_a_plain_tree_runs_hygiene_and_names_every_skip(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "README.md").write_text("# x\n")
    assert main(["--project", str(tmp_path), "check"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "check: decomp no, port no, library no"
    assert "hygiene: 0 findings" in out
    assert [line.split(":")[0] for line in out if "skipped" in line] == [
        "lint",
        "phase",
        "readme",
        "release",
        "quality",
        "cache",
        "wiki",
        "spec",
    ]
    assert out[-1] == "check: 0 findings"


def test_a_port_tree_runs_the_port_guards(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    seed_quality(tmp_path)
    (tmp_path / "tool.py").write_text("x = 1\n")
    assert main(["--project", str(tmp_path), "check"]) == 1
    out = capsys.readouterr().out
    assert "check: decomp no, port yes, library no" in out
    assert "tool.py: hygiene.stray-language: a .py file" in out
    for name in ("release", "quality", "cache", "wiki", "spec"):
        assert f"\n{name}: " in out
    assert "lint: skipped" in out


def test_a_decomp_tree_runs_lint_and_the_phase_structure(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    build_tree(n64_tree)
    (n64_tree.root / "dump.c").write_text("int x;\n")
    write(n64_tree.root, "src/game/stub.c", "void Stub(void) { }\n", pad=False)
    assert main(["--project", str(n64_tree.root), "check"]) == 1
    out = capsys.readouterr().out
    assert "check: decomp yes, port no, library no" in out
    assert "structure.root-source: a source file is never dumped in the root" in out
    assert "structure.stub-file" in out
    assert "hygiene.rom" in out
    assert "release: skipped" in out
    assert "readme: skipped" not in out and "\nreadme: " in out


def test_an_unreadable_phase_state_is_a_finding(
    n64_tree: Tree, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(*_args: object) -> list[object]:
        raise FileNotFoundError(2, "no such file", "build/us/functions.tsv")

    monkeypatch.setattr(umbrella, "phases", missing)
    assert main(["--project", str(n64_tree.root), "check"]) == 1
    assert "build/us/functions.tsv: phase.state" in capsys.readouterr().out


# The pre-push hook.


def test_install_hooks_writes_an_executable_pre_push_hook(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    git_run(tmp_path, "init", "-q")
    assert main(["--project", str(tmp_path), "install-hooks"]) == 0
    hook = tmp_path / ".git" / "hooks" / "pre-push"
    assert f"install-hooks: wrote {hook}" in capsys.readouterr().out
    text = hook.read_text()
    assert text.startswith("#!/bin/sh\n")
    assert umbrella.HOOK_MARKER in text
    assert ' -m cakeunbake --project "$root" check' in text
    assert os.access(hook, os.X_OK)
    assert main(["--project", str(tmp_path), "install-hooks"]) == 0


def test_install_hooks_never_replaces_a_foreign_hook(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    git_run(tmp_path, "init", "-q")
    hook = tmp_path / ".git" / "hooks" / "pre-push"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 0\n")
    assert main(["--project", str(tmp_path), "install-hooks"]) == 1
    assert "did not write" in capsys.readouterr().err
    assert hook.read_text() == "#!/bin/sh\nexit 0\n"


def test_install_hooks_needs_a_repository(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = tmp_path / "plain"
    folder.mkdir()
    assert main(["--project", str(folder), "install-hooks"]) == 1
    assert "top folder of a git repository" in capsys.readouterr().err


def test_the_installed_hook_blocks_a_push_when_check_fails(tmp_path: Path) -> None:
    git_run(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "game.z64").write_bytes(b"x")
    git_run(tmp_path, "add", "-f", "game.z64")
    path = umbrella.install_hook(tmp_path)
    env = {**os.environ, "PYTHONPATH": str(Path(umbrella.__file__).resolve().parents[2])}
    done = subprocess.run([str(path)], cwd=tmp_path, capture_output=True, text=True, check=False, env=env)
    assert done.returncode == 1
    assert "hygiene.rom" in done.stdout
