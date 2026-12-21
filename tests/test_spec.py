"""The code sourced handbook: tag extraction, the nested layout, the bug and hazard indexes and the hard drift gate."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from cakeunbake.cli import main
from cakeunbake.guard import spec, umbrella
from cakeunbake.guard.spec import (
    BEGIN,
    END,
    GENERATED,
    SpecError,
    behavior_findings,
    build_modules,
    check,
    check_pages,
    pascal,
    splice,
    standalone_sources,
    symbols,
    write_pages,
)

ACTOR_H = """/** @module Actors that move through the world. */

/**
 * The state of one actor.
 * @behavior Holds the position and the goal of one actor.
 * @invariant The goal is never null.
 * @hazard The next pointer aliases the free list after ActorFree.
 */
typedef struct Actor {
    int x;
    struct Actor *next;
} Actor;

/**
 * The kind of an actor.
 * @behavior Names the kinds.
 */
enum ActorKind {
    KIND_A,
    KIND_B,
};
"""

ACTOR_C = """/**
 * Moves the actor toward its goal.
 * @param actor the actor to move
 * @param[in] speed units per frame
 * @return the distance left
 * @behavior Steps the actor one frame toward its goal.
 * @invariant The distance never grows.
 * @bug The goal wraps at zero in retail.
 * @hazard The actor is read after it is freed.
 * @note Retail quirk kept.
 */
int *ActorMove(Actor *actor, float speed) {
    return 0;
}

/**
 * Frees the actor.
 * @behavior Releases the actor.
 * @bug Retail frees twice.
 */
void ActorFree(Actor *actor) {
}

static void Hidden(void) {
}
"""

AI_C = """/**
 * Picks a goal.
 * @behavior Chooses the goal of an actor.
 */
void ActorAiPick(void) {
}
"""

MAIN_C = """/**
 * Starts the game.
 * @behavior Runs the game loop.
 */
int main(void) {
    return 0;
}
"""


def repo(root: Path, files: dict[str, str] | None = None) -> Path:
    """A port style repository: a root CMakeLists.txt and a src folder."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "CMakeLists.txt").write_text("project(x)\n")
    put = (
        files
        if files is not None
        else {
            "src/game/actor.h": ACTOR_H,
            "src/game/actor.c": ACTOR_C,
            "src/game/actor_ai.c": AI_C,
            "src/main.c": MAIN_C,
        }
    )
    for rel, text in put.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return root


def generate(root: Path) -> Path:
    out = root / "docs"
    assert main(["--project", str(root), "spec", "--out", str(out)]) == 0
    return out


def rels(out: Path) -> list[str]:
    return sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())


# Tag extraction.


def test_a_function_reads_every_tag() -> None:
    fn = next(s for s in symbols(ACTOR_C, "src/game/actor.c") if s.name == "ActorMove")
    assert fn.kind == "function" and fn.public and fn.signature == "int *ActorMove(Actor *actor, float speed)"
    assert fn.doc.summary == "Moves the actor toward its goal."
    assert fn.doc.params == [("actor", "the actor to move"), ("speed", "units per frame")]
    assert fn.doc.returns == "the distance left"
    assert fn.doc.behaviors == ["Steps the actor one frame toward its goal."]
    assert fn.doc.invariants == ["The distance never grows."]
    assert fn.doc.bugs == ["The goal wraps at zero in retail."]
    assert fn.doc.hazards == ["The actor is read after it is freed."]
    assert fn.doc.notes == ["Retail quirk kept."]


def test_a_static_function_is_private_and_a_missing_docblock_is_empty() -> None:
    hidden = next(s for s in symbols(ACTOR_C, "src/game/actor.c") if s.name == "Hidden")
    assert not hidden.public and hidden.doc.behaviors == [] and hidden.doc.summary == ""


def test_a_typedef_struct_and_an_enum_in_a_header() -> None:
    found = {s.name: s for s in symbols(ACTOR_H, "src/game/actor.h")}
    assert set(found) == {"Actor", "ActorKind"}
    assert found["Actor"].kind == "struct" and found["Actor"].public
    assert found["Actor"].doc.behaviors == ["Holds the position and the goal of one actor."]
    assert found["Actor"].doc.invariants == ["The goal is never null."]
    assert found["Actor"].doc.hazards == ["The next pointer aliases the free list after ActorFree."]
    assert found["ActorKind"].kind == "enum" and not found["ActorKind"].public


def test_a_typedef_alias_and_an_anonymous_struct_take_the_alias() -> None:
    text = "typedef struct Tag {\n int a;\n} Alias;\ntypedef struct {\n int b;\n} Anon;\n"
    found = {s.name: s.signature for s in symbols(text, "a.h")}
    assert found == {"Tag": "struct Tag (typedef Alias)", "Anon": "struct Anon"}


def test_a_struct_in_a_source_file_is_private_and_a_union_in_a_header_is_public() -> None:
    assert [s.public for s in symbols("struct Local {\n int a;\n};\n", "a.c")] == [False]
    assert [(s.kind, s.public) for s in symbols("union U {\n int a;\n float b;\n};\n", "a.h")] == [("struct", True)]


def test_variables_and_returned_structs_are_not_type_definitions() -> None:
    text = "struct Foo bar = {0};\nstruct Foo *Make(void) {\n    return 0;\n}\n"
    assert [(s.kind, s.name) for s in symbols(text, "a.c")] == [("function", "Make")]


def test_extern_c_and_namespace_blocks_do_not_hide_symbols() -> None:
    text = (
        'extern "C" {\nvoid Inside(void) {\n}\nstruct Box {\n int a;\n};\n}\nnamespace n {\nvoid Spaced(void) {\n}\n}\n'
    )
    assert sorted(s.name for s in symbols(text, "a.h")) == ["Box", "Inside", "Spaced"]


def test_a_module_block_documents_no_symbol() -> None:
    text = (
        "/**\n * Makes it.\n * @module The maker unit.\n * @behavior Not for the function.\n */\nvoid Make(void) {\n}\n"
    )
    [fn] = symbols(text, "a.c")
    assert fn.doc.behaviors == [] and fn.doc.summary == ""
    assert spec.module_notes(text) == ["The maker unit. Makes it."]


# Names and layout.


@pytest.mark.parametrize(
    ("part", "name"),
    [("actor", "Actor"), ("actor_ai", "ActorAi"), ("actor-ai", "ActorAi"), ("actorAi", "ActorAi"), ("n64", "N64")],
)
def test_pascal_names(part: str, name: str) -> None:
    assert pascal(part) == name


@pytest.mark.parametrize("part", ["a", "3d", "x_y", ""])
def test_a_part_with_no_pascal_form_fails_fast(part: str) -> None:
    with pytest.raises(SpecError, match="no PascalCase form"):
        pascal(part)


def test_modules_nest_by_folder_and_merge_header_and_source(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    modules = build_modules(root, standalone_sources(root))
    assert [(m.layers, m.name, m.sources) for m in modules] == [
        ([], "Main", ["src/main.c"]),
        (["Game"], "GameActor", ["src/game/actor.c", "src/game/actor.h"]),
        (["Game"], "GameActorAi", ["src/game/actor_ai.c"]),
    ]
    assert [m.relpath.as_posix() for m in modules] == [
        "Modules/Main.md",
        "Modules/Game/GameActor.md",
        "Modules/Game/GameActorAi.md",
    ]


def test_deep_folders_nest_and_basenames_stay_unique(tmp_path: Path) -> None:
    root = repo(tmp_path / "r", {"src/engine/gfx/draw.c": MAIN_C, "src/game/gfx/draw.c": AI_C})
    modules = build_modules(root, standalone_sources(root))
    assert [m.relpath.as_posix() for m in modules] == [
        "Modules/Engine/Gfx/EngineGfxDraw.md",
        "Modules/Game/Gfx/GameGfxDraw.md",
    ]


def test_two_units_with_one_pascal_name_fail_fast(tmp_path: Path) -> None:
    root = repo(tmp_path / "r", {"src/game/actor_ai.c": AI_C, "src/game/actorAi.c": MAIN_C})
    with pytest.raises(SpecError, match="both become the page GameActorAi"):
        build_modules(root, standalone_sources(root))
    assert main(["--project", str(root), "spec", "--out", str(tmp_path / "o")]) == 1


def test_a_unit_named_for_a_kept_page_fails_fast(tmp_path: Path) -> None:
    root = repo(tmp_path / "r", {"src/home.c": MAIN_C})
    with pytest.raises(SpecError, match="a name the handbook keeps"):
        build_modules(root, standalone_sources(root))


def test_a_unit_without_symbols_or_module_block_gives_no_module(tmp_path: Path) -> None:
    root = repo(tmp_path / "r", {"src/empty.c": "int x;\n", "src/note.h": "/** @module Only a note. */\n"})
    assert [m.name for m in build_modules(root, standalone_sources(root))] == ["Note"]


def test_the_spec_command_writes_the_nested_tree(tmp_path: Path) -> None:
    out = generate(repo(tmp_path / "r"))
    assert rels(out) == [
        "Home.md",
        "Modules/Game/GameActor.md",
        "Modules/Game/GameActorAi.md",
        "Modules/Main.md",
        "OriginalBugs.md",
        "PointerHazards.md",
        "_Sidebar.md",
    ]
    page = (out / "Modules/Game/GameActor.md").read_text()
    assert page.startswith(f"{GENERATED}\n\n# GameActor\n")
    assert "Source: `src/game/actor.c`, `src/game/actor.h`" in page
    assert "Actors that move through the world." in page
    assert "## ActorMove\n\n```c\nint *ActorMove(Actor *actor, float speed);\n```" in page
    assert "## struct Actor\n" in page and "## enum ActorKind\n" in page and "## Hidden\n" in page
    assert "Behavior:\n\n- Steps the actor one frame toward its goal." in page
    assert "Invariants:\n\n- The distance never grows." in page
    assert "- `speed`: units per frame" in page and "Returns: the distance left" in page
    assert "Note: Retail quirk kept." in page and "No docblock yet." in page
    assert all(p.read_text().endswith("\n") for p in out.rglob("*.md"))


def test_the_default_out_folder_is_docs(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    assert main(["--project", str(root), "spec"]) == 0
    assert (root / "docs" / "Modules" / "Main.md").is_file()


def test_the_generated_home_and_sidebar_read_top_to_bottom(tmp_path: Path) -> None:
    out = generate(repo(tmp_path / "r"))
    home = (out / "Home.md").read_text()
    assert home.startswith("# Home\n\n" + BEGIN + "\n## Modules\n")
    assert home.endswith(END + "\n")
    assert home.split(BEGIN)[1].splitlines()[3:-1] == [
        "- [Original Bugs](OriginalBugs): every `@bug` tag of the code.",
        "- [Pointer Hazards](PointerHazards): every `@hazard` tag of the code.",
        "",
        "- [Main](Main): 1 function, 0 types",
        "- Game",
        "  - [GameActor](GameActor): 3 functions, 2 types",
        "  - [GameActorAi](GameActorAi): 1 function, 0 types",
    ]
    assert (out / "_Sidebar.md").read_text() == "\n".join(
        [
            BEGIN,
            "- [Original Bugs](OriginalBugs)",
            "- [Pointer Hazards](PointerHazards)",
            "- [Main](Main)",
            "- Game",
            "  - [GameActor](GameActor)",
            "  - [GameActorAi](GameActorAi)",
            END,
            "",
        ]
    )


def test_a_layer_lists_its_modules_before_its_sub_layers(tmp_path: Path) -> None:
    files = {
        "src/alpha/one.c": MAIN_C,
        "src/alpha/beta/two.c": AI_C,
        "src/alpha/zed.c": MAIN_C.replace("main", "other"),
    }
    out = generate(repo(tmp_path / "r", files))
    side = (out / "_Sidebar.md").read_text().splitlines()
    assert side[3:-1] == [
        "- Alpha",
        "  - [AlphaOne](AlphaOne)",
        "  - [AlphaZed](AlphaZed)",
        "  - Beta",
        "    - [AlphaBetaTwo](AlphaBetaTwo)",
    ]


def test_the_hand_written_part_of_home_and_the_sidebar_survives(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    out = root / "docs"
    out.mkdir()
    (out / "Home.md").write_text("# Mine\n\nHand text.\n\n" + BEGIN + "\nold\n" + END + "\n\nTail text.\n")
    (out / "_Sidebar.md").write_text("- [Phases](Phases)\n")
    generate(root)
    home = (out / "Home.md").read_text()
    assert home.startswith("# Mine\n\nHand text.\n\n" + BEGIN) and home.endswith(END + "\n\nTail text.\n")
    assert "old" not in home
    side = (out / "_Sidebar.md").read_text()
    assert side.startswith("- [Phases](Phases)\n\n" + BEGIN)
    before = {p: p.read_text() for p in out.rglob("*.md")}
    generate(root)
    assert {p: p.read_text() for p in out.rglob("*.md")} == before


def test_splice_is_stable() -> None:
    block = f"{BEGIN}\nx\n{END}\n"
    once = splice("# T\n", block, "")
    assert splice(once, block, "") == once
    assert splice(None, block, "# Home") == f"# Home\n\n{block}"


# Bug and hazard indexes.


def test_the_bug_index_links_the_module_page_and_the_symbol(tmp_path: Path) -> None:
    out = generate(repo(tmp_path / "r"))
    bugs = (out / "OriginalBugs.md").read_text().splitlines()
    assert bugs[0] == GENERATED
    assert bugs[2] == "# Original Bugs"
    assert bugs[6:] == [
        "- [GameActor ActorMove](GameActor#actormove): The goal wraps at zero in retail.",
        "- [GameActor ActorFree](GameActor#actorfree): Retail frees twice.",
    ]


def test_the_hazard_index_links_functions_and_structs(tmp_path: Path) -> None:
    out = generate(repo(tmp_path / "r"))
    hazards = (out / "PointerHazards.md").read_text().splitlines()
    assert hazards[6:] == [
        "- [GameActor ActorMove](GameActor#actormove): The actor is read after it is freed.",
        "- [GameActor struct Actor](GameActor#struct-actor): The next pointer aliases the free list after ActorFree.",
    ]
    page = (out / "Modules/Game/GameActor.md").read_text()
    assert "## struct Actor\n" in page and "## ActorMove\n" in page


def test_every_index_link_hits_a_real_heading(tmp_path: Path) -> None:
    out = generate(repo(tmp_path / "r"))
    for index in ("OriginalBugs.md", "PointerHazards.md"):
        for line in (out / index).read_text().splitlines():
            if not line.startswith("- ["):
                continue
            target = line.split("](")[1].split(")")[0]
            name, _, anchor = target.partition("#")
            page = next(out.rglob(f"{name}.md")).read_text()
            headings = [h[3:].lower().replace(" ", "-") for h in page.splitlines() if h.startswith("## ")]
            assert anchor in headings


def test_overloaded_names_get_distinct_anchors(tmp_path: Path) -> None:
    text = (
        "/**\n * Adds.\n * @behavior Adds ints.\n * @bug First.\n */\nint Add(int a) {\n    return a;\n}\n"
        "/**\n * Adds.\n * @behavior Adds floats.\n * @bug Second.\n */\nfloat Add(float a) {\n    return a;\n}\n"
    )
    out = generate(repo(tmp_path / "r", {"src/math.cpp": text}))
    bugs = (out / "OriginalBugs.md").read_text()
    assert "(Math#add): First." in bugs and "(Math#add-1): Second." in bugs


def test_an_empty_index_says_so(tmp_path: Path) -> None:
    out = generate(repo(tmp_path / "r", {"src/main.c": MAIN_C}))
    assert (out / "OriginalBugs.md").read_text().endswith("No `@bug` tag in the code yet.\n")
    assert (out / "PointerHazards.md").read_text().endswith("No `@hazard` tag in the code yet.\n")


# Drift.


def drift(root: Path) -> list[tuple[str, str]]:
    return [(f.rule, f.path) for f in check_pages(root, standalone_sources(root), root / "docs")]


def test_check_mode_fails_before_the_first_write_and_passes_after(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = repo(tmp_path / "r")
    assert main(["--project", str(root), "spec", "--check"]) == 1
    out = capsys.readouterr().out
    assert "docs/Modules/Main.md: spec.stale: the generated file is missing" in out
    assert out.strip().endswith("spec: 7 stale")
    generate(root)
    capsys.readouterr()
    assert main(["--project", str(root), "spec", "--check"]) == 0
    assert capsys.readouterr().out.strip() == "spec: 0 stale"


def test_check_mode_writes_nothing(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    main(["--project", str(root), "spec", "--check"])
    assert not (root / "docs").exists()


def test_a_code_change_makes_the_docs_stale(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    generate(root)
    (root / "src/main.c").write_text(MAIN_C.replace("Runs the game loop.", "Runs a different loop."))
    assert drift(root) == [("spec.stale", "docs/Modules/Main.md")]
    assert main(["--project", str(root), "spec", "--check"]) == 1


def test_a_new_bug_tag_makes_the_index_and_the_page_stale(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    generate(root)
    (root / "src/main.c").write_text(MAIN_C.replace(" * @behavior", " * @bug New bug.\n * @behavior"))
    assert drift(root) == [("spec.stale", "docs/Modules/Main.md"), ("spec.stale", "docs/OriginalBugs.md")]


def test_a_hand_edit_of_a_generated_page_is_stale(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    generate(root)
    page = root / "docs/Modules/Game/GameActor.md"
    page.write_text(page.read_text() + "\nHand note.\n")
    assert drift(root) == [("spec.stale", "docs/Modules/Game/GameActor.md")]


def test_a_missing_generated_file_and_a_broken_block_are_stale(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    out = generate(root)
    (out / "PointerHazards.md").unlink()
    (out / "Home.md").write_text("# Home\n")
    assert sorted(drift(root)) == [("spec.stale", "docs/Home.md"), ("spec.stale", "docs/PointerHazards.md")]


def test_a_leftover_generated_page_is_stale_and_a_rewrite_deletes_it(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    out = generate(root)
    (root / "src/main.c").unlink()
    found = drift(root)
    assert ("spec.stale", "docs/Modules/Main.md") in found
    lines = write_pages(root, standalone_sources(root), out)
    assert "spec: removed Modules/Main.md" in lines
    assert not (out / "Modules/Main.md").exists()
    assert drift(root) == []


def test_a_rewrite_prunes_empty_layer_folders(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    out = generate(root)
    (root / "src/game/actor.h").unlink()
    (root / "src/game/actor.c").unlink()
    (root / "src/game/actor_ai.c").unlink()
    write_pages(root, standalone_sources(root), out)
    assert not (out / "Modules/Game").exists()


def test_a_forged_marker_on_an_unwanted_page_is_stale(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    out = generate(root)
    (out / "Modules" / "Forged.md").write_text(f"{GENERATED}\n\nx\n")
    assert drift(root) == [("spec.stale", "docs/Modules/Forged.md")]


def test_a_hand_written_page_is_never_stale(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    out = generate(root)
    (out / "Phases.md").write_text("# Phases\n\nA page MUST stay.\n")
    assert drift(root) == []
    write_pages(root, standalone_sources(root), out)
    assert (out / "Phases.md").is_file()


def test_untracked_generated_files_fail_in_a_git_repository(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    generate(root)
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, capture_output=True)
    assert drift(root) == []
    (root / "docs/OriginalBugs.md").unlink()
    write_pages(root, standalone_sources(root), root / "docs")
    subprocess.run(["git", "-C", str(root), "rm", "-q", "--cached", "docs/OriginalBugs.md"], check=True)
    assert drift(root) == [("spec.untracked", "docs/OriginalBugs.md")]


def test_a_bad_name_is_a_finding_in_check_mode(tmp_path: Path) -> None:
    root = repo(tmp_path / "r", {"src/x_y.c": MAIN_C})
    assert [(f.rule, f.path) for f in check_pages(root, standalone_sources(root), root / "docs")] == [
        ("spec.name", "docs")
    ]


# Behavior coverage and the umbrella.


def test_a_public_function_or_struct_without_behavior_is_a_finding(tmp_path: Path) -> None:
    header = ACTOR_H.replace(" * @behavior Holds the position and the goal of one actor.\n", "")
    source = ACTOR_C.replace(" * @behavior Releases the actor.\n", "")
    root = repo(tmp_path / "r", {"src/game/actor.h": header, "src/game/actor.c": source})
    found = [(f.rule, f.path, f.message) for f in behavior_findings(root, standalone_sources(root))]
    assert found == [
        ("spec.behavior", "src/game/actor.c:20", "public function ActorFree has no @behavior docblock"),
        ("spec.behavior", "src/game/actor.h:8", "public struct Actor has no @behavior docblock"),
    ]


def test_private_functions_and_enums_need_no_behavior(tmp_path: Path) -> None:
    root = repo(tmp_path / "r", {"src/act.c": "static void Hidden(void) {\n}\nenum Kind {\n    K,\n};\n"})
    assert [m.name for m in build_modules(root, standalone_sources(root))] == ["Act"]
    assert behavior_findings(root, standalone_sources(root)) == []


def test_an_empty_behavior_tag_does_not_count(tmp_path: Path) -> None:
    text = "/**\n * Does it.\n * @behavior\n */\nvoid Do(void) {\n}\n"
    root = repo(tmp_path / "r", {"src/act.c": text})
    assert [f.rule for f in behavior_findings(root, standalone_sources(root))] == ["spec.behavior"]


def test_the_whole_gate_is_clean_after_a_write(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    generate(root)
    assert check(root, standalone_sources(root)) == []


def test_the_umbrella_runs_the_spec_guard_for_a_port(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    outcomes = {o.name: o for o in umbrella.run(root)}
    assert outcomes["spec"].skipped == ""
    assert {f.rule for f in outcomes["spec"].findings} == {"spec.stale"}
    generate(root)
    assert umbrella.run(root)[-1].name == "spec" and umbrella.run(root)[-1].findings == []
    (root / "src/main.c").write_text(MAIN_C.replace(" * @behavior Runs the game loop.\n", ""))
    rules = sorted(f.rule for f in {o.name: o for o in umbrella.run(root)}["spec"].findings)
    assert rules == ["spec.behavior", "spec.stale"]


def test_the_umbrella_skips_the_spec_guard_for_a_plain_tree(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "README.md").write_text("# x\n")
    assert main(["--project", str(tmp_path), "check"]) == 0
    assert "spec: skipped, neither a decomp nor a port repository" in capsys.readouterr().out


def test_check_exits_nonzero_on_drift_and_zero_when_the_spec_is_fresh(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = repo(tmp_path / "r")
    assert main(["--project", str(root), "check"]) == 1
    assert "spec.stale" in capsys.readouterr().out
    generate(root)
    main(["--project", str(root), "check"])
    assert "spec: 0 findings" in capsys.readouterr().out


def test_this_module_never_writes_the_removed_spec_folder(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    assert main(["--project", str(root), "spec"]) == 0
    assert not (root / "spec").exists()
