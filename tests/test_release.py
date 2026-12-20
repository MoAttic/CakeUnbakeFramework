from __future__ import annotations

from pathlib import Path

import pytest

from cakeunbake.cli import main
from cakeunbake.guard.release import MD_BYTES, MD_LINES, README_BYTES, README_LINES, check

WORKFLOW = """\
name: Release
jobs:
  publish:
    steps:
      - run: cp dist/Game-1.2.3-Windows-x86_64-Installer.exe dist/Game-1.2.3-Windows-x86_64-Portable.zip dist/
      - run: cp dist/Game-1.2.3-Linux-x86_64-Installer.run dist/Game-1.2.3-Linux-x86_64-Portable.tar.gz dist/
      - run: cp dist/Game-1.2.3-Android-Universal-Installer.apk dist/
      - run: sha256sum dist/* > SHA256SUMS
      - run: df_tool release scan v1.2.3 dist --rules core.yar
      - uses: actions/attest-build-provenance@v2
"""

PACKAGING = "include(ShimmyPortableArchive.cmake)\nfile(WRITE portable.txt marker)\n"
SOURCE = "int main(void) { return shimmy_firstrun_ensure(0, 0, 0); }\n"


def seed(root: Path) -> None:
    """A tree that holds every rule."""
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "release.yml").write_text(WORKFLOW)
    (root / "packaging").mkdir()
    (root / "packaging" / "build.cmake").write_text(PACKAGING)
    (root / "shim").mkdir()
    (root / "shim" / "main.cpp").write_text(SOURCE)
    (root / "README.md").write_text("# Game\n\nA game.\n")
    (root / "docs").mkdir()
    (root / "docs" / "Home.md").write_text("# Home\n")


def rules(root: Path) -> list[str]:
    return sorted({f.rule for f in check(root)})


def test_a_tree_that_holds_every_rule_passes(tmp_path: Path) -> None:
    seed(tmp_path)
    assert check(tmp_path) == []


def test_an_empty_tree_breaks_every_rule_but_the_source_and_markdown_rules(tmp_path: Path) -> None:
    assert rules(tmp_path) == [
        "release.attest",
        "release.checksums",
        "release.installer",
        "release.marker",
        "release.portable",
        "release.scan",
    ]


@pytest.mark.parametrize(
    ("needle", "replacement", "rule"),
    [
        ("Windows-x86_64-Installer.exe", "Windows-x86_64.exe", "release.installer"),
        ("Linux-x86_64-Installer.run", "Linux-x86_64.run", "release.installer"),
        ("Android-Universal-Installer.apk", "Android-Universal.apk", "release.installer"),
        ("Windows-x86_64-Portable.zip", "Windows-x86_64.zip", "release.portable"),
        ("Linux-x86_64-Portable.tar.gz", "Linux-x86_64.tar.gz", "release.portable"),
        ("SHA256SUMS", "CHECKSUMS", "release.checksums"),
        ("release scan", "release list", "release.scan"),
        ("attest-build-provenance", "upload-artifact", "release.attest"),
    ],
)
def test_each_missing_release_file_or_step_is_one_finding(
    tmp_path: Path, needle: str, replacement: str, rule: str
) -> None:
    seed(tmp_path)
    flow = tmp_path / ".github" / "workflows" / "release.yml"
    flow.write_text(flow.read_text().replace(needle, replacement))
    assert rules(tmp_path) == [rule]


def test_lower_case_file_names_hold_the_rules(tmp_path: Path) -> None:
    seed(tmp_path)
    flow = tmp_path / ".github" / "workflows" / "release.yml"
    flow.write_text(flow.read_text().replace("-Installer.", "-installer.").replace("-Portable.", "-portable."))
    assert check(tmp_path) == []


def test_the_portable_marker_may_come_from_the_archive_helper_or_by_hand(tmp_path: Path) -> None:
    seed(tmp_path)
    build = tmp_path / "packaging" / "build.cmake"
    build.write_text("include(ShimmyPortableArchive.cmake)\n")
    assert check(tmp_path) == []
    build.write_text("file(WRITE portable.txt marker)\n")
    assert check(tmp_path) == []
    build.write_text("message(done)\n")
    assert rules(tmp_path) == ["release.marker"]


def test_a_game_must_call_the_first_run_function(tmp_path: Path) -> None:
    seed(tmp_path)
    (tmp_path / "shim" / "main.cpp").write_text("int main(void) { return 0; }\n")
    findings = check(tmp_path)
    assert [f.rule for f in findings] == ["release.first-run"]
    assert findings[0].path == "shim"


def test_hand_rolled_staging_names_are_flagged_by_file(tmp_path: Path) -> None:
    seed(tmp_path)
    (tmp_path / "shim" / "extract.cpp").write_text('auto stage = root / ".extracting-1";\nauto old = ".previous-us";\n')
    findings = check(tmp_path)
    assert [(f.rule, f.path) for f in findings] == [
        ("release.first-run", "shim/extract.cpp"),
        ("release.first-run", "shim/extract.cpp"),
    ]


def test_hidden_and_build_folders_are_not_read(tmp_path: Path) -> None:
    seed(tmp_path)
    for folder in (".scratch", "build-release", ".venv"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "stage.cpp").write_text('auto stage = ".extracting";\n')
        (tmp_path / folder / "Big.md").write_text("line\n" * 400)
    assert check(tmp_path) == []


def test_markdown_bounds(tmp_path: Path) -> None:
    seed(tmp_path)
    (tmp_path / "docs" / "Long.md").write_text("line\n" * (MD_LINES + 1))
    (tmp_path / "docs" / "Heavy.md").write_text("x" * (MD_BYTES + 1) + "\n")
    (tmp_path / "docs" / "Edge.md").write_text("line\n" * MD_LINES)
    findings = check(tmp_path)
    assert sorted((f.rule, f.path) for f in findings) == [
        ("release.markdown", "docs/Heavy.md"),
        ("release.markdown", "docs/Long.md"),
    ]
    assert "151 lines" in next(f.message for f in findings if f.path == "docs/Long.md")


def test_readme_bounds_table_and_middle_dot(tmp_path: Path) -> None:
    seed(tmp_path)
    readme = tmp_path / "README.md"
    readme.write_text("line\n" * README_LINES)
    assert check(tmp_path) == []
    readme.write_text("line\n" * (README_LINES + 1))
    assert [f.message for f in check(tmp_path)] == [f"{README_LINES + 1} lines, the bound is {README_LINES}"]
    readme.write_text("y" * (README_BYTES + 1) + "\n")
    assert [f.rule for f in check(tmp_path)] == ["release.markdown"]
    readme.write_text("| a | b |\n| - | - |\n")
    assert [f.message for f in check(tmp_path)] == ["the README holds a pipe table"]
    readme.write_text("a \u00b7 b\n")
    assert [f.message for f in check(tmp_path)] == ["a middle dot is never written"]
    (tmp_path / "docs" / "Table.md").write_text("| a | b |\n")
    readme.write_text("# Game\n")
    assert check(tmp_path) == []


def test_the_release_command_prints_findings_and_sets_the_exit_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    seed(tmp_path)
    assert main(["--project", str(tmp_path), "release", "check"]) == 0
    assert capsys.readouterr().out == "release: 0 findings\n"
    (tmp_path / "docs" / "Home.md").write_text("a \u00b7 b\n")
    assert main(["--project", str(tmp_path), "release", "check"]) == 1
    out = capsys.readouterr().out.splitlines()
    assert out == ["docs/Home.md: release.markdown: a middle dot is never written", "release: 1 findings"]


def test_this_repository_holds_its_own_markdown_bounds() -> None:
    root = Path(__file__).resolve().parent.parent
    assert [f.text() for f in check(root) if f.rule == "release.markdown"] == []
    page = (root / "docs" / "Release-Standard.md").read_text()
    for rule in ("release.installer", "release.portable", "release.checksums", "release.scan", "release.attest"):
        assert rule in page
    for rule in ("release.marker", "release.first-run", "release.markdown"):
        assert rule in page
