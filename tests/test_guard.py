from __future__ import annotations

from pathlib import Path

from conftest import Tree

from cakeunbake.guard.cheats import asm_hits, c_hits, taints
from cakeunbake.guard.lint import lint, matches_case
from cakeunbake.guard.source import definitions, strip
from cakeunbake.plugins.n64 import plugin as n64
from cakeunbake.project import load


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


def write(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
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
