"""The wiki guardrails: pages, the sync workflow, RFC 2119 wording, short sentences, no ranting and no filler."""

from __future__ import annotations

from pathlib import Path

import pytest

from cakeunbake.cli import main
from cakeunbake.guard import wiki
from cakeunbake.guard.spec import GENERATED
from cakeunbake.guard.wiki import SENTENCE_WORDS, blocks, check, sentences, words

GOOD = "# Rules\n\nA build MUST pass the tests. A build MUST NOT skip a gate.\n\n- A page SHOULD stay short.\n"
SYNC = "name: Wiki\njobs:\n  sync:\n    steps:\n      - run: push docs to the wiki\n"
ROOT = Path(__file__).resolve().parents[1]
BANNED = "exca" + "vate"


def seed(root: Path, page: str = GOOD) -> None:
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "Rules.md").write_text(page)
    (root / "docs" / "Meta.md").write_text(GOOD)
    (root / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
    (root / ".github" / "workflows" / "wiki-sync.yml").write_text(SYNC)


def found(root: Path) -> list[tuple[str, str]]:
    return [(f.rule, f.path) for f in check(root)]


def test_a_wiki_that_holds_every_rule_passes(tmp_path: Path) -> None:
    seed(tmp_path)
    assert check(tmp_path) == []


def test_an_empty_tree_has_no_pages_and_no_sync(tmp_path: Path) -> None:
    assert found(tmp_path) == [("wiki.pages", "docs"), ("wiki.meta", "docs/Meta.md"), ("wiki.sync", wiki.SYNC_WORKFLOW)]


def test_a_wiki_folder_is_refused(tmp_path: Path) -> None:
    seed(tmp_path)
    (tmp_path / "wiki").mkdir()
    (tmp_path / "wiki" / "Rules.md").write_text(GOOD)
    assert found(tmp_path) == [("wiki.folder", "wiki")]


@pytest.mark.parametrize(
    "name",
    [
        "build-caching.md",
        "Build-Caching.md",
        "build_notes.md",
        "buildCaching.md",
        "BUILDING.md",
        "NativeUIGfx.md",
        "_Footer.md",
    ],
)
def test_a_page_name_must_be_strict_pascal_case(tmp_path: Path, name: str) -> None:
    seed(tmp_path)
    (tmp_path / "docs" / name).write_text(GOOD)
    assert found(tmp_path) == [("wiki.filename", f"docs/{name}")]


@pytest.mark.parametrize("name", ["Phase4ShimRemoval.md", "NativeUiGfx.md", "Home.md", "_Sidebar.md", "Ab.md"])
def test_a_pascal_case_name_and_the_sidebar_pass(tmp_path: Path, name: str) -> None:
    seed(tmp_path)
    (tmp_path / "docs" / name).write_text(GOOD)
    assert [f for f in check(tmp_path) if f.rule == "wiki.filename"] == []


def test_a_nested_page_is_held_to_the_same_name_rule(tmp_path: Path) -> None:
    seed(tmp_path)
    (tmp_path / "docs" / "sub").mkdir()
    (tmp_path / "docs" / "sub" / "bad-name.md").write_text(GOOD)
    assert found(tmp_path) == [("wiki.filename", "docs/sub/bad-name.md")]


def test_the_meta_page_is_required(tmp_path: Path) -> None:
    seed(tmp_path)
    (tmp_path / "docs" / "Meta.md").unlink()
    assert found(tmp_path) == [("wiki.meta", "docs/Meta.md")]


def test_a_meta_page_under_the_old_name_is_no_meta_page(tmp_path: Path) -> None:
    seed(tmp_path)
    (tmp_path / "docs" / "Meta.md").rename(tmp_path / "docs" / ("Documentation" + "Meta.md"))
    assert found(tmp_path) == [("wiki.meta", "docs/Meta.md")]


def test_a_meta_page_in_a_subfolder_is_no_meta_page(tmp_path: Path) -> None:
    seed(tmp_path)
    (tmp_path / "docs" / "sub").mkdir()
    (tmp_path / "docs" / "Meta.md").rename(tmp_path / "docs" / "sub" / "Meta.md")
    assert found(tmp_path) == [("wiki.meta", "docs/Meta.md")]


def test_nested_pages_with_unique_basenames_pass(tmp_path: Path) -> None:
    seed(tmp_path)
    deep = tmp_path / "docs" / "Modules" / "Game" / "Actor"
    deep.mkdir(parents=True)
    (deep / "GameActorAi.md").write_text(GOOD)
    (tmp_path / "docs" / "Modules" / "Game" / "GameActor.md").write_text(GOOD)
    assert check(tmp_path) == []


def test_a_repeated_basename_across_subfolders_is_refused(tmp_path: Path) -> None:
    seed(tmp_path)
    for folder in ("One", "Two"):
        (tmp_path / "docs" / folder).mkdir()
        (tmp_path / "docs" / folder / "Same.md").write_text(GOOD)
    (tmp_path / "docs" / "Rules.md").write_text(GOOD)
    (tmp_path / "docs" / "Two" / "Rules.md").write_text(GOOD)
    out = [(f.rule, f.path, f.message) for f in check(tmp_path)]
    assert out == [
        ("wiki.unique", "docs/Two/Rules.md", "the basename Rules.md is also used by docs/Rules.md"),
        ("wiki.unique", "docs/Two/Same.md", "the basename Same.md is also used by docs/One/Same.md"),
    ]


def test_a_generated_page_skips_the_prose_rules_but_not_the_name_rules(tmp_path: Path) -> None:
    seed(tmp_path)
    sub = tmp_path / "docs" / "Modules"
    sub.mkdir()
    (sub / "GameActor.md").write_text(f"{GENERATED}\n\nThis is AMAZING! it must work?\n")
    assert check(tmp_path) == []
    (sub / "bad-name.md").write_text(f"{GENERATED}\n\nx\n")
    assert found(tmp_path) == [("wiki.filename", "docs/Modules/bad-name.md")]


@pytest.mark.parametrize("heading", ["# Scope", "## Rules", "### rules", "## Scope ##"])
def test_home_has_no_scope_or_rules_heading(tmp_path: Path, heading: str) -> None:
    seed(tmp_path)
    (tmp_path / "docs" / "Home.md").write_text(f"# Home\n\n{heading}\n\n- [Rules](Rules): the rules.\n")
    assert found(tmp_path) == [("wiki.home", "docs/Home.md:3")]


def test_home_keeps_other_headings_and_words(tmp_path: Path) -> None:
    seed(tmp_path)
    (tmp_path / "docs" / "Home.md").write_text(
        "# Home\n\n## Pages\n\n## Scoping notes\n\nThe rules and scope live in pages.\n"
    )
    assert check(tmp_path) == []


def test_home_links_the_rom_map_when_one_is_configured(tmp_path: Path) -> None:
    link = "https://example.org/map/"
    seed(tmp_path)
    (tmp_path / "docs" / "Home.md").write_text("# Home\n\n- [Rules](Rules): the rules.\n")
    assert [(f.rule, f.path) for f in check(tmp_path, link)] == [("wiki.home", "docs/Home.md")]
    assert check(tmp_path) == []
    (tmp_path / "docs" / "Home.md").write_text(f"# Home\n\n- [ROM Map]({link}): the map.\n")
    assert check(tmp_path, link) == []


def test_a_configured_rom_map_needs_a_home_page(tmp_path: Path) -> None:
    seed(tmp_path)
    assert [(f.rule, f.path) for f in check(tmp_path, "https://example.org/map/")] == [("wiki.home", "docs/Home.md")]


def test_the_banned_word_is_filler_in_a_page(tmp_path: Path) -> None:
    seed(tmp_path, f"{GOOD}\nWe {BANNED}d the tables.\n")
    assert found(tmp_path) == [("wiki.filler", "docs/Rules.md:7")]


def test_the_sync_workflow_must_name_the_wiki(tmp_path: Path) -> None:
    seed(tmp_path)
    (tmp_path / wiki.SYNC_WORKFLOW).write_text("name: Other\njobs: {}\n")
    assert [(f.rule, f.message) for f in check(tmp_path)] == [("wiki.sync", "the workflow does not name the wiki")]


def test_a_page_with_no_keyword_is_refused_but_the_index_pages_are_not(tmp_path: Path) -> None:
    seed(tmp_path, "# Rules\n\nA build passes the tests.\n")
    (tmp_path / "docs" / "Home.md").write_text("# Home\n\nPages live here.\n")
    (tmp_path / "docs" / "_Sidebar.md").write_text("- [Rules](Rules)\n")
    assert found(tmp_path) == [("wiki.keywords", "docs/Rules.md")]


@pytest.mark.parametrize("sentence", ["A build must pass.", "A build should pass.", "A build may pass."])
def test_a_lowercase_modal_is_refused(tmp_path: Path, sentence: str) -> None:
    seed(tmp_path, f"{GOOD}\n{sentence}\n")
    assert found(tmp_path) == [("wiki.imperative", "docs/Rules.md:7")]


@pytest.mark.parametrize("sentence", ["A build shall pass.", "A build SHALL pass."])
def test_shall_is_refused(tmp_path: Path, sentence: str) -> None:
    seed(tmp_path, f"{GOOD}\n{sentence}\n")
    assert found(tmp_path) == [("wiki.imperative", "docs/Rules.md:7")]


@pytest.mark.parametrize(
    "sentence",
    ["A build needs to pass.", "A build might pass.", "Perhaps a build passes.", "A build basically passes."],
)
def test_a_hedge_is_refused(tmp_path: Path, sentence: str) -> None:
    seed(tmp_path, f"{GOOD}\n{sentence}\n")
    assert [r for r, _ in found(tmp_path)] == ["wiki.imperative"]


def test_the_index_pages_may_use_plain_modals(tmp_path: Path) -> None:
    seed(tmp_path)
    (tmp_path / "docs" / "Home.md").write_text("# Home\n\nA reader may start here.\n")
    assert check(tmp_path) == []


def test_a_sentence_over_the_ceiling_is_refused(tmp_path: Path) -> None:
    ok = " ".join(["word"] * SENTENCE_WORDS) + "."
    bad = " ".join(["word"] * (SENTENCE_WORDS + 1)) + "."
    seed(tmp_path, f"{GOOD}\n{ok}\n")
    assert check(tmp_path) == []
    seed(tmp_path, f"{GOOD}\n{bad}\n")
    assert [(f.rule, f.path) for f in check(tmp_path)] == [("wiki.sentence", "docs/Rules.md:7")]
    assert "26 words" in check(tmp_path)[0].message


def test_two_short_sentences_are_not_one_long_one(tmp_path: Path) -> None:
    seed(tmp_path, GOOD + "\n" + " ".join(["word"] * 20) + ". " + " ".join(["word"] * 20) + ".\n")
    assert check(tmp_path) == []


def test_a_paragraph_over_the_ceiling_is_refused(tmp_path: Path) -> None:
    paragraph = " ".join(["Ten words make up this short sentence here, and no more."] * 13)
    seed(tmp_path, f"{GOOD}\n{paragraph}\n")
    assert [(f.rule, f.path) for f in check(tmp_path)] == [("wiki.sentence", "docs/Rules.md:7")]
    assert "a paragraph of" in check(tmp_path)[0].message


@pytest.mark.parametrize(
    "text", ["Fix this now!", "Why does this fail?", "Wait for it...", "Wait for it…", "This is TERRIBLE."]
)
def test_ranting_is_refused(tmp_path: Path, text: str) -> None:
    seed(tmp_path, f"{GOOD}\n{text}\n")
    assert {r for r, _ in found(tmp_path)} == {"wiki.rambling"}


def test_a_known_acronym_is_not_shouting(tmp_path: Path) -> None:
    seed(tmp_path, f"{GOOD}\nA JSON file and a TOML file name each ROM and each MIPS word.\n")
    assert check(tmp_path) == []


@pytest.mark.parametrize(
    "word",
    [
        "delve",
        "leverage",
        "seamless",
        "robust",
        "comprehensive",
        "cutting-edge",
        "game-changing",
        "blazingly",
        "furthermore",
    ],
)
def test_filler_and_hype_are_refused(tmp_path: Path, word: str) -> None:
    seed(tmp_path, f"{GOOD}\nA {word} build is here.\n")
    assert found(tmp_path) == [("wiki.filler", "docs/Rules.md:7")]


def test_filler_phrases_and_headings_are_read(tmp_path: Path) -> None:
    seed(tmp_path, "# A Robust Guide\n\nA build MUST pass. It's worth noting that tests exist.\n")
    assert sorted(f.path for f in check(tmp_path)) == ["docs/Rules.md:1", "docs/Rules.md:3"]


def test_code_and_links_are_not_read_as_prose(tmp_path: Path) -> None:
    page = (
        f"{GOOD}\n```\nthis must be fine! really? robust...\n```\n\n"
        "Run `cakeunbake check --robust` first. See [the page](https://example.org/a?b=c!d).\n"
    )
    seed(tmp_path, page)
    assert check(tmp_path) == []


def test_blocks_keep_true_line_numbers() -> None:
    text = "# Title\n\nFirst para\nsecond line.\n\n- item one\n- item two\n\n"
    text += "```\ncode\n```\n<!-- note\nhidden -->\nLast.\n"
    assert blocks(text) == [(3, "First para second line."), (6, "item one"), (7, "item two"), (14, "Last.")]


def test_sentences_and_words() -> None:
    assert sentences("One two. Three four five. Six.") == ["One two.", "Three four five.", "Six."]
    assert words("A build's output-file is 12 bytes.") == 6


def test_only_tracked_pages_are_read_in_a_repository(tmp_path: Path) -> None:
    import subprocess

    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True, capture_output=True)
    seed(tmp_path)
    (tmp_path / "docs" / "Draft.md").write_text("# Draft\n\nThis is AMAZING!\n")
    subprocess.run(
        ["git", "-C", str(tmp_path), "add", "docs/Rules.md", "docs/Meta.md", ".github"], check=True, capture_output=True
    )
    assert check(tmp_path) == []
    subprocess.run(["git", "-C", str(tmp_path), "add", "docs/Draft.md"], check=True, capture_output=True)
    assert {r for r, _ in found(tmp_path)} >= {"wiki.rambling", "wiki.filler"}


@pytest.mark.parametrize("name", ["Handoff.md", "Meta.md", "CodeSourcedHandbook.md"])
def test_the_normative_pages_of_this_repository_obey_every_wiki_rule(name: str) -> None:
    page = ROOT / "docs" / name
    assert wiki.page_findings(ROOT, page) == []
    assert "MUST NOT" in page.read_text()


def test_this_repository_docs_folder_holds_the_layout_rules() -> None:
    files = sorted(p for p in (ROOT / "docs").rglob("*") if p.is_file())
    found = wiki.pages(ROOT, files)
    assert wiki.layout_findings(ROOT, files, found, "") == []
    links = (ROOT / "docs" / "_Sidebar.md").read_text()
    for page in found:
        if page.name != "_Sidebar.md":
            assert f"({page.stem})" in links, page.name


def test_check_runs_the_wiki_guard_for_a_decomp_or_a_port(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "CMakeLists.txt").write_text("project(x)\n")
    seed(tmp_path, "# Rules\n\nThis is AMAZING!\n")
    assert main(["--project", str(tmp_path), "check"]) == 1
    out = capsys.readouterr().out
    assert "wiki.keywords" in out and "wiki.filler" in out and "wiki.rambling" in out
    assert "wiki: 4 findings" in out
