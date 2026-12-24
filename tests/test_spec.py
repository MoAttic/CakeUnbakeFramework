"""The binary anatomy handbook: tag extraction, the mirrored Source tree, paired stems, the navbar and Related footer,
the overview picture and the hard drift gate."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from cakeunbake.cli import main
from cakeunbake.guard import spec, umbrella, wiki
from cakeunbake.guard.spec import (
    BEGIN,
    END,
    GENERATED,
    Overview,
    SpecError,
    behavior_findings,
    build_pages,
    check,
    check_pages,
    splice,
    standalone_sources,
    symbols,
    write_pages,
)

LINK = "https://example.org/map/"

ACTOR_H = """/**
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

ACTOR_C = """#include "game/actor.h"
#include <stdio.h>

/**
 * Moves the actor toward its goal.
 * @param actor the actor to move
 * @param[in] speed units per frame
 * @return the distance left
 * @behavior Steps the actor one frame toward its goal.
 * @invariant The distance never grows.
 * @bug The goal wraps at zero in retail.
 * @hazard The actor is read after it is freed.
 * @blob 0x1000 to 0x1040, the move table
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

AI_C = """#include "game/actor.h"

/**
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

LIB_C = "int ZlibInflate(void) {\n    return 0;\n}\n"

FILES = {
    "include/game/actor.h": ACTOR_H,
    "src/game/actor.c": ACTOR_C,
    "src/game/actor_ai.c": AI_C,
    "src/main.c": MAIN_C,
    "src/lib/zlib.c": LIB_C,
    "include/sdk/os.h": "int OsTick(void);\n",
}


def repo(root: Path, files: dict[str, str] | None = None) -> Path:
    """A port style repository: a root CMakeLists.txt and the include and src folders."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "CMakeLists.txt").write_text("project(x)\n")
    for rel, text in (FILES if files is None else files).items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return root


def generate(root: Path, overview: Overview | None = None) -> Path:
    out = root / "docs"
    write_pages(root, standalone_sources(root), out, overview)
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
    assert fn.doc.blobs == ["0x1000 to 0x1040, the move table"]
    assert fn.doc.notes == ["Retail quirk kept."]


def test_a_static_function_is_private_and_a_missing_docblock_is_empty() -> None:
    hidden = next(s for s in symbols(ACTOR_C, "src/game/actor.c") if s.name == "Hidden")
    assert not hidden.public and hidden.doc.empty


def test_a_function_after_a_branched_brace_keeps_its_symbol() -> None:
    text = "void Start(int a) {\n#ifdef A\n    if (a) {\n#else\n    if (!a) {\n#endif\n    }\n}\n" + MAIN_C
    assert [s.name for s in symbols(text, "src/a.c")] == ["Start", *(s.name for s in symbols(MAIN_C, "src/a.c"))]


def test_a_typedef_struct_and_an_enum_in_a_header() -> None:
    found = {s.name: s for s in symbols(ACTOR_H, "include/game/actor.h")}
    assert found["Actor"].kind == "struct" and found["Actor"].public
    assert found["Actor"].doc.hazards == ["The next pointer aliases the free list after ActorFree."]
    assert found["ActorKind"].kind == "enum" and not found["ActorKind"].public


def test_a_struct_in_a_source_file_is_private_and_a_union_in_a_header_is_public() -> None:
    assert not symbols("struct Local {\n    int a;\n};\n", "src/a.c")[0].public
    assert symbols("union Bits {\n    int a;\n};\n", "include/a.h")[0].public


def test_a_header_prototype_counts_only_with_a_docblock() -> None:
    bare = symbols("int Plain(void);\n", "include/a.h")
    doc = symbols("/** Says hi.\n * @behavior Says hi. */\nint Hi(void);\n", "include/a.h")
    assert bare == [] and [s.name for s in doc] == ["Hi"] and doc[0].prototype


def test_the_module_tag_is_gone_and_fails_fast(tmp_path: Path) -> None:
    root = repo(tmp_path / "r", {"src/a_unit.c": "/** @module Game/Unit: a unit. */\n" + MAIN_C})
    with pytest.raises(SpecError, match="carries @module, the tag is gone"):
        build_pages(root, standalone_sources(root))
    assert main(["--project", str(root), "spec", "--out", str(tmp_path / "o")]) == 1


# The mirrored code tree.


def test_a_header_and_a_source_with_one_stem_make_one_page(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    pages = build_pages(root, standalone_sources(root))
    assert [(p.root_dir, p.dirs, p.name, p.sources) for p in pages] == [
        ("src", (), "main", ["src/main.c"]),
        ("src", ("game",), "actor", ["include/game/actor.h", "src/game/actor.c"]),
        ("src", ("game",), "actor_ai", ["src/game/actor_ai.c"]),
    ]
    assert [p.relpath.as_posix() for p in pages] == ["src/main.md", "src/game/actor.md", "src/game/actor_ai.md"]


def test_an_uppercase_header_pairs_with_its_source(tmp_path: Path) -> None:
    root = repo(tmp_path / "r", {"include/game/actor.H": ACTOR_H, "src/game/actor.c": ACTOR_C})
    pages = build_pages(root, standalone_sources(root))
    assert [p.sources for p in pages] == [["include/game/actor.H", "src/game/actor.c"]]
    assert next(s for s in pages[0].symbols if s.name == "Actor").public


def test_lib_and_sdk_folders_are_skipped(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    text = "".join(p.read_text() for p in generate(root).rglob("*.md"))
    assert "ZlibInflate" not in text and "OsTick" not in text
    assert not any("lib" in r or "sdk" in r.lower() for r in rels(root / "docs"))


def test_deep_folders_and_casing_mirror_as_written(tmp_path: Path) -> None:
    root = repo(tmp_path / "r", {"Source/Ovl/ovlgame.c": MAIN_C, "Include/PR/os_cont.h": ACTOR_H})
    pages = build_pages(root, standalone_sources(root))
    assert [p.relpath.as_posix() for p in pages] == ["Include/PR/os_cont.md", "Source/Ovl/ovlgame.md"]


def test_one_stem_in_two_folders_keeps_exact_name_in_each_folder(tmp_path: Path) -> None:
    root = repo(tmp_path / "r", {"src/engine/draw.c": MAIN_C, "src/game/draw.c": AI_C})
    pages = build_pages(root, standalone_sources(root))
    assert [p.relpath.as_posix() for p in pages] == ["src/engine/draw.md", "src/game/draw.md"]
    assert [p.name for p in pages] == ["draw", "draw"]


def test_distinct_casing_or_underscores_in_one_folder_stay_distinct(tmp_path: Path) -> None:
    root = repo(tmp_path / "r", {"src/game/actor_ai.c": AI_C, "src/game/actorAi.c": MAIN_C})
    pages = build_pages(root, standalone_sources(root))
    assert [p.relpath.as_posix() for p in pages] == ["src/game/actorAi.md", "src/game/actor_ai.md"]


@pytest.mark.parametrize("stem", ["Home", "Header", "Blobs", "Meta"])
def test_a_root_unit_named_for_a_kept_page_fails_fast(tmp_path: Path, stem: str) -> None:
    root = repo(tmp_path / "r", {f"{stem}.c": MAIN_C})
    with pytest.raises(SpecError, match="a name the handbook keeps"):
        build_pages(root, [root / f"{stem}.c"])


def test_a_unit_without_symbols_gives_no_page(tmp_path: Path) -> None:
    root = repo(tmp_path / "r", {"src/empty.c": "int x;\n", "src/main.c": MAIN_C})
    assert [p.name for p in build_pages(root, standalone_sources(root))] == ["main"]


def test_the_spec_command_writes_the_anatomy(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    assert main(["--project", str(root), "spec"]) == 0
    out = root / "docs"
    assert rels(out) == [
        "Blobs/Blobs.md",
        "Header/Header.md",
        "Home.md",
        "_Sidebar.md",
        "src/game/actor.md",
        "src/game/actor_ai.md",
        "src/main.md",
    ]
    page = (out / "src/game/actor.md").read_text()
    assert "# actor\n" in page
    assert "Source: `include/game/actor.h`, `src/game/actor.c`" in page
    assert "## Data\n" in page and "## Functions\n" in page
    assert page.index("## Data") < page.index("### struct Actor") < page.index("## Functions")
    assert page.index("## Functions") < page.index("### ActorMove")
    assert "### ActorMove\n\n```c\nint *ActorMove(Actor *actor, float speed);\n```" in page
    assert "### enum ActorKind\n" in page and "### Hidden\n" in page
    assert "Behavior:\n\n- Steps the actor one frame toward its goal." in page
    assert "Original bug: The goal wraps at zero in retail." in page
    assert "Pointer hazard: The actor is read after it is freed." in page
    assert "- `speed`: units per frame" in page and "Returns: the distance left" in page
    assert "Note: Retail quirk kept." in page and "No docblock yet." in page
    assert all(p.read_text().endswith("\n") for p in out.rglob("*.md"))


def test_a_page_with_no_data_says_none(tmp_path: Path) -> None:
    page = (generate(repo(tmp_path / "r")) / "src/main.md").read_text()
    assert "## Data\n\nNone.\n\n## Functions\n\n### main" in page


# The navbar and the Related footer.


def test_the_navbar_links_prev_up_and_next_in_reading_order(tmp_path: Path) -> None:
    out = generate(repo(tmp_path / "r")) / "src"
    bars = {p.stem: p.read_text().splitlines()[2] for p in out.rglob("*.md")}
    assert bars == {
        "main": "Prev | [Up](../Home.md) | [Next](game/actor.md)",
        "actor": "[Prev](../main.md) | [Up](../../Home.md) | [Next](actor_ai.md)",
        "actor_ai": "[Prev](actor.md) | [Up](../../Home.md) | Next",
    }
    assert (out / "main.md").read_text().startswith(f"{GENERATED}\n\nPrev | [Up](../Home.md)")


def test_the_related_footer_comes_from_the_real_includes_and_the_blob_tags(tmp_path: Path) -> None:
    out = generate(repo(tmp_path / "r")) / "src"
    footer = "---\n\n## Related\n\n"
    actor = (out / "game/actor.md").read_text().split(footer)[1]
    assert (
        actor == "- Uses: none\n- Used By: [actor_ai](actor_ai.md)\n"
        "- Related Blobs: [Blobs](../../Blobs/Blobs.md#srcgameactor)\n"
    )
    ai = (out / "game/actor_ai.md").read_text().split(footer)[1]
    assert ai == "- Uses: [actor](actor.md)\n- Used By: none\n- Related Blobs: none\n"
    assert (out / "main.md").read_text().endswith("- Uses: none\n- Used By: none\n- Related Blobs: none\n")


def test_a_system_or_library_include_is_not_a_use(tmp_path: Path) -> None:
    text = '#include <stdio.h>\n#include "lib/zlib.h"\n#include "missing.h"\n' + MAIN_C
    root = repo(tmp_path / "r", {"src/main.c": text, "src/lib/zlib.c": LIB_C})
    assert [p.uses for p in build_pages(root, standalone_sources(root))] == [[]]


def test_a_relative_include_is_a_use(tmp_path: Path) -> None:
    root = repo(tmp_path / "r", {"src/game/actor.h": ACTOR_H, "src/game/ai.c": '#include "actor.h"\n' + AI_C})
    pages = {p.key: p for p in build_pages(root, standalone_sources(root))}
    assert pages["src/game/ai"].uses == ["src/game/actor"] and pages["src/game/actor"].used_by == ["src/game/ai"]


def test_the_blobs_page_links_each_tag_to_its_symbol(tmp_path: Path) -> None:
    out = generate(repo(tmp_path / "r"))
    blobs = (out / "Blobs/Blobs.md").read_text()
    assert (
        "## src/game/actor\n\n- [actor ActorMove](../src/game/actor.md#actormove): 0x1000 to 0x1040, the move table"
        in blobs
    )
    assert "Blobs" not in (out / "Header/Header.md").read_text()


def test_the_header_page_lists_each_header_with_its_symbols(tmp_path: Path) -> None:
    header = (generate(repo(tmp_path / "r")) / "Header/Header.md").read_text()
    assert "## include/game/actor.h\n\nPage: [actor](../src/game/actor.md)\n" in header
    assert "- [actor struct Actor](../src/game/actor.md#struct-actor): The state of one actor. Hazard:" in header
    assert "actor.c" not in header


def test_every_link_hits_a_real_heading(tmp_path: Path) -> None:
    import os
    import re

    out = generate(repo(tmp_path / "r"))
    pages = {p.relative_to(out).as_posix(): p.read_text() for p in out.rglob("*.md")}
    for rel, text in pages.items():
        for target, frag in re.findall(r"\]\(([^)\s#]+\.md)#([\w-]+)\)", text):
            resolved = os.path.normpath(os.path.join(os.path.dirname(rel), target)).replace(os.sep, "/")
            heads = [spec.anchor(h.lstrip("# ")) for h in pages[resolved].splitlines() if h.startswith("#")]
            assert frag in heads, (rel, resolved, frag)


def test_overloaded_names_get_distinct_anchors(tmp_path: Path) -> None:
    text = "/** a\n * @behavior a */\nint Dup(int a);\n/** b\n * @behavior b */\nint Dup(float b);\n"
    root = repo(tmp_path / "r", {"include/dup.h": text})
    page = build_pages(root, standalone_sources(root))[0]
    assert [s.anchor for s in page.symbols] == ["dup", "dup-1"]


# The home and the sidebar.


def test_the_generated_home_and_sidebar_read_top_to_bottom(tmp_path: Path) -> None:
    out = generate(repo(tmp_path / "r"))
    home = (out / "Home.md").read_text()
    assert home.startswith("# Home\n\n" + BEGIN + "\n## Anatomy\n") and home.endswith(END + "\n")
    assert home.split(BEGIN)[1].splitlines()[2:-1] == [
        "",
        "- [Header](Header/Header.md): every header and the symbols it declares.",
        "- [Blobs](Blobs/Blobs.md): every `@blob` tag of the code.",
        "",
        "### src",
        "",
        "- [main](src/main.md): 0 types, 1 function",
        "- game",
        "  - [actor](src/game/actor.md): 2 types, 3 functions",
        "  - [actor_ai](src/game/actor_ai.md): 0 types, 1 function",
    ]
    assert (out / "_Sidebar.md").read_text() == "\n".join(
        [
            BEGIN,
            "- [Header](Header/Header.md)",
            "- [Blobs](Blobs/Blobs.md)",
            "- src",
            "  - [main](src/main.md)",
            "  - game",
            "    - [actor](src/game/actor.md)",
            "    - [actor_ai](src/game/actor_ai.md)",
            END,
            "",
        ]
    )


def test_a_folder_lists_its_pages_before_its_sub_folders(tmp_path: Path) -> None:
    files = {
        "src/alpha/one.c": MAIN_C,
        "src/alpha/beta/two.c": AI_C,
        "src/alpha/zed.c": MAIN_C.replace("main", "other"),
    }
    side = (generate(repo(tmp_path / "r", files)) / "_Sidebar.md").read_text().splitlines()
    assert side[4:-1] == [
        "  - alpha",
        "    - [one](src/alpha/one.md)",
        "    - [zed](src/alpha/zed.md)",
        "    - beta",
        "      - [two](src/alpha/beta/two.md)",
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
    assert (out / "_Sidebar.md").read_text().startswith("- [Phases](Phases)\n\n" + BEGIN)
    before = {p: p.read_text() for p in out.rglob("*.md")}
    generate(root)
    assert {p: p.read_text() for p in out.rglob("*.md")} == before


def test_splice_is_stable() -> None:
    block = f"{BEGIN}\nx\n{END}\n"
    once = splice("# T\n", block, "")
    assert splice(once, block, "") == once
    assert splice(None, block, "# Home") == f"# Home\n\n{block}"


# The overview picture of a decomp.


def test_a_decomp_home_shows_a_clickable_overview_and_no_rom_map_heading(tmp_path: Path) -> None:
    overview = Overview(LINK, "us")
    out = generate(repo(tmp_path / "r"), overview)
    home = (out / "Home.md").read_text()
    assert f"[![Overview](Artifacts/overview-us.svg)]({LINK})" in home
    assert "ROM Map" not in home and "## Scope" not in home and "## Rules" not in home
    assert wiki.overview_links(home, LINK) == ["Artifacts/overview-us.svg"]
    svg = (out / "Artifacts/overview-us.svg").read_text()
    assert svg.startswith("<?xml") and GENERATED in svg and "<svg" in svg and "game" in svg
    assert check(tmp_path / "r", standalone_sources(tmp_path / "r"), overview=overview) == []


def test_a_port_has_no_overview_artifact(tmp_path: Path) -> None:
    out = generate(repo(tmp_path / "r"))
    assert not (out / "Artifacts").exists() and "Overview" not in (out / "Home.md").read_text()


def test_a_dropped_overview_is_stale_and_a_rewrite_deletes_it(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    out = generate(root, Overview(LINK, "us"))
    findings = check_pages(root, standalone_sources(root), out)
    assert {f.path for f in findings} == {"docs/Artifacts/overview-us.svg", "docs/Home.md"}
    write_pages(root, standalone_sources(root), out)
    assert not (out / "Artifacts").exists()


def test_a_new_version_replaces_the_overview(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    out = generate(root, Overview(LINK, "us"))
    generate(root, Overview(LINK, "jp"))
    assert rels(out / "Artifacts") == ["overview-jp.svg"]


# The drift gate.


def test_check_mode_fails_before_the_first_write_and_passes_after(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    assert main(["--project", str(root), "spec", "--check"]) == 1
    main(["--project", str(root), "spec"])
    assert main(["--project", str(root), "spec", "--check"]) == 0


def test_check_mode_writes_nothing(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    main(["--project", str(root), "spec", "--check"])
    assert not (root / "docs").exists()


def test_a_code_change_makes_the_docs_stale(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    out = generate(root)
    (root / "src/main.c").write_text(MAIN_C.replace("Runs the game loop.", "Runs the loop."))
    found = {f.path for f in check_pages(root, standalone_sources(root), out)}
    assert found == {"docs/src/main.md"}


def test_a_new_include_makes_the_footer_stale(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    out = generate(root)
    (root / "src/main.c").write_text('#include "game/actor.h"\n' + MAIN_C)
    found = {f.path for f in check_pages(root, standalone_sources(root), out)}
    assert found == {"docs/src/main.md", "docs/src/game/actor.md"}


def test_a_hand_edit_of_a_generated_page_is_stale(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    out = generate(root)
    page = out / "src/main.md"
    page.write_text(page.read_text() + "hand edit\n")
    assert [f.rule for f in check_pages(root, standalone_sources(root), out)] == ["spec.stale"]


def test_a_missing_generated_file_and_a_broken_block_are_stale(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    out = generate(root)
    (out / "Blobs/Blobs.md").unlink()
    home = out / "Home.md"
    home.write_text(home.read_text().replace(END, ""))
    found = {f.path for f in check_pages(root, standalone_sources(root), out)}
    assert found == {"docs/Blobs/Blobs.md", "docs/Home.md"}


def test_a_leftover_generated_page_is_stale_and_a_rewrite_deletes_it(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    out = generate(root)
    (out / "Data" / "Old").mkdir(parents=True)
    (out / "Data/Old/OldData.md").write_text(f"{GENERATED}\n\n# OldData\n")
    found = check_pages(root, standalone_sources(root), out)
    assert [(f.rule, f.path) for f in found] == [("spec.stale", "docs/Data/Old/OldData.md")]
    write_pages(root, standalone_sources(root), out)
    assert not (out / "Data").exists()


def test_a_rewrite_prunes_empty_folders(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    out = generate(root)
    (root / "src/game/actor_ai.c").unlink()
    (root / "src/game/actor.c").unlink()
    (root / "include/game/actor.h").unlink()
    write_pages(root, standalone_sources(root), out)
    assert not (out / "src/game").exists() and (out / "src/main.md").is_file()


def test_a_forged_marker_on_an_unwanted_page_is_stale(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    out = generate(root)
    (out / "Forged.md").write_text(f"{GENERATED}\n\nnot mine\n")
    assert [f.path for f in check_pages(root, standalone_sources(root), out)] == ["docs/Forged.md"]


def test_a_hand_written_page_is_never_stale(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    out = generate(root)
    (out / "Handoff.md").write_text("# Handoff\n\nA person MUST read this.\n")
    assert check_pages(root, standalone_sources(root), out) == []


def test_untracked_generated_files_fail_in_a_git_repository(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, capture_output=True)
    out = generate(root)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True, capture_output=True)
    assert check_pages(root, standalone_sources(root), out) == []
    subprocess.run(["git", "-C", str(root), "rm", "-q", "--cached", "docs/src/main.md"], check=True)
    found = check_pages(root, standalone_sources(root), out)
    assert [(f.rule, f.path) for f in found] == [("spec.untracked", "docs/src/main.md")]


def test_a_single_letter_stem_mirrors_as_written(tmp_path: Path) -> None:
    root = repo(tmp_path / "r", {"src/a.c": MAIN_C})
    out = generate(root)
    assert (out / "src/a.md").is_file()
    assert check_pages(root, standalone_sources(root), out) == []


def test_a_public_function_or_struct_without_behavior_is_a_finding(tmp_path: Path) -> None:
    root = repo(tmp_path / "r", {"src/main.c": MAIN_C.replace(" * @behavior Runs the game loop.\n", "")})
    found = behavior_findings(root, standalone_sources(root))
    assert [(f.rule, f.path) for f in found] == [("spec.behavior", "src/main.c:4")]


def test_private_functions_and_enums_need_no_behavior(tmp_path: Path) -> None:
    root = repo(
        tmp_path / "r", {"src/a_b.c": "static void Hidden(void) {\n}\n", "include/kind.h": "enum K {\n    A,\n};\n"}
    )
    assert behavior_findings(root, standalone_sources(root)) == []


def test_an_empty_behavior_tag_does_not_count(tmp_path: Path) -> None:
    root = repo(tmp_path / "r", {"src/main.c": MAIN_C.replace("@behavior Runs the game loop.", "@behavior")})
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


FINDING = (
    "# Actor Free Twice\n\nRetail frees an actor twice. "
    "See [actor](../src/game/actor.md) and [Blobs](../Blobs/Blobs.md).\n"
)


def test_findings_get_a_navbar_and_a_related_footer_around_the_hand_text(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    (root / "docs/Findings").mkdir(parents=True)
    (root / "docs/Findings/ActorFreeTwice.md").write_text(FINDING)
    (root / "docs/Findings/BadPointer.md").write_text("# Bad Pointer\n\nSee [Actor Free Twice](ActorFreeTwice.md).\n")
    out = generate(root)
    first = (out / "Findings/ActorFreeTwice.md").read_text()
    assert first.startswith(
        f"{spec.NAV_BEGIN}\nPrev | [Up](../Home.md) | [Next](BadPointer.md)\n{spec.NAV_END}\n\n# Actor Free"
    )
    assert (
        "- Uses: [actor](../src/game/actor.md)\n"
        "- Used By: [BadPointer](BadPointer.md)\n"
        "- Related Blobs: [Blobs](../Blobs/Blobs.md)\n" in first
    )
    second = (out / "Findings/BadPointer.md").read_text()
    assert "[Prev](ActorFreeTwice.md) | [Up](../Home.md) | Next" in second and "- Uses: none" in second
    assert "### Findings\n\n- [ActorFreeTwice](Findings/ActorFreeTwice.md)" in (out / "Home.md").read_text()
    assert "- Findings\n  - [ActorFreeTwice](Findings/ActorFreeTwice.md)" in (out / "_Sidebar.md").read_text()
    generate(root)
    assert (out / "Findings/ActorFreeTwice.md").read_text() == first
    assert check(root, standalone_sources(root)) == []


def test_a_finding_without_its_blocks_or_with_an_edited_footer_is_stale(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    (root / "docs/Findings").mkdir(parents=True)
    page = root / "docs/Findings/ActorFreeTwice.md"
    page.write_text(FINDING)
    assert "docs/Findings/ActorFreeTwice.md" in [
        f.path for f in check_pages(root, standalone_sources(root), root / "docs")
    ]
    generate(root)
    page.write_text(page.read_text().replace("- Uses: [actor](../src/game/actor.md)", "- Uses: none"))
    found = [f.path for f in check_pages(root, standalone_sources(root), root / "docs")]
    assert found == ["docs/Findings/ActorFreeTwice.md"]


def test_the_old_module_trees_are_never_written(tmp_path: Path) -> None:
    root = repo(tmp_path / "r")
    assert main(["--project", str(root), "spec"]) == 0
    assert not (root / "spec").exists() and not (root / "docs/Modules").exists()
    assert not (root / "docs/Data").exists() and not (root / "docs/Functions").exists()
