"""The decomp README guard: the canonical README passes and every ad hoc README fails with a clear finding."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from conftest import Tree, seed_n64_build, seed_n64_map
from conftest import run as run_n64
from test_readme_golden import render

from cakeunbake.cli import main
from cakeunbake.guard import readme, umbrella
from cakeunbake.guard.readme import KOFI, check

GOLDEN = (Path(__file__).parent / "golden" / "decomp-readme.golden").read_text(encoding="utf-8")
CARD = GOLDEN[GOLDEN.index('<p align="center">\n  <a href=') : GOLDEN.index("## Progress")]


def seed(root: Path, text: str = GOLDEN) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "README.md").write_text(text, encoding="utf-8")
    return root


def rules(text: str, tmp_path: Path) -> list[str]:
    return [f.rule for f in check(seed(tmp_path / "r", text))]


def test_the_canonical_readme_passes(tmp_path: Path) -> None:
    assert check(seed(tmp_path)) == []


def test_the_canonical_readme_passes_without_the_restoration_card_or_the_badge(tmp_path: Path) -> None:
    plain = GOLDEN.replace(CARD, "")
    assert check(seed(tmp_path / "a", plain)) == []
    assert check(seed(tmp_path / "b", plain.replace(KOFI + "\n\n", ""))) == []


def test_the_canonical_readme_passes_without_an_overview_image(tmp_path: Path) -> None:
    lines = [x for x in GOLDEN.splitlines(keepends=True) if "overview-" not in x]
    assert check(seed(tmp_path, "".join(lines).replace("</pre>\n\n\n", "</pre>\n\n"))) == []


def test_the_real_dependencies_and_one_version_pass(tmp_path: Path) -> None:
    one = GOLDEN[: GOLDEN.index("| eu (")] + GOLDEN[GOLDEN.index("<!-- /progress -->") :]
    pre = one[one.index("<pre><code>all") : one.index("</pre>") + 6]
    kept = "<br>".join(x for x in pre.split("<br>") if "<code>all" in x or "<code>de " in x) + "</pre>"
    assert check(seed(tmp_path, one.replace(pre, kept))) == []


def test_a_missing_readme_is_a_finding(tmp_path: Path) -> None:
    assert [(f.rule, f.path) for f in check(tmp_path)] == [("readme.file", "README.md")]


def test_a_title_that_does_not_end_in_decompilation_fails(tmp_path: Path) -> None:
    assert "readme.title" in rules(GOLDEN.replace("Rage Wars decompilation", "Rage Wars"), tmp_path)


def test_an_intro_that_names_another_title_or_has_another_shape_fails(tmp_path: Path) -> None:
    other = GOLDEN.replace("decompilation of *Turok: Rage Wars*", "decompilation of *Other*")
    assert rules(other, tmp_path / "a") == ["readme.intro"]
    free = GOLDEN.replace("A matching decompilation of *Turok: Rage Wars* for the Nintendo 64.", "Work in progress.")
    assert rules(free, tmp_path / "b") == ["readme.intro"]


def test_a_missing_or_reworded_notice_fails(tmp_path: Path) -> None:
    assert "readme.notice" in rules(GOLDEN.replace("contains no game content", "has no assets"), tmp_path)


def test_a_wrong_badge_fails(tmp_path: Path) -> None:
    assert rules(GOLDEN.replace("ko-fi.com/moalawi", "ko-fi.com/other"), tmp_path) == ["readme.badge"]


def test_a_stray_block_between_the_notice_and_progress_fails(tmp_path: Path) -> None:
    assert rules(GOLDEN.replace("## Progress", "Some extra words.\n\n## Progress", 1), tmp_path) == [
        "readme.restoration"
    ]


@pytest.mark.parametrize("name", ["Status", "Setup", "Commands", "Layout"])
def test_an_extra_top_level_section_fails(tmp_path: Path, name: str) -> None:
    found = check(seed(tmp_path, GOLDEN + f"## {name}\n\nText.\n"))
    assert [f.rule for f in found] == ["readme.sections"]
    assert f"`{name}`" in found[0].message


def test_sections_out_of_order_fail(tmp_path: Path) -> None:
    swapped = (
        GOLDEN.replace("## License", "## Tmp")
        .replace("## Dependencies", "## License")
        .replace("## Tmp", "## Dependencies")
    )
    assert "readme.sections" in rules(swapped, tmp_path)


def test_a_missing_section_is_named(tmp_path: Path) -> None:
    found = check(seed(tmp_path, GOLDEN[: GOLDEN.index("## License")]))
    assert any("`## License` section is missing" in f.message for f in found)


def test_a_subheader_fails_with_its_line(tmp_path: Path) -> None:
    found = check(seed(tmp_path, GOLDEN.replace("## Progress\n", "## Progress\n\n### Details\n")))
    assert [f.rule for f in found if f.rule == "readme.heading"] == ["readme.heading"]
    assert any(f.path.startswith("README.md:") for f in found)


def test_progress_without_markers_fails(tmp_path: Path) -> None:
    assert "readme.progress" in rules(GOLDEN.replace("<!-- progress -->\n", ""), tmp_path)


def test_a_progress_row_in_another_format_fails(tmp_path: Path) -> None:
    assert "readme.progress" in rules(GOLDEN.replace("100.00%", "done"), tmp_path)


def test_a_version_table_with_a_missing_row_fails(tmp_path: Path) -> None:
    broken = GOLDEN.replace("<br><code>blobs     [████████████████████]  100.00%  6,987,676 of 6,987,676</code>", "")
    assert any("table of `de`" in f.message for f in check(seed(tmp_path, broken)))


def test_a_version_table_without_the_sha256_fails(tmp_path: Path) -> None:
    assert "readme.progress" in rules(GOLDEN.replace("SHA256 `9dc4", "SHA 256 `9dc4"), tmp_path)


def test_a_pipe_table_of_many_columns_fails(tmp_path: Path) -> None:
    ad_hoc = GOLDEN.replace("|---|\n| <pre><code>code", "|---|---|\n| <pre><code>code", 1)
    assert "readme.progress" in rules(ad_hoc, tmp_path)


def test_a_table_count_that_differs_from_the_rows_fails(tmp_path: Path) -> None:
    cut = GOLDEN[: GOLDEN.index("| us-rev1 (")] + GOLDEN[GOLDEN.index("<!-- /progress -->") :]
    assert any("versions but" in f.message for f in check(seed(tmp_path, cut)))


def test_development_section_is_rejected(tmp_path: Path) -> None:
    extra = GOLDEN.replace(
        "## License", "## Development & Contributions\n\nSee [CONTRIBUTING.md](CONTRIBUTING.md).\n\n## License"
    )
    assert rules(extra, tmp_path) == ["readme.sections"]


def test_a_license_that_is_not_cc0_fails(tmp_path: Path) -> None:
    assert rules(GOLDEN.replace("[CC0 1.0](LICENSE)", "MIT"), tmp_path) == ["readme.license"]


def test_dependencies_without_markers_or_with_prose_fail(tmp_path: Path) -> None:
    assert rules(GOLDEN.replace("<!-- dependencies -->\n", ""), tmp_path / "a") == ["readme.dependencies"]
    assert rules(GOLDEN.replace("- [abumas]", "Also [abumas]"), tmp_path / "b") == ["readme.dependencies"]


def test_an_ad_hoc_readme_reports_many_findings(tmp_path: Path) -> None:
    adhoc = "# My Game\n\nSome words.\n\n## Status\n\nDone.\n\n## Setup\n\nRun it.\n"
    found = rules(adhoc, tmp_path)
    assert found[0] == "readme.title"
    assert "readme.sections" in found


def test_the_generated_readme_passes_the_guard(tmp_path: Path) -> None:
    assert check(seed(tmp_path, render())) == []


def test_the_umbrella_runs_the_readme_guard_for_a_decomp_and_skips_a_port(tmp_path: Path) -> None:
    decomp = seed(tmp_path / "d")
    (decomp / "cakeunbake.toml").write_text("")
    assert umbrella.detect(decomp).decomp
    port = tmp_path / "p"
    port.mkdir()
    (port / "CMakeLists.txt").write_text("project(x)\n")
    skipped = next(o for o in umbrella.run(port) if o.name == "readme")
    assert skipped.skipped == "no cakeunbake.toml, not a decomp repository"


def test_the_check_command_names_readme_skipped_on_a_plain_tree(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "README.md").write_text("# x\n")
    assert main(["--project", str(tmp_path), "check"]) == 0
    assert "readme: skipped, no cakeunbake.toml, not a decomp repository" in capsys.readouterr().out


def test_the_badge_constant_is_the_one_line_the_generator_writes() -> None:
    assert GOLDEN.startswith(readme.KOFI + "\n\n# ")


def test_disc_dump_notice_and_linked_overview_svg_pass(tmp_path: Path) -> None:
    disc = GOLDEN.replace("cartridge dump.", "disc dump.").replace("overview-us-rev1.svg", "Overview.svg")
    assert check(seed(tmp_path, disc)) == []


def test_unlinked_overview_image_without_website_link_fails(tmp_path: Path) -> None:
    bare = GOLDEN.replace(
        '<a href="https://itsmo.me/attic/cake-unbake/nrw/"><img src="Docs/overview-us-rev1.svg" width="720"></a>',
        '<img src="docs/Artifacts/Overview.svg" width="720">',
    )
    assert rules(bare, tmp_path) == ["readme.progress"]


def reported(tree: Tree) -> Path:
    """A tree whose README and progress.json `cakeunbake report` wrote."""
    (tree.root / "README.md").unlink()
    assert run_n64(tree, "dig") == 0
    seed_n64_map(tree)
    seed_n64_build(tree)
    for step in ("verify", "report"):
        assert run_n64(tree, step) == 0
    return tree.root


def test_a_reported_tree_is_in_sync(n64_tree: Tree) -> None:
    assert check(reported(n64_tree)) == []


def test_a_readme_that_differs_from_progress_json_fails(n64_tree: Tree) -> None:
    root = reported(n64_tree)
    file = root / "README.md"
    file.write_text(file.read_text().replace("0 of 80", "1 of 80"))
    assert [(f.rule, f.path) for f in check(root)] == [("readme.progress-sync", "README.md")]


@pytest.mark.parametrize(
    ("part", "values", "message"),
    [
        ("code", {"total": 0}, "counts functions but no code bytes"),
        ("data", {"exact": 10**6}, "data exact and fuzzy exceed the total"),
        ("blobs", {"estimate": 10**6}, "blobs decoded and estimate exceed the total"),
        ("packed_rom", {"total": 10**6}, "image bytes"),
    ],
)
def test_progress_json_that_breaks_a_byte_invariant_fails(
    n64_tree: Tree, part: str, values: dict[str, Any], message: str
) -> None:
    root = reported(n64_tree)
    file = root / "progress.json"
    raw = json.loads(file.read_text())
    raw["carts"][0][part].update(values)
    file.write_text(json.dumps(raw))
    found = check(root)
    assert {f.rule for f in found} == {"readme.progress-sync"}
    assert any(message in f.message for f in found)


@pytest.mark.parametrize("text", ["{", '{"schema": 1, "carts": []}', '{"schema": 2, "carts": [{}]}'])
def test_progress_json_that_does_not_read_is_a_finding(tmp_path: Path, text: str) -> None:
    root = seed(tmp_path)
    (root / "progress.json").write_text(text)
    assert [(f.rule, f.path) for f in check(root)] == [("readme.progress-sync", "progress.json")]
