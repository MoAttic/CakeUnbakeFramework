from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
from conftest import Tree, seed_build

from cakeunbake.cli import main
from cakeunbake.guard.cheats import (
    asm_hits,
    c_hits,
    pad_access_hits,
    pad_struct_hits,
    raw_file_name,
    struct_defs,
    stub_reason,
    taints,
    temp_hits,
    type_names,
)
from cakeunbake.guard.lint import RULES, docblock, lint, matches_case, param_names, returns_value
from cakeunbake.guard.phase import PhaseState, blockers, gate_lines, phases
from cakeunbake.guard.ratchet import ratchet
from cakeunbake.guard.source import definitions, strip, type_definitions
from cakeunbake.phase1.model import Symbol, Unit, write_symbols, write_units
from cakeunbake.pipeline import dig_dir
from cakeunbake.plugins.n64 import plugin as n64
from cakeunbake.project import ProjectError, load
from cakeunbake.recipe.steps import Step, append


def rules(text: str) -> list[str]:
    return [h.rule for h in c_hits(text)]


def test_strip_keeps_lines_and_blanks_literals() -> None:
    text = 'int a; // asm("x")\nchar *s = "__asm__(";\n/* FAKEMATCH\n */ int b;\n'
    code = strip(text)
    assert code.count("\n") == text.count("\n")
    assert "asm" not in code and "FAKEMATCH" not in code
    assert "int b;" in code


def test_definitions_and_prototypes() -> None:
    code = strip(
        "static int Helper(int x) {\n  return x;\n}\nvoid\nRun(void)\n{\n  if (a) { Helper(1); }\n}\nint Proto(void);\n"
    )
    found = {(d.name, d.static, d.body) for d in definitions(code)}
    assert found == {("Helper", True, True), ("Run", False, True), ("Proto", False, False)}


BRANCHES = {
    "both signatures open the body": (
        "#ifdef VERSION_B\nvoid First(int a) {\n#else\nvoid First(void) {\n#endif\n    Work();\n}\n",
        ["First", "First"],
    ),
    "an elif chain opens one block": (
        "void First(int a) {\n#if A\n    if (a) {\n#elif B\n    if (!a) {\n#else\n    while (a) {\n#endif\n"
        "        Work();\n    }\n}\n",
        ["First"],
    ),
    "nested conditionals": (
        "void First(int a) {\n#ifndef A\n#if B\n    if (a) {\n#else\n    if (!a) {\n#endif\n#else\n    for (;;) {\n"
        "#endif\n        Work();\n    }\n}\n",
        ["First"],
    ),
    "each branch closes the body": (
        "int First(void) {\n#ifdef A\n    return 1;\n}\n#else\n    return Work();\n}\n#endif\n",
        ["First"],
    ),
    "one option wraps the block without an else": (
        "void First(int a) {\n#ifdef A\n    if (a) {\n#endif\n        Work();\n#ifdef A\n    }\n#endif\n}\n",
        ["First"],
    ),
    "only the else wraps the block": (
        "void First(int a) {\n#ifdef A\n    a++;\n#else\n    if (a) {\n#endif\n        Work();\n"
        "#ifndef A\n    }\n#endif\n}\n",
        ["First"],
    ),
    "whole functions per branch": (
        "#if A\nvoid First(void) {\n    Work();\n}\n#else\nvoid Second(void) {\n    Work();\n}\n#endif\n",
        ["First", "Second"],
    ),
}


@pytest.mark.parametrize("shape", list(BRANCHES))
def test_braces_in_alternate_preprocessor_branches_count_once(shape: str) -> None:
    text, names = BRANCHES[shape]
    code = strip(text + "\nvoid Last(void) {\n    Done();\n}\n")
    found = definitions(code)
    assert [d.name for d in found] == [*names, "Last"]
    bodies = [code[d.start : d.end] for d in found]
    assert all("Work();" in body and "Done();" not in body and body.endswith("}") for body in bodies[:-1])
    assert bodies[-1] == "void Last(void) {\n    Done();\n}"


def test_a_body_that_opens_in_one_branch_skips_the_other_branches() -> None:
    code = "#ifdef A\nvoid First(int a) {\n#else\nvoid Other(void) {\n}\nvoid First(void) {\n#endif\n    Work();\n}\n"
    found = {(d.name, d.params): code[d.start : d.end] for d in definitions(code)}
    assert found["First", "int a"].endswith("    Work();\n}")
    assert found["Other", "void"] == "void Other(void) {\n}"


def test_type_spans_follow_alternate_preprocessor_branches() -> None:
    text = (
        "typedef struct Box {\n#ifdef A\n    struct {\n#else\n    union {\n#endif\n        int x;\n    } u;\n} Box;\n"
        "typedef struct Pad {\n    char pad[4];\n} Pad;\n"
    )
    code = strip(text)
    assert [t.name for t in type_definitions(code)] == ["Box", "Pad"]
    assert [d.names for d in struct_defs(code) if d.names] == [("Box", "Box"), ("Pad", "Pad")]
    assert [name for name, _ in type_names(text)] == ["Box", "Pad"]
    assert [h.line for h in pad_struct_hits(text)] == [10]


def test_lint_reads_every_function_after_a_branched_brace(n64_tree: Tree) -> None:
    root = n64_tree.root
    branched = "void Start(int a) {\n#ifdef A\n    if (a) {\n#else\n    if (!a) {\n#endif\n    }\n}\n"
    write(root, "src/game/start.c", branched + "void bad_name(void) {\n}\n", docs=False)
    found = {(f.line, f.rule) for f in lint(load(root), n64).findings}
    assert {(9, "naming.function"), (9, "style.javadoc")} <= found


def test_lint_reads_uppercase_header_suffixes(n64_tree: Tree) -> None:
    root = n64_tree.root
    write(root, "include/game/PADS.H", "typedef struct Pads {\n    int a;\n    char pad[4];\n} Pads;\n")
    write(root, "include/game/Move.H", "void MoveStep(void);\nvoid MoveStop(void);\n")
    write(root, "src/game/Move.c", "void MoveStep(void) {\n}\n", owned=False)
    report = lint(load(root), n64)
    found = {(f.path, f.rule): f.message for f in report.findings}
    assert ("include/game/PADS.H", "structure.header-pad-struct") in found
    assert "include Move.h" in found["src/game/Move.c", "header.owner-include"]
    assert report.files == 3


def test_lint_walks_a_directory_path(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    root = n64_tree.root
    unit = write(root, "src/game/deep/bad.c", "void bad_name(void) {\n}\n")
    write(root, "src/game/old.h", "void OldThing(void);\n")
    write(root, "src/other/skipped.c", "void other_name(void) {\n}\n")
    (root / "src" / "game" / "notes.txt").write_text("not source\n")
    assert run_cli(n64_tree, "lint", str(root / "src" / "game"), str(unit)) == 1
    out = capsys.readouterr().out
    assert "src/game/deep/bad.c:4: naming.function" in out and "skipped.c" not in out and "notes.txt" not in out
    assert "lint: 2 files," in out
    (root / "src" / "empty").mkdir()
    assert run_cli(n64_tree, "lint", str(root / "src" / "empty")) == 0


def test_definitions_skip_asm_label_and_attribute_variables() -> None:
    code = strip(
        'extern BgRoomProps *bgRoomprops __asm__("roomprops");\n'
        'extern int gA __asm("a_label");\n'
        'extern int gB asm("b_label");\n'
        "extern int gC __attribute__((aligned(16)));\n"
        "extern int gD __attribute((unused));\n"
        "int Proto(void);\n"
    )
    assert [d.name for d in definitions(code)] == ["Proto"]


def test_lint_reports_no_duplicate_for_asm_label_externs(n64_tree: Tree) -> None:
    root = n64_tree.root
    write(root, "include/game/a.h", 'extern BgRoomProps *bgRoomprops __asm__("roomprops");\n')
    write(root, "include/game/b.h", 'extern BgRoomProps *bgRoomprops __asm__("roomprops");\n')
    write(root, "include/game/c.h", 'extern int gOther __asm__("other");\nextern int gAttr __attribute__((unused));\n')
    report = lint(load(root), n64)
    assert [f for f in report.findings if f.rule == "header.duplicate"] == []


def test_cheat_detectors() -> None:
    assert rules('void F(void) { __asm__ volatile("nop"); }') == ["cheat.inline-asm"]
    assert rules('void F(void) { asm("nop"); }') == ["cheat.inline-asm"]
    assert rules("/* FAKEMATCH: keeps a0 */ void F(void) {}") == ["cheat.fakematch"]
    assert rules("#ifdef NON_MATCHING\n#endif\n") == ["cheat.non-matching"]
    assert rules("x = *(s32 *)((u8 *)actor + 0x10);") == ["cheat.pointer-offset"]
    assert rules("p = (Actor *)((char *)base + 24);") == ["cheat.pointer-offset"]
    assert rules("x = (u32)ptr + 0x40;") == ["cheat.int-pointer"]
    assert rules('const char *s = "__asm__(";') == []
    assert rules("x = actor->hp + 0x10;") == []


def test_asm_detectors() -> None:
    hits = [h.rule for h in asm_hits('.macro glabel n\n.endm\nfoo: .word 0x1234\n.incbin "x"\n')]
    assert hits == ["cheat.macro", "cheat.raw-word", "cheat.incbin"]
    assert asm_hits("addiu $sp, $sp, -8\njr $ra\n") == []


def test_taints_reach_the_function_and_the_lines_above() -> None:
    text = """
void Clean(void) {
}

/* FAKEMATCH: forces the register */
void Forced(void) {
}

void Inline(void) {
    __asm__("nop");
}
"""
    assert taints(text) == {"Forced": ["cheat.fakematch"], "Inline": ["cheat.inline-asm"]}
    assert taints("void Clean(void) {}\n") == {}


def test_case_rules() -> None:
    assert matches_case("PlayerUpdate", "PascalCase")
    assert not matches_case("player_update", "PascalCase")
    assert matches_case("player", "snake_case")
    assert matches_case("anything", "any")


def documented(text: str) -> str:
    """The text with a canonical docblock above each function definition that has none."""
    for d in reversed([d for d in definitions(strip(text)) if d.body]):
        if docblock(text, d.start) is not None:
            continue
        lines = ["/**", " * Does the work."]
        lines += [f" * @param {n} the {n} value" for n in param_names(d.params)]
        lines += [" * @return the result"] if returns_value(d) else []
        text = text[: d.start] + "\n".join([*lines, " */"]) + "\n" + text[d.start :]
    return text


def write(root: Path, rel: str, text: str, owned: bool = True, docs: bool = True, pad: bool = True) -> Path:
    """Write a file. A C or C++ unit gets its owning include on the last line unless `owned` is False.

    Each function gets a canonical docblock unless `docs` is False, so only the rule under test fires.
    """
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if docs and path.suffix in (".c", ".cpp", ".h"):
        text = documented(text)
    if pad and path.suffix in (".c", ".cpp", ".h") and stub_reason(text):
        text += f"typedef int Filler_{path.stem};\ntypedef int Filler2_{path.stem};\n"
    if owned and path.suffix in (".c", ".cpp"):
        text += f'#include "{path.stem}.h"\n'
    path.write_text(text)
    return path


def test_lint_rules_on_a_tree(n64_tree: Tree) -> None:
    root = n64_tree.root
    write(root, "include/game/a.h", "void SharedThing(void);\n")
    write(root, "include/game/b.h", "void SharedThing(void);\n")
    write(
        root,
        "src/game/actor.c",
        "extern int gScore;\n"
        "void ActorTick(void) { func_80001234(); D_80004000 = 1; }\n"
        "void bad_name(void) { }\n"
        "void __Reserved(void) { }\n"
        "void osSetTime(void) { }\n"
        "typedef struct { int x; } bad_type;\n"
        'void Raw(void) { __asm__("nop"); }\n',
    )
    write(root, "src/game/user.c", "void UserThing(void) { ActorTick(); }\n")
    write(root, "src/game/BadFile.c", "void Fine(void) { }\n")
    write(root, "src/game/hand.s", ".macro x\n.endm\n.word 0x1\n")
    write(root, "src/lib/ultra/os/settime.c", "void __osWeird_name(void) { }\n")
    project = load(root)
    report = lint(project, n64)
    found = {(f.path, f.rule) for f in report.findings}
    assert ("src/game/actor.c", "header.unit-extern") in found
    assert ("src/game/actor.c", "naming.function") in found
    assert ("src/game/actor.c", "naming.reserved") in found
    assert ("src/game/actor.c", "naming.type") in found
    assert ("src/game/actor.c", "cheat.inline-asm") in found
    assert ("src/game/actor.c", "header.owner") in found
    assert ("include/game/b.h", "header.duplicate") in found
    assert ("src/game/BadFile.c", "naming.file") in found
    assert ("src/game/hand.s", "cheat.macro") in found and ("src/game/hand.s", "cheat.raw-word") in found
    assert not any(f.path.startswith("src/lib/") for f in report.findings)
    assert not any("osSetTime" in f.message for f in report.findings)
    assert report.counts["func_"] == 1 and report.counts["D_"] == 1
    assert report.lines()[-1].startswith("lint: 7 files,")


def test_placeholder_budget_ratchets(n64_tree: Tree) -> None:
    root = n64_tree.root
    write(root, "src/game/a.c", "void Alpha(void) { func_80001234(); func_80001238(); }\n")
    with open(root / "cakeunbake.toml", "a") as handle:
        handle.write("\n[guard.budget]\nfunc_ = 1\n")
    report = lint(load(root), n64)
    assert [f.rule for f in report.errors] == ["placeholder.func_"]


# The new naming and style rules.


def test_raw_file_names_are_refused() -> None:
    for name in ("code_80012345", "data_800ABC00", "sub_0040", "SUB_8001", "code_800"):
        assert raw_file_name(name), name
    for name in ("player", "code_gen", "data_table", "subtitle", "submenu_ctl", "enemy_sub"):
        assert not raw_file_name(name), name


def test_decompiler_temps_are_found() -> None:
    text = "void F(s32 arg0) {\n    s32 sp1C; s32 temp_a0; s32 var_s0; s32 phi_v1; s32 spAC0;\n}\n"
    assert [h.text for h in temp_hits(text)] == ["arg0", "sp1C", "temp_a0", "var_s0", "phi_v1", "spAC0"]
    assert [h.line for h in temp_hits(text)] == [1, 2, 2, 2, 2, 2]
    clean = "void F(s32 count) { s32 spec = 1; s32 sp = 2; s32 spade; s32 args; s32 variable; s32 tempo; }\n"
    assert temp_hits(clean) == []
    assert temp_hits('void F(void) { puts("var_s0 temp_a0"); /* arg0 */ }\n') == []


def test_local_pad_structs_are_found() -> None:
    stub = "typedef struct {\n    s32 hp;\n    u8 pad04[0x1C];\n} Actor;\n"
    assert [(h.rule, h.line) for h in pad_struct_hits(stub)] == [("style.local-pad-struct", 1)]
    assert len(pad_struct_hits("struct Foo { u8 gap_08[4]; };\nunion U { u8 unk10[8]; s32 x; };\n")) == 2
    nested = "struct A {\n  struct { s32 a; s8 pad[2]; } inner;\n};\n"
    assert len(pad_struct_hits(nested)) == 2
    assert pad_struct_hits("struct Foo { s32 hp; s32 padding; u8 bytes[4]; };\n") == []
    assert pad_struct_hits('char *s = "struct { u8 pad[4]; }";\n') == []


def test_lint_reports_the_new_rules_per_file_kind(n64_tree: Tree) -> None:
    root = n64_tree.root
    write(root, "src/game/code_80012345.c", "void Fine(void) { }\n")
    write(root, "src/game/data_800AB000.s", "nop\n")
    write(root, "src/game/sub_0040.c", "void Fine2(void) { }\n")
    write(root, "src/game/tick.c", "void Tick(s32 arg0) { s32 temp_a0 = arg0; }\n")
    write(root, "src/game/stub.cpp", "struct S { char pad0[4]; };\nvoid Stub(void) { }\n")
    write(root, "include/game/stub.h", "struct H { char pad0[4]; };\n")
    report = lint(load(root), n64)
    found = [(f.path, f.rule) for f in report.findings]
    for raw in ("code_80012345.c", "data_800AB000.s", "sub_0040.c"):
        assert (f"src/game/{raw}", "naming.raw-file") in found
        assert (f"src/game/{raw}", "naming.file") not in found
    assert found.count(("src/game/tick.c", "style.decompiler-temp")) == 3
    assert ("src/game/stub.cpp", "style.local-pad-struct") in found
    assert ("include/game/stub.h", "style.local-pad-struct") not in found


def test_the_new_rules_take_a_budget(n64_tree: Tree) -> None:
    root = n64_tree.root
    write(root, "src/game/tick.c", "void Tick(void) { s32 var_s0; }\n")
    write(root, "src/game/sub_0040.c", "void Other(void) { }\n")
    with open(root / "cakeunbake.toml", "a") as handle:
        handle.write('\n[guard.budget]\n"style.decompiler-temp" = 1\n"naming.raw-file" = 0\n')
    report = lint(load(root), n64)
    assert [(f.rule, f.error) for f in report.findings if f.rule.startswith("style.")] == [
        ("style.decompiler-temp", False)
    ]
    assert [f.rule for f in report.errors] == ["budget.naming.raw-file", "naming.raw-file"]


# Phases.

CLEAN_C = "void PlayerUpdate(void) {\n}\n\nvoid EnemyThink(void) {\n}\n"


def build_tree(
    tree: Tree,
    states: tuple[str, str] = ("exact", "exact"),
    sizes: tuple[int, int] = (0x30, 0x20),
    unit: str = "game/player.c",
    names: tuple[str, str] = ("PlayerUpdate", "EnemyThink"),
    verified: bool = True,
    source: str | None = CLEAN_C,
    dug: bool = True,
    extra_units: tuple[Unit, ...] = (),
) -> None:
    root = tree.root
    folder = root / "versions" / "us"
    folder.mkdir(parents=True, exist_ok=True)
    start = 0x80000400
    write_units(
        folder,
        [
            Unit(unit, "main", start, start + 0x50, "code"),
            Unit("data/rodata.s", "rodata", 0x80000450, 0x80000460, "data"),
            *extra_units,
        ],
    )
    write_symbols(
        folder,
        [Symbol(names[0], start, sizes[0], "func", unit), Symbol(names[1], start + sizes[0], sizes[1], "func", unit)],
    )
    rows = [
        (names[0], start, sizes[0], unit, states[0], 1.0, "src/game/player.c"),
        (names[1], start + sizes[0], sizes[1], unit, states[1], 1.0, "src/game/player.c"),
    ]
    seed_build(tree, "us.z64", b"x", rows, [])
    (root / "build" / "us" / "verify.json").write_text(json.dumps({"match": verified}))
    if dug:
        table = dig_dir(load(root), "us") / "table2-files.tsv"
        table.parent.mkdir(parents=True, exist_ok=True)
        table.write_text("path\n")
    if source is not None:
        write(root, "src/game/player.c", source)


def states_of(tree: Tree) -> dict[int, PhaseState]:
    return {s.number: s for s in phases(load(tree.root), n64, [])}


def run_cli(tree: Tree, *argv: str) -> int:
    return main(["--project", str(tree.root), *argv])


def run_cli_at(root: Path, *argv: str) -> int:
    return main(["--project", str(root), *argv])


def test_a_finished_tree_opens_every_phase_and_both_gates(n64_tree: Tree) -> None:
    build_tree(n64_tree)
    got = states_of(n64_tree)
    assert [s.done for s in got.values()] == [True] * 5
    assert "100.00% of 2 functions and 100.00% of 80 code bytes compile as fuzzy or exact C" in got[1].detail
    assert got[4].detail == "Recomp unlocked yes, Exact Native Port unlocked yes"
    states = list(got.values())
    assert blockers(states, "recomp") == [] and blockers(states, "native") == []
    assert gate_lines(states, "recomp") == ["Recomp: unlocked"]
    assert run_cli(n64_tree, "phase", "--unlock", "native") == 0
    assert run_cli(n64_tree, "phase", "--require", "4") == 0


def test_phase_zero_needs_a_dig(n64_tree: Tree) -> None:
    build_tree(n64_tree, dug=False)
    got = states_of(n64_tree)
    assert not got[0].done and "0 of 1 versions dug" in got[0].detail
    assert not got[1].done and got[1].detail.startswith("1 of 1 versions mapped")
    assert "Recomp unlocked no" in got[4].detail


def test_partial_code_keeps_recomp_shut(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    # every listed function compiles, yet the code unit holds 0x50 bytes and the functions cover 0x40
    build_tree(n64_tree, sizes=(0x30, 0x10), states=("fuzzy", "exact"))
    got = states_of(n64_tree)
    assert "100.00% of 2 functions and 80.00% of 80 code bytes" in got[1].detail
    assert not got[1].done
    assert got[4].detail == "Recomp unlocked no, Exact Native Port unlocked no"
    capsys.readouterr()
    assert run_cli(n64_tree, "phase", "--unlock", "recomp") == 1
    out = capsys.readouterr().out
    assert "Recomp: refused, the code is partial or unproven" in out and "phase 1 map: open" in out


def test_an_uncompiled_function_keeps_recomp_shut(n64_tree: Tree) -> None:
    build_tree(n64_tree, states=("exact", "unmatched"))
    got = states_of(n64_tree)
    assert "50.00% of 2 functions and 60.00% of 80 code bytes" in got[1].detail
    assert not got[1].done


def test_an_unmapped_unit_keeps_recomp_shut(n64_tree: Tree) -> None:
    build_tree(n64_tree, extra_units=(Unit("unmapped/main_80000450.s", "main", 0x80000460, 0x80000470, "code"),))
    got = states_of(n64_tree)
    assert "1 unmapped units" in got[1].detail and not got[1].done


def test_fuzzy_code_opens_recomp_but_not_the_native_port(n64_tree: Tree) -> None:
    build_tree(n64_tree, states=("fuzzy", "exact"), verified=False)
    got = states_of(n64_tree)
    assert got[1].done and got[2].done
    assert not got[3].done
    assert "50.00% of 2 functions exact" in got[3].detail
    assert got[4].detail == "Recomp unlocked yes, Exact Native Port unlocked no"
    states = list(got.values())
    assert blockers(states, "recomp") == []
    assert [b.split(":")[0] for b in blockers(states, "native")] == ["phase 3 proof"]


def test_a_hash_mismatch_keeps_proof_open(n64_tree: Tree) -> None:
    build_tree(n64_tree, verified=False)
    got = states_of(n64_tree)
    assert got[2].done and not got[3].done and "0 of 1 versions match their hash" in got[3].detail


OFFENDERS = {
    "raw filenames": ("src/game/sub_0040.c", "void Extra(void) { }\n"),
    "placeholders": ("src/game/extra.c", "void Extra(void) { func_80001234(); }\n"),
    "decompiler temps": ("src/game/extra.c", "void Extra(void) { s32 temp_a0; }\n"),
    "raw pointer offsets": ("src/game/extra.c", "void Extra(Actor *a) { x = *(s32 *)((u8 *)a + 0x10); }\n"),
    "local pad structs": ("src/game/extra.c", "struct Local { u8 pad04[4]; };\n"),
    "unit externs": ("src/game/extra.c", "extern int gScore;\n"),
    "pad accesses": ("src/game/extra.c", "void Extra(Actor *a) { a->pad04[0] = 1; }\n"),
}


@pytest.mark.parametrize("label", sorted(OFFENDERS))
def test_each_recreation_offender_alone_keeps_phase_two_open(n64_tree: Tree, label: str) -> None:
    build_tree(n64_tree)
    rel, text = OFFENDERS[label]
    write(n64_tree.root, rel, text)
    got = states_of(n64_tree)
    assert got[1].done and not got[2].done and not got[3].done and not got[4].done
    assert f"1 {label}" in got[2].detail
    assert got[4].detail == "Recomp unlocked yes, Exact Native Port unlocked no"


def test_a_missing_owner_include_and_a_duplicate_type_keep_phase_two_open(n64_tree: Tree) -> None:
    build_tree(n64_tree)
    write(n64_tree.root, "src/game/extra.c", "void Extra(void) {\n}\n", owned=False)
    got = states_of(n64_tree)
    assert not got[2].done and "1 missing owner includes" in got[2].detail
    build_tree(n64_tree)
    write(n64_tree.root, "include/game/a.h", "typedef struct { s32 x; } Vec;\n")
    write(n64_tree.root, "include/game/b.h", "typedef struct { s32 x; } Vec;\n")
    got = states_of(n64_tree)
    assert not got[2].done and "1 duplicate types" in got[2].detail


def test_a_budgeted_finding_still_keeps_phase_two_open(n64_tree: Tree) -> None:
    build_tree(n64_tree)
    write(n64_tree.root, "src/game/extra.c", "void Extra(void) { s32 var_s0; }\n")
    with open(n64_tree.root / "cakeunbake.toml", "a") as handle:
        handle.write('\n[guard.budget]\n"style.decompiler-temp" = 5\n')
    got = states_of(n64_tree)
    assert not got[2].done and "0 lint errors and 1 findings under budget" in got[2].detail


def test_a_placeholder_symbol_keeps_phase_two_open(n64_tree: Tree) -> None:
    build_tree(n64_tree, names=("func_80000400", "EnemyThink"))
    got = states_of(n64_tree)
    assert not got[2].done and "1 placeholders" in got[2].detail


def test_a_pending_recipe_step_keeps_phase_two_open(n64_tree: Tree) -> None:
    build_tree(n64_tree)
    recipe = n64_tree.root / "recipes" / "main.toml"
    append(recipe, Step("move", {"from": "game/player.c", "to": "game/hero.c"}))
    pending = phases(load(n64_tree.root), n64, [recipe])
    assert not pending[2].done and "1 steps pending" in pending[2].detail


def test_an_empty_source_tree_is_not_recreated(n64_tree: Tree) -> None:
    build_tree(n64_tree, source=None)
    got = states_of(n64_tree)
    assert not got[2].done and got[2].detail.startswith("0 source files")


def test_a_cheat_blocks_proof_even_under_budget(n64_tree: Tree) -> None:
    build_tree(n64_tree)
    write(n64_tree.root, "src/game/extra.c", 'void Extra(void) { __asm__("nop"); }\n')
    got = states_of(n64_tree)
    assert not got[2].done and not got[3].done and "1 cheats" in got[3].detail
    assert "1 lint errors and 0 findings under budget" in got[2].detail


def test_a_raw_filename_in_the_map_keeps_phase_two_open(n64_tree: Tree) -> None:
    build_tree(n64_tree, unit="code_80000400.c")
    got = states_of(n64_tree)
    assert got[1].done and not got[2].done and "1 raw filenames" in got[2].detail


# The touched function ratchet.


def git(root: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.test",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.test",
    }
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True, env=env)
    return done.stdout


def commit_all(root: Path) -> None:
    if not (root / ".git").exists():
        git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "base")


LEGACY_C = (
    "void Old(s32 arg0) {\n    s32 temp_a0 = arg0;\n    s32 var_s0 = temp_a0;\n}\n\n"
    "void Calm(void) {\n    int a = 1;\n}\n\n"
    "void Third(void) {\n}\n"
)


def legacy_tree(tree: Tree) -> Path:
    root = tree.root
    write(root, "src/game/legacy.c", LEGACY_C)
    with open(root / "cakeunbake.toml", "a") as handle:
        handle.write('\n[guard.budget]\n"style.decompiler-temp" = 99\n')
    (root / ".gitignore").write_text("build/\n.tmp/\n")
    commit_all(root)
    return root


def ratchet_of(root: Path, ref: str = "HEAD") -> list[str]:
    return [f.text() for f in ratchet(load(root), n64, ref)]


def test_the_ratchet_ignores_legacy_smells_it_does_not_grow(n64_tree: Tree) -> None:
    root = legacy_tree(n64_tree)
    assert ratchet_of(root) == []
    write(root, "src/game/legacy.c", LEGACY_C.replace("int a = 1;", "int a = 2;"))
    assert ratchet_of(root) == []
    # touching the smelly function without adding one passes: the legacy ones were already there
    write(root, "src/game/legacy.c", LEGACY_C.replace("var_s0 = temp_a0;", "var_s0 = temp_a0 + 1;"))
    assert ratchet_of(root) == []
    assert run_cli_at(root, "lint", "--diff", "HEAD") == 0


def test_the_ratchet_fails_a_new_smell_in_a_touched_function_despite_the_budget(
    n64_tree: Tree, capsys: pytest.CaptureFixture[str]
) -> None:
    root = legacy_tree(n64_tree)
    write(root, "src/game/legacy.c", LEGACY_C.replace("int a = 1;", "int a = 1;\n    s32 var_v0;"))
    out = ratchet_of(root)
    assert len(out) == 1
    assert out[0].startswith("src/game/legacy.c:")
    assert ": ratchet.style.decompiler-temp: function Calm gains 1 new " in out[0]
    capsys.readouterr()
    assert run_cli_at(root, "lint", "--diff", "HEAD") == 1
    text = capsys.readouterr().out
    assert "0 errors, 6 under budget" in text
    assert "ratchet: 1 touched function smells new since HEAD" in text
    # the plain lint still passes on the budget, so only the ratchet fails
    assert run_cli_at(root, "lint") == 0


def test_the_ratchet_counts_a_second_smell_in_an_already_smelly_function(n64_tree: Tree) -> None:
    root = legacy_tree(n64_tree)
    write(root, "src/game/legacy.c", LEGACY_C.replace("s32 temp_a0 = arg0;", "s32 temp_a0 = arg0; s32 temp_a1;"))
    out = ratchet_of(root)
    assert len(out) == 1 and "function Old gains 1 new style.decompiler-temp (was 5, now 6)" in out[0]


def test_the_ratchet_reads_a_new_cheat_and_a_new_placeholder(n64_tree: Tree) -> None:
    root = legacy_tree(n64_tree)
    body = 'void Third(void) {\n    __asm__("nop");\n    func_80001234();\n}'
    write(root, "src/game/legacy.c", LEGACY_C.replace("void Third(void) {\n}", body))
    found = sorted(o.split(": ")[1] for o in ratchet_of(root))
    assert found == ["ratchet.cheat.inline-asm", "ratchet.placeholder.func_"]


def test_the_ratchet_holds_a_new_function_and_a_new_file_to_zero(n64_tree: Tree) -> None:
    root = legacy_tree(n64_tree)
    write(root, "src/game/legacy.c", LEGACY_C + "\nvoid Fresh(void) {\n    s32 temp_a9;\n}\n")
    write(root, "src/game/sub_0040.c", "void Clean(void) {\n}\n")
    write(root, "src/game/untracked.c", "struct S { u8 pad04[4]; };\nvoid Clean2(void) {\n}\n")
    out = ratchet_of(root)
    rules = sorted((o.split(":")[0], o.split(": ")[1]) for o in out)
    assert rules == [
        ("src/game/legacy.c", "ratchet.style.decompiler-temp"),
        ("src/game/sub_0040.c", "ratchet.naming.raw-file"),
        ("src/game/untracked.c", "ratchet.style.local-pad-struct"),
    ]
    assert any("function Fresh" in o for o in out) and any("file gains" in o for o in out)


def test_the_ratchet_reads_a_staged_new_file_against_an_older_ref(n64_tree: Tree) -> None:
    root = legacy_tree(n64_tree)
    base = git(root, "rev-parse", "HEAD").strip()
    write(root, "src/game/more.c", "void More(void) {\n    s32 arg1;\n}\n")
    git(root, "add", "src/game/more.c")
    assert len(ratchet_of(root, base)) == 1
    commit_all(root)
    assert ratchet_of(root) == []
    assert len(ratchet_of(root, base)) == 1


def test_the_ratchet_refuses_an_unknown_ref_and_a_flag(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    root = legacy_tree(n64_tree)
    with pytest.raises(ProjectError, match="no-such-ref is not a commit"):
        ratchet_of(root, "no-such-ref")
    with pytest.raises(ProjectError, match="--output is not a commit"):
        ratchet_of(root, "--output")
    assert run_cli_at(root, "lint", "--diff", "no-such-ref") == 1
    assert "not a commit" in capsys.readouterr().err


# Organic headers: pad access, owner include, duplicate types and complete private structs.


def only(report_rules: list[str], rule: str) -> list[str]:
    return [r for r in report_rules if r == rule]


def test_pad_access_is_found_in_every_form() -> None:
    text = (
        "void F(Actor *a, Actor b) {\n"
        "    a->pad = 1;\n"
        "    x = b.pad_001C[2];\n"
        "    p = &a->gap_08;\n"
        "    y = a -> pad04;\n"
        "    z = b.gap;\n"
        "}\n"
    )
    assert [(h.line, h.text) for h in pad_access_hits(text)] == [
        (2, "pad"),
        (3, "pad_001C"),
        (4, "gap_08"),
        (5, "pad04"),
        (6, "gap"),
    ]
    clean = (
        'void F(Actor *a) { a->padding = 1; a->paddle = 2; a->gaps = 3; int pad = 1; puts("a->pad"); /* b.gap */ }\n'
    )
    assert pad_access_hits(clean) == []


def test_pad_access_is_a_lint_rule_for_sources_and_headers_with_a_budget(n64_tree: Tree) -> None:
    root = n64_tree.root
    write(root, "src/game/tick.c", "void Tick(Actor *a) { a->pad04[0] = 1; }\n")
    write(root, "include/game/mac.h", "#define PAD(a) ((a)->gap_08)\n")
    found = [(f.path, f.rule) for f in lint(load(root), n64).findings if f.rule == "style.pad-access"]
    assert found == [("include/game/mac.h", "style.pad-access"), ("src/game/tick.c", "style.pad-access")]
    with open(root / "cakeunbake.toml", "a") as handle:
        handle.write('\n[guard.budget]\n"style.pad-access" = 2\n')
    held = [f for f in lint(load(root), n64).findings if f.rule == "style.pad-access"]
    assert len(held) == 2 and not any(f.error for f in held)


def test_a_unit_that_defines_a_function_includes_its_owning_header(n64_tree: Tree) -> None:
    root = n64_tree.root
    write(root, "include/game/player.h", "void PlayerUpdate(void);\n")
    write(root, "src/game/player.c", "void PlayerUpdate(void) {\n}\n", owned=False)
    write(root, "src/game/enemy.c", "void EnemyThink(void) {\n}\n", owned=False)
    write(root, "src/game/boss.c", '#include "game/boss.h"\nvoid BossThink(void) {\n}\n', owned=False)
    write(root, "src/game/menu.c", "static void MenuDraw(void) {\n}\n", owned=False)
    write(root, "src/game/main.c", "int main(void) {\n    return 0;\n}\n", owned=False)
    write(root, "src/lib/sdk/pad.c", "void sdkPad(void) {\n}\n", owned=False)
    found = {f.path: f.message for f in lint(load(root), n64).findings if f.rule == "header.owner-include"}
    assert sorted(found) == ["src/game/enemy.c", "src/game/player.c"]
    assert "include player.h" in found["src/game/player.c"]
    assert "no owning header enemy.h exists" in found["src/game/enemy.c"]
    write(root, "src/game/player.c", '#include "player.h"\nvoid PlayerUpdate(void) {\n}\n', owned=False)
    after = [f.path for f in lint(load(root), n64).findings if f.rule == "header.owner-include"]
    assert after == ["src/game/enemy.c"]


def test_a_type_has_one_canonical_header(n64_tree: Tree) -> None:
    root = n64_tree.root
    write(root, "include/game/a.h", "typedef struct Actor {\n  s32 hp;\n} Actor;\ntypedef enum { Idle, Run } Mode;\n")
    write(root, "include/game/b.h", "struct Actor {\n  s32 hp;\n};\ntypedef void (*Hook)(void);\n")
    write(
        root,
        "include/game/c.h",
        "typedef s32 Mode;\ntypedef void (*Hook)(void);\nstruct Actor;\ntypedef struct Actor Fwd;\n",
    )
    write(root, "include/game/d.h", "struct Actor;\nstruct Other;\n")
    found = [(f.path, f.line, f.message.split(" ")[0]) for f in lint(load(root), n64).findings]
    dupes = sorted(x for x in found if x[2] in ("Actor", "Mode", "Hook"))
    assert [d for d in dupes if d[0] == "include/game/a.h"] == []
    assert ("include/game/b.h", 1, "Actor") in dupes and ("include/game/b.h", 4, "Hook") not in dupes
    assert ("include/game/c.h", 1, "Mode") in dupes and ("include/game/c.h", 2, "Hook") in dupes
    assert ("include/game/c.h", 4, "Fwd") not in dupes
    assert not any(f.path == "include/game/d.h" for f in lint(load(root), n64).findings)
    rules = [f.rule for f in lint(load(root), n64).findings]
    assert len(only(rules, "header.duplicate-type")) == 3


def test_duplicate_types_take_a_budget_and_skip_the_sdk(n64_tree: Tree) -> None:
    root = n64_tree.root
    write(root, "include/game/a.h", "typedef struct { s32 x; } Vec;\n")
    write(root, "include/game/b.h", "typedef struct { s32 x; } Vec;\n")
    write(root, "include/lib/sdk/c.h", "typedef struct { s32 x; } Vec;\n")
    with open(root / "cakeunbake.toml", "a") as handle:
        handle.write('\n[guard.budget]\n"header.duplicate-type" = 1\n')
    found = [f for f in lint(load(root), n64).findings if f.rule == "header.duplicate-type"]
    assert [(f.path, f.error) for f in found] == [("include/game/b.h", False)]


def test_a_complete_private_struct_is_allowed_and_a_padded_stub_is_not(n64_tree: Tree) -> None:
    root = n64_tree.root
    write(root, "src/game/tick.c", "typedef struct {\n  s32 a;\n  f32 b;\n} Pair;\nstatic Pair gPair;\n")
    write(root, "src/game/stub.c", "typedef struct {\n  s32 hp;\n  u8 pad_04[0x1C];\n} Partial;\n")
    write(root, "src/game/gap.cpp", "struct Gap {\n  u8 gap_00[8];\n  s32 x;\n};\n")
    found = sorted(f.path for f in lint(load(root), n64).findings if f.rule == "style.local-pad-struct")
    assert found == ["src/game/gap.cpp", "src/game/stub.c"]


def test_the_ratchet_holds_the_organic_header_rules(n64_tree: Tree) -> None:
    root = legacy_tree(n64_tree)
    write(root, "include/game/shape.h", "typedef struct { s32 x; } Shape;\n")
    commit_all(root)
    assert ratchet_of(root) == []
    # a touched function reaches for a pad field
    write(root, "src/game/legacy.c", LEGACY_C.replace("int a = 1;", "int a = a_.pad04[0];"))
    # a new unit without its owning header, and a second home for a type
    write(root, "src/game/fresh.c", "void Fresh(void) {\n}\n", owned=False)
    write(root, "include/game/shape2.h", "typedef struct { s32 y; } Shape;\n")
    found = sorted((o.split(":")[0], o.split(": ")[1]) for o in ratchet_of(root))
    assert found == [
        ("include/game/shape2.h", "ratchet.header.duplicate-type"),
        ("src/game/fresh.c", "ratchet.header.owner-include"),
        ("src/game/legacy.c", "ratchet.style.pad-access"),
    ]
    assert run_cli_at(root, "lint", "--diff", "HEAD") == 1


def test_the_ratchet_lets_a_legacy_unit_keep_what_it_already_lacks(n64_tree: Tree) -> None:
    root = n64_tree.root
    write(root, "src/game/old.c", "void OldOne(Actor *a) {\n    a->pad04[0] = 1;\n}\n", owned=False)
    write(root, "include/game/x.h", "typedef struct { s32 x; } Dup;\n")
    write(root, "include/game/y.h", "typedef struct { s32 x; } Dup;\n")
    commit_all(root)
    write(root, "src/game/old.c", "void OldOne(Actor *a) {\n    a->pad04[0] = 2;\n}\n", owned=False)
    write(root, "include/game/y.h", "typedef struct { s32 x; } Dup;\n#define Y 1\n")
    assert ratchet_of(root) == []
    # an owning include fixes the unit and a split pad in the header is additive
    write(root, "src/game/old.c", "void OldOne(Actor *a) {\n    a->hp = 2;\n}\n")
    assert ratchet_of(root) == []


# style.javadoc: the CakeUnbakeFramework docblock above every function definition.

GOOD = """/**
 * Moves the actor toward its goal.
 * @param actor the actor to move
 * @param[in] speed units per frame
 * @param[out] done set when the goal is reached
 * @param[in,out] count steps taken so far
 * @return the distance still left
 */
s32 ActorMove(Actor *actor, f32 speed, s32 *done, s32 count) {
    return 0;
}
"""
NO_DOC = "{} has no /** ... */ docblock right above it"


def javadoc_messages(n64_tree: Tree, text: str, rel: str = "src/game/doc.c") -> list[str]:
    write(n64_tree.root, rel, text, docs=False)
    return [f.message for f in lint(load(n64_tree.root), n64).findings if f.rule == "style.javadoc"]


def block(summary: str, *tags: str) -> str:
    return "/**\n" + "".join(f" * {line}\n" for line in (summary, *tags) if line) + " */\n"


def test_a_canonical_docblock_is_clean(n64_tree: Tree) -> None:
    assert javadoc_messages(n64_tree, GOOD) == []
    assert "style.javadoc" in RULES


def test_a_void_function_needs_no_return_and_empty_params_need_no_param(n64_tree: Tree) -> None:
    text = block("Ticks.") + "void Tick(void) {\n}\n\n" + block("Idles.") + "static void Idle() {\n}\n"
    assert javadoc_messages(n64_tree, text) == []
    pointer = block("Gets it.") + "void *Get(void) {\n    return 0;\n}\n"
    assert javadoc_messages(n64_tree, pointer) == ["Get docblock has no @return description"]


def test_a_missing_docblock_is_found_for_c_and_cpp(n64_tree: Tree) -> None:
    assert javadoc_messages(n64_tree, "void Bare(void) {\n}\n") == [NO_DOC.format("Bare")]
    cpp = javadoc_messages(n64_tree, "int Bare2(int a) {\n    return a;\n}\n", "src/game/doc2.cpp")
    assert NO_DOC.format("Bare2") in cpp


def test_a_plain_comment_does_not_satisfy_the_rule(n64_tree: Tree) -> None:
    for comment in ("/* Ticks. */", "// Ticks.", "/*\n * Ticks.\n */", "/**/"):
        got = javadoc_messages(n64_tree, f"{comment}\nvoid Tick(void) {{\n}}\n")
        assert got == [NO_DOC.format("Tick")], comment


def test_a_docblock_must_sit_immediately_above(n64_tree: Tree) -> None:
    text = block("Ticks.") + "int gCounter;\nvoid Tick(void) {\n}\n"
    assert javadoc_messages(n64_tree, text) == [NO_DOC.format("Tick")]


def test_an_empty_summary_is_refused(n64_tree: Tree) -> None:
    got = javadoc_messages(n64_tree, block("", "@return nothing") + "int F(void) {\n    return 0;\n}\n")
    assert got == ["F docblock has an empty summary"]
    assert javadoc_messages(n64_tree, "/** */\nvoid G(void) {\n}\n") == ["G docblock has an empty summary"]


def multi(*rows: str) -> str:
    return block("\n * ".join(rows))


def test_a_rambling_summary_is_refused(n64_tree: Tree) -> None:
    body = "void Tick(void) {\n}\n"
    four = multi(*[f"Line {n}." for n in range(4)])
    assert javadoc_messages(n64_tree, four + body) == []
    five = multi(*[f"Line {n}." for n in range(5)])
    assert javadoc_messages(n64_tree, five + body) == ["Tick docblock has a summary over 4 lines"]
    two = javadoc_messages(n64_tree, multi("One.", "", "Two.") + body)
    assert two == ["Tick docblock has a summary of more than one paragraph, put quirk context in an @note"]
    assert javadoc_messages(n64_tree, block("x" * 401) + body) == ["Tick docblock has a summary over 400 characters"]
    assert javadoc_messages(n64_tree, block("x" * 400) + body) == []


def test_a_concise_note_documents_a_retail_bug_and_a_long_one_fails(n64_tree: Tree) -> None:
    body = "void Tick(void) {\n}\n"
    note = block("Ticks the tag timer.", "@note Retail frag tag bug: the timer wraps and awards a tag.")
    assert javadoc_messages(n64_tree, note + body) == []
    two = block("Ticks the tag timer.", "@note Retail bug: the timer wraps.", "@note Hardware quirk: reads stall.")
    assert javadoc_messages(n64_tree, two + body) == []
    wall = block("Ticks the tag timer.", *["more prose"] * 4)
    assert javadoc_messages(n64_tree, wall + body) == ["Tick docblock has a summary over 4 lines"]
    long_note = block("Ticks.", "@note " + "x" * 600)
    assert javadoc_messages(n64_tree, long_note + body) == ["Tick docblock has an @note over 600 characters"]


def test_a_missing_or_blank_param_is_refused(n64_tree: Tree) -> None:
    body = "int Add(int a, int b) {\n    return a + b;\n}\n"
    text = block("Adds.", "@param a the first", "@return the sum") + body
    assert javadoc_messages(n64_tree, text) == ["Add docblock has no @param b description"]
    blank = block("Adds.", "@param a", "@param b the second", "@return the sum") + body
    assert javadoc_messages(n64_tree, blank) == ["Add docblock has no @param a description"]


def test_a_param_description_may_continue_on_the_next_line(n64_tree: Tree) -> None:
    text = (
        block("Adds.", "@param a the first", "  and more", "@return the sum") + "int Add(int a) {\n    return a;\n}\n"
    )
    assert javadoc_messages(n64_tree, text) == []


def test_an_unknown_or_mismatched_param_is_refused(n64_tree: Tree) -> None:
    text = block("Adds.", "@param x the first", "@return the sum") + "int Add(int a) {\n    return a;\n}\n"
    assert javadoc_messages(n64_tree, text) == ["Add docblock has no @param a description, @param x names no parameter"]
    extra = block("Ticks.", "@param ghost nothing") + "void Tick(void) {\n}\n"
    assert javadoc_messages(n64_tree, extra) == ["Tick docblock has @param ghost names no parameter"]


def test_a_missing_or_blank_return_is_refused(n64_tree: Tree) -> None:
    body = "int Get(void) {\n    return 1;\n}\n"
    assert javadoc_messages(n64_tree, block("Gets.") + body) == ["Get docblock has no @return description"]
    assert javadoc_messages(n64_tree, block("Gets.", "@return") + body) == ["Get docblock has no @return description"]
    assert javadoc_messages(n64_tree, block("Gets.", "@returns the one") + body) == []


def test_parameter_names_are_read_from_every_declarator_form() -> None:
    assert param_names("void") == [] and param_names("") == [] and param_names("...") == []
    assert param_names("const Foo *a, u8 b[4], void (*cb)(int, int), unsigned c, struct S *d") == [
        "a",
        "b",
        "cb",
        "c",
        "d",
    ]
    assert param_names("s32, Actor *") == []


def test_the_return_type_decides_the_return_tag() -> None:
    def value_of(src: str) -> bool:
        return returns_value(next(d for d in definitions(strip(src)) if d.body))

    assert not value_of("static void F(void) {}") and not value_of("static inline void F(void) {}")
    assert value_of("void *F(void) {}") and value_of("s32 F(void) {}") and value_of("static const char *F(void) {}")


def test_the_sdk_under_lib_is_left_alone(n64_tree: Tree) -> None:
    write(n64_tree.root, "src/lib/ultra/os/bare.c", "void osBare(int a) {\n}\n", docs=False)
    write(n64_tree.root, "src/game/bare.c", "void Bare(void) {\n}\n", docs=False)
    found = [f.path for f in lint(load(n64_tree.root), n64).findings if f.rule == "style.javadoc"]
    assert found == ["src/game/bare.c"]


def test_the_javadoc_rule_takes_a_budget_that_ratchets_to_zero(n64_tree: Tree) -> None:
    root = n64_tree.root
    two = "void Alpha(void) {\n}\nvoid Beta(void) {\n}\n"
    write(root, "src/game/a.c", two, docs=False)
    with open(root / "cakeunbake.toml", "a") as handle:
        handle.write('\n[guard.budget]\n"style.javadoc" = 2\n')
    held = lint(load(root), n64)
    assert [(f.rule, f.error) for f in held.findings if f.rule == "style.javadoc"] == [("style.javadoc", False)] * 2
    assert held.errors == []
    write(root, "src/game/a.c", two + "void Gamma(void) {\n}\n", docs=False)
    over = lint(load(root), n64)
    assert "budget.style.javadoc" in [f.rule for f in over.errors]
    assert len([f for f in over.errors if f.rule == "style.javadoc"]) == 3
    write(root, "src/game/a.c", two)
    toml = root / "cakeunbake.toml"
    toml.write_text(toml.read_text().replace('"style.javadoc" = 2', '"style.javadoc" = 0'))
    assert lint(load(root), n64).errors == []
    write(root, "src/game/a.c", two, docs=False)
    assert "budget.style.javadoc" in [f.rule for f in lint(load(root), n64).errors]


def test_the_ratchet_fails_a_touched_function_without_javadoc_despite_the_budget(n64_tree: Tree) -> None:
    root = n64_tree.root
    legacy = "void Old(void) {\n    int a = 1;\n}\n\nvoid Other(void) {\n    int b = 1;\n}\n"
    write(root, "src/game/old.c", legacy, docs=False)
    with open(root / "cakeunbake.toml", "a") as handle:
        handle.write('\n[guard.budget]\n"style.javadoc" = 99\n')
    (root / ".gitignore").write_text("build/\n.tmp/\n")
    commit_all(root)
    assert ratchet_of(root) == []
    write(root, "src/game/old.c", legacy.replace("int a = 1;", "int a = 2;"), docs=False)
    out = ratchet_of(root)
    assert len(out) == 1
    assert "ratchet.style.javadoc: function Old is touched and still has 1 style.javadoc" in out[0]
    assert run_cli_at(root, "lint", "--diff", "HEAD") == 1
    fixed = legacy.replace("void Old(void) {\n    int a = 1;", block("Does it.") + "void Old(void) {\n    int a = 2;")
    write(root, "src/game/old.c", fixed, docs=False)
    assert ratchet_of(root) == []
    assert run_cli_at(root, "lint", "--diff", "HEAD") == 0


def test_the_ratchet_holds_a_new_undocumented_function_and_file(n64_tree: Tree) -> None:
    root = n64_tree.root
    write(root, "src/game/old.c", "void Old(void) {\n}\n", docs=False)
    commit_all(root)
    write(root, "src/game/new.c", "void Fresh(void) {\n}\n", docs=False)
    out = ratchet_of(root)
    assert len(out) == 1 and "src/game/new.c" in out[0] and "function Fresh" in out[0]
