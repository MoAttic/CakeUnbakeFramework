"""A pad cannot hide behind a name, a field nobody reads needs its readers listed, and macros hide no assembly."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import Tree
from test_clean_exact import CLEAN_C, CLEAN_H, HEADER, SOURCE, build, graded, graded_tree
from test_guard import write

from cakeunbake.guard import lint as guard
from cakeunbake.guard.cheats import c_hits, clean_taints, header_pad_hits
from cakeunbake.guard.lint import lint
from cakeunbake.plugins.n64 import plugin as n64
from cakeunbake.project import load

__all__ = ["graded_tree"]

PAD_RULE = "structure.header-pad-struct"
ASM_RULE = "cheat.inline-asm"


def struct(field: str) -> str:
    return f"typedef struct Box {{\n    s32 health;\n    {field}\n}} Box;\n"


STEMS = ("unused", "unread", "pad", "padding", "gap", "unk", "unknown", "reserved", "dummy", "spacer", "filler")
SHAPES = ("{0}", "{1}", "m_{0}", "m_{1}", "_{0}", "{2}", "{0}4", "{0}_1C", "m_{1}2", "{0}C", "{0}Word", "{0}_word")


@pytest.mark.parametrize("stem", STEMS)
@pytest.mark.parametrize("shape", SHAPES)
def test_a_pad_name_is_a_hit_as_an_array_and_as_a_scalar(stem: str, shape: str) -> None:
    name = shape.format(stem, stem.capitalize(), stem.upper())
    for field in (f"u8 {name}[0x10];", f"s32 {name};", f"u32 {name} : 4;", f"s32 speed, {name};"):
        assert [(h.rule, h.line) for h in header_pad_hits(struct(field))] == [(PAD_RULE, 3)], field


@pytest.mark.parametrize(
    "field",
    [
        "void *unused;",
        "struct Item *reservedPointer1;",
        "void (*m_Unused)(void);",
        "s32 unusedAfterIndex;",
        "u8 unusedpad;",
        "u8 alignmentPadding;",
        "u8 slotPadding[3];",
        "u8 unreadBytes[12];",
        "Vec3 unknownVector;",
        "u8 padAfterViewport[0x20];",
        "u8 unused[2][4];",
        "s32 unused __attribute__((aligned(8)));",
    ],
)
def test_other_ways_to_write_a_pad_are_hits(field: str) -> None:
    assert [h.line for h in header_pad_hits(struct(field))] == [3]


@pytest.mark.parametrize(
    "field",
    [
        "s32 reservedCount;",
        "s32 unreadMessages;",
        "s32 unusedSlots;",
        "u32 reservedBytes;",
        "s32 padIndex;",
        "s32 padnum;",
        "s32 curpad;",
        "u32 paddr;",
        "s32 gapWidth;",
        "f32 padX, padY;",
        "Widget *pad;",
        "OSContPad pad;",
        "ListNode dummy;",
        "Widget *spacer;",
        "f32 fillColor[4];",
        "u8 joypad[4];",
        "char textBunker[16];",
        "s16 chunkCount;",
        "void (*callback)(s32 unused, void *reserved);",
        "void Reset(s32 unused);",
        "struct {\n        s32 next;\n    } _unused;",
    ],
)
def test_real_names_stay_clean(field: str) -> None:
    assert header_pad_hits(struct(field)) == []


def test_a_name_outside_a_struct_or_in_a_macro_is_not_a_field() -> None:
    assert header_pad_hits("extern s32 unused;\nvoid Run(s32 unused, s32 reserved);\n") == []
    assert header_pad_hits(struct("s32 speed;\n#define unused 4")) == []


def test_two_pads_on_one_line_are_two_hits_and_nested_ones_count_once() -> None:
    assert len(header_pad_hits(struct("u8 pad0[4]; s32 unused;"))) == 2
    assert [h.line for h in header_pad_hits(struct("struct {\n        s32 unused;\n    } inner;"))] == [4]


@pytest.mark.parametrize("field", ["s32 unused;", "s32 m_Unused;", "u8 unread[8];"])
def test_a_hidden_pad_demotes_an_exact_function(graded_tree: Tree, field: str) -> None:
    build(graded_tree, CLEAN_H.replace("    f32 speed;\n", f"    f32 speed;\n    {field}\n"), CLEAN_C)
    assert clean_taints(graded_tree.root, SOURCE) == {"PlayerUpdate": [PAD_RULE]}
    functions, percent = graded(graded_tree)
    assert functions["exact"] == 0 and functions["fuzzy"] == 1
    assert 99.0 <= percent < 100.0


def test_a_library_header_keeps_its_scalar_names(graded_tree: Tree) -> None:
    root = graded_tree.root
    text = "typedef struct Pfs {\n    s32 status;\n    u8 dummy;\n} Pfs;\n"
    (root / "include" / "lib").mkdir(parents=True)
    (root / "include" / "lib" / "pfs.h").write_text(text)
    build(graded_tree, CLEAN_H.replace("typedef", '#include "lib/pfs.h"\n\ntypedef', 1), CLEAN_C + "Pfs *g_pfs;\n")
    assert PAD_RULE not in {f.rule for f in lint(load(root), n64).findings}
    (root / SOURCE).write_text(CLEAN_C.replace("player->health = 3;", "player->health = sizeof(Pfs);"))
    assert clean_taints(root, SOURCE) == {}


# A byte array that nothing reads.

TAIL_H = CLEAN_H.replace("    f32 speed;\n", "    f32 speed;\n    u8 appearance[0x20];\n")


def mapped(tree: Tree) -> Path:
    """The tree with a map that has no unmapped unit left, so all of its code is source."""
    for table in (tree.root / "versions").glob("*/units.tsv"):
        table.write_text(table.read_text().replace("unmapped/", "src/"))
    return tree.root


def pads(root: Path) -> list[tuple[str, int, str]]:
    return [(f.path, f.line, f.message) for f in lint(load(root), n64).findings if f.rule == PAD_RULE]


def test_an_unread_byte_array_is_a_hit_and_demotes(graded_tree: Tree) -> None:
    build(graded_tree, TAIL_H, CLEAN_C)
    root = mapped(graded_tree)
    found = pads(root)
    assert [(path, line) for path, line, _ in found] == [(HEADER, 6)]
    assert "no code reads appearance" in found[0][2] and "@readers" in found[0][2]
    project = load(root)
    assert clean_taints(root, SOURCE, project.include, guard.tree_cache(project)) == {"PlayerUpdate": [PAD_RULE]}
    functions, _ = graded(graded_tree)
    assert functions["exact"] == 0 and functions["fuzzy"] == 1


def test_a_read_array_is_clean(graded_tree: Tree) -> None:
    build(graded_tree, TAIL_H, CLEAN_C.replace("player->health = 3;", "player->appearance[1] = 3;"))
    assert pads(mapped(graded_tree)) == []


@pytest.mark.parametrize(
    "comment",
    [
        "u8 appearance[0x20]; /* @readers PlayerUpdate */",
        "u8 appearance[0x20]; // @readers PlayerUpdate",
        "/** The look. @readers PlayerUpdate */\n    u8 appearance[0x20];",
        "// @readers PlayerUpdate\n    u8 appearance[0x20];",
    ],
)
def test_listed_readers_are_evidence(graded_tree: Tree, comment: str) -> None:
    build(graded_tree, TAIL_H.replace("u8 appearance[0x20];", comment), CLEAN_C)
    assert pads(mapped(graded_tree)) == []


@pytest.mark.parametrize(
    "comment",
    [
        "u8 appearance[0x20]; /* unused in the original */",
        "u8 appearance[0x20]; /* @readers NoSuchFunction */",
        "u8 appearance[0x20]; /* @readers PlayerUpdate, Elsewhere */",
        "s32 score; /* @readers PlayerUpdate */\n    u8 appearance[0x20];",
    ],
)
def test_a_reader_that_does_not_touch_the_struct_is_no_evidence(graded_tree: Tree, comment: str) -> None:
    source = CLEAN_C + "\n/**\n * Waits.\n */\nvoid Elsewhere(void) {\n}\n"
    build(graded_tree, TAIL_H.replace("u8 appearance[0x20];", comment), source)
    assert len(pads(mapped(graded_tree))) == 1


def test_listed_readers_do_not_excuse_a_pad_name(graded_tree: Tree) -> None:
    build(graded_tree, TAIL_H.replace("appearance[0x20];", "unused[0x20]; /* @readers PlayerUpdate */"), CLEAN_C)
    assert len(pads(mapped(graded_tree))) == 1


def test_nothing_is_called_unread_while_code_is_still_assembly(graded_tree: Tree) -> None:
    build(graded_tree, TAIL_H, CLEAN_C)
    root = mapped(graded_tree)
    assert len(pads(root)) == 1
    write(root, "src/game/stub.c", 'INCLUDE_ASM("asm", func_80000500);\n', owned=False)
    assert pads(root) == []
    (root / "src" / "game" / "stub.c").unlink()
    units = next((root / "versions").glob("*/units.tsv"))
    units.write_text(units.read_text().replace("src/", "unmapped/", 1))
    assert pads(root) == []


@pytest.mark.parametrize(
    ("header", "source"),
    [
        (TAIL_H, CLEAN_C + 'Player g_player = {1.0f, "look", 3};\n'),
        (TAIL_H.replace("typedef struct Player", "typedef union Player"), CLEAN_C),
        (TAIL_H.replace("u8 appearance", "f32 appearance"), CLEAN_C),
        (TAIL_H.replace("struct Player {", "struct _Player {").replace("u8 appear", "u8 _appear"), CLEAN_C),
        (CLEAN_H.replace("typedef", "typedef struct Row {\n    char label[8];\n} Row;\n\ntypedef", 1), CLEAN_C),
    ],
    ids=["written-out-data", "union", "not-bytes", "c-library", "unused-type"],
)
def test_arrays_that_hide_nothing_are_not_called_unread(graded_tree: Tree, header: str, source: str) -> None:
    build(graded_tree, header, source)
    assert pads(mapped(graded_tree)) == []


# Assembly that comes in through a macro.

MULTIPLY = '#define umul_ppmm(w1, w0, u, v) \\\n    __asm__("multu %2,%3" : "=l"(w0), "=h"(w1) : "d"(u), "d"(v))\n'


def test_a_macro_that_expands_to_assembly_is_a_hit_where_it_is_used() -> None:
    text = MULTIPLY + "void Mul(word a, word b) {\n    word hi, lo;\n    umul_ppmm(hi, lo, a, b);\n}\n"
    assert [(h.rule, h.line) for h in c_hits(text)] == [(ASM_RULE, 2), (ASM_RULE, 5)]


@pytest.mark.parametrize(
    "text",
    [
        '#define NOP asm("nop")\n#define WAIT(n) do { NOP; } while (n)\nvoid Run(void) {\n    WAIT(0);\n}\n',
        '#define ASM __asm__\nvoid Run(void) {\n\n    ASM("nop");\n}\n',
        '#ifdef A\n#define NOP() asm("nop")\n#endif\nvoid Run(void) { NOP(); }\n',
    ],
)
def test_nested_aliased_and_conditional_macros_are_followed(text: str) -> None:
    assert 4 in [h.line for h in c_hits(text) if h.rule == ASM_RULE]


@pytest.mark.parametrize(
    "text",
    [
        "#define MUL(a, b) ((a) * (b))\nvoid Run(void) {\n    MUL(1, 2);\n}\n",
        '#define MUL(a) f(a) /* asm("x") */\nvoid Run(void) {\n    MUL(1);\n}\n',
        '#define NAME "asm(x)"\nvoid Run(void) {\n    f(NAME);\n}\n',
    ],
)
def test_macros_without_assembly_are_clean(text: str) -> None:
    assert c_hits(text) == []


def test_a_macro_name_without_a_call_or_an_include_asm_stand_in_is_not_a_use() -> None:
    assert [h.line for h in c_hits('#define NOP() asm("nop")\ns32 NOP;\n')] == [1]
    stand_in = '#define INCLUDE_ASM(dir, name) __asm__(".include")\nINCLUDE_ASM("a", b);\n'
    assert [h.line for h in c_hits(stand_in)] == [1]


@pytest.mark.parametrize("where", ["source", "header", "nested header", "inline helper"])
def test_assembly_through_a_macro_demotes_an_exact_function(graded_tree: Tree, where: str) -> None:
    body = CLEAN_C.replace("player->health = 3;", "umul_ppmm(player->health, player->health, 1, 2);")
    header = CLEAN_H
    if where == "source":
        body = MULTIPLY + body
    elif where == "header":
        header = CLEAN_H.replace("typedef", MULTIPLY + "\ntypedef", 1)
    elif where == "nested header":
        (graded_tree.root / "include").mkdir(exist_ok=True)
        (graded_tree.root / "include" / "longlong.h").write_text(MULTIPLY)
        header = CLEAN_H.replace("typedef", '#include "longlong.h"\n\ntypedef', 1)
    else:
        helper = "static inline s32 Mul(s32 a) {\n    s32 hi, lo;\n    umul_ppmm(hi, lo, a, a);\n    return lo;\n}\n"
        middle = "static inline s32 Square(s32 a) {\n    return Mul(a);\n}\n"
        body = MULTIPLY + helper + middle + CLEAN_C.replace("= 3;", "= Square(3);")
    build(graded_tree, header, body)
    assert clean_taints(graded_tree.root, SOURCE)["PlayerUpdate"] == [ASM_RULE]
    found = {f.path for f in lint(load(graded_tree.root), n64).errors if f.rule == ASM_RULE}
    assert SOURCE in found
    functions, _ = graded(graded_tree)
    assert functions["exact"] == 0 and functions["fuzzy"] == 1


def test_a_plain_call_does_not_carry_the_cheat_of_the_function_it_calls(graded_tree: Tree) -> None:
    helper = "s32 Mul(s32 a) {\n    s32 hi, lo;\n    umul_ppmm(hi, lo, a, a);\n    return lo;\n}\n"
    build(graded_tree, CLEAN_H, MULTIPLY + helper + CLEAN_C.replace("= 3;", "= Mul(3);"))
    assert clean_taints(graded_tree.root, SOURCE) == {"Mul": [ASM_RULE]}
