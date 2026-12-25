"""Tests for canonical zero-pipe-table README reports and [report] project fields."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from conftest import Tree, seed_n64_build, seed_n64_map
from test_n64 import PLAYER_C, PLAYER_H
from test_n64 import run as run_n64

from cakeunbake.phase1.report import END, START, art_dir, bar, readme_block, readme_block_from_carts, row
from cakeunbake.plugins.n64 import plugin as n64
from cakeunbake.project import Project, Version, load


def _project(
    tmp_path: Path, versions: list[str], *, map_version: str = "", map_link: str = "", map_repo: str = ""
) -> Project:
    return Project(
        root=tmp_path,
        name="Example",
        plugin="n64",
        versions=[Version(v, tmp_path / f"{v}.z64", image=f"{v}.z64") for v in versions],
        src=tmp_path / "src",
        include=[tmp_path / "include"],
        asm=tmp_path / "asm",
        build=tmp_path / "build",
        map_version=map_version or versions[0],
        map_link=map_link,
        map_repo=map_repo,
    )


def _cart(
    version: str,
    *,
    rom_size: int,
    code: tuple[int, int, int],
    data: tuple[int, int, int],
    functions: tuple[int, int, int],
    blobs: tuple[int, int],
    sha256: str,
    cartridge_id: str = "",
    region: str = "",
    description: str = "",
    game_id: str = "GAME",
    country: str = "North America",
) -> dict[str, Any]:
    return {
        "id": game_id,
        "version": version,
        "rom_size": rom_size,
        "code": {
            "matched": code[0] + code[1],
            "exact": code[0],
            "fuzzy": code[1],
            "total": code[2],
            "packed": {"exact": 0, "fuzzy": 0, "total": 0},
        },
        "packed_rom": {"exact": 0, "fuzzy": 0, "total": 0},
        "data": {
            "matched": data[0] + data[1],
            "exact": data[0],
            "fuzzy": data[1],
            "total": data[2],
            "packed": {"exact": 0, "total": 0},
        },
        "functions": {
            "matched": functions[0] + functions[1],
            "exact": functions[0],
            "fuzzy": functions[1],
            "total": functions[2],
        },
        "blobs": {"decoded": blobs[0], "estimate": 0, "total": blobs[1]},
        "header": {"game_id": game_id, "country": country, "bytes": 0},
        "sha256": sha256,
        "cartridge_id": cartridge_id,
        "region": region,
        "description": description,
        "hash": {"algorithm": "sha1", "expected": "0" * 40, "built": "0" * 40, "match": True},
    }


def test_bar_and_row_flooring_and_fuzzy_reach() -> None:
    assert bar(1653898, 2766611, 7859454) == "████▒▒▒░░░░░░░░░░░░░"
    assert bar(0, 0, 100) == "░" * 20
    assert bar(100, 100, 100) == "█" * 20
    assert bar(0, 0, 0) == "░" * 20

    exact_only = row("data", 9, 27104, 27104, 789700)
    assert exact_only == "data      [░░░░░░░░░░░░░░░░░░░░]   3.43%  27,104 of 789,700"
    assert "(~" not in exact_only

    with_fuzzy = row("code", 9, 529012, 901500, 978924)
    assert with_fuzzy == "code      [██████████▒▒▒▒▒▒▒▒░░]  54.04% (~92.09%)  529,012 of 978,924"

    full = row("all", 8, 41938786, 41938786, 41938786, "bytes")
    assert full == "all      [████████████████████]  100.00%  41,938,786 of 41,938,786 bytes"


def test_readme_block_canonical_zero_pipe_table_layout(tmp_path: Path) -> None:
    carts = [
        _cart(
            "us-2.0",
            rom_size=2606981,
            code=(529012, 372488, 978924),
            data=(27104, 0, 789700),
            functions=(2172, 486, 2669),
            blobs=(0, 838273),
            sha256="1" * 64,
            cartridge_id="SLUS-20090",
            region="North America",
            description="NTSC release, v2.00.",
        ),
        _cart(
            "eu",
            rom_size=2714195,
            code=(529852, 372600, 979820),
            data=(27024, 0, 895924),
            functions=(2172, 486, 2669),
            blobs=(0, 838367),
            sha256="2" * 64,
            cartridge_id="SLES-50078",
            region="Europe",
            description="PAL release, v1.00",
        ),
    ]
    proj = _project(
        tmp_path, ["us-2.0", "eu"], map_version="us-2.0", map_link="https://example.org/map/", map_repo="demo"
    )
    text = readme_block(proj, n64, carts)
    lines = text.splitlines()

    assert lines[0] == START
    assert lines[-1] == END
    assert "bytes exact" not in text
    assert ".." not in text

    # Top <pre> block has all + each version padded to max_len + 1 (7) + space before [
    assert lines[1].startswith("<pre><code>all     [")
    assert " bytes</code><br><code>us-2.0  [" in lines[1]
    assert " bytes</code><br><code>eu      [" in lines[1]

    # Overview SVG immediately after top <pre>, separated by one blank line, linked with anchor
    assert lines[2] == ""
    image = '<img src="docs/Artifacts/overview-us-2.0.svg" width="720">'
    assert lines[3] == f'<a href="https://example.org/map/#demo-us-2.0">{image}</a>'

    # Per-version single column table: header row, separator row, then the <pre> row
    assert lines[4] == ""
    assert lines[5] == f"| us-2.0 (SLUS-20090, North America). NTSC release, v2.00. SHA256 `{'1' * 64}` |"
    assert lines[6] == "|---|"
    assert lines[7].startswith("| <pre><code>code      [")
    assert "</code><br><code>data      [" in lines[7]
    assert "</code><br><code>functions [" in lines[7]
    assert "</code><br><code>blobs     [" in lines[7]
    assert lines[7].endswith("0 of 838,273</code></pre> |")

    assert lines[8] == ""
    assert lines[9] == f"| eu (SLES-50078, Europe). PAL release, v1.00. SHA256 `{'2' * 64}` |"


def test_readme_block_map_link_variants(tmp_path: Path) -> None:
    cart = _cart(
        "us", rom_size=1000, code=(500, 0, 500), data=(0, 0, 500), functions=(1, 0, 1), blobs=(0, 0), sha256="a" * 64
    )
    plain = readme_block(_project(tmp_path, ["us"]), n64, [cart])
    assert "<img " not in plain

    with_link_only = readme_block(_project(tmp_path, ["us"], map_link="https://example.org/nrw/"), n64, [cart])
    assert (
        '<a href="https://example.org/nrw/"><img src="docs/Artifacts/overview-us.svg" width="720"></a>'
        in with_link_only
    )

    with_hash_already = readme_block(
        _project(tmp_path, ["us"], map_link="https://example.org/map/#custom", map_repo="nrw"), n64, [cart]
    )
    assert (
        '<a href="https://example.org/map/#custom"><img src="docs/Artifacts/overview-us.svg" width="720"></a>'
        in with_hash_already
    )


def test_project_report_fields_and_measure_facts(n64_tree: Tree) -> None:
    root = n64_tree.root
    toml = root / "cakeunbake.toml"
    toml.write_text(
        toml.read_text() + '\n[report]\nmap_version = "us"\nmap_link = "https://example.org/map/"\nmap_repo = "synth"\n'
    )
    # Add version facts to [[version]]
    text = toml.read_text().replace(
        'name = "us"\n',
        'name = "us"\ncartridge_id = "NUS-NSYE-0"\nregion = "USA"\ndescription = "Synthetic NTSC cart."\n',
        1,
    )
    toml.write_text(text)

    project = load(root)
    assert project.map_version == "us"
    assert project.map_link == "https://example.org/map/"
    assert project.map_repo == "synth"

    assert run_n64(n64_tree, "dig") == 0
    seed_n64_map(n64_tree)
    seed_n64_build(n64_tree)
    (root / "src" / "game").mkdir(parents=True)
    (root / "include" / "game").mkdir(parents=True)
    (root / "src" / "game" / "player.c").write_text(PLAYER_C)
    (root / "include" / "game" / "player.h").write_text(PLAYER_H)
    for step in ("verify", "report"):
        assert run_n64(n64_tree, step) == 0

    expected_sha256 = hashlib.sha256(n64_tree.dump.read_bytes()).hexdigest()
    cart = json.loads((root / "progress.json").read_text())["carts"][0]
    assert cart["sha256"] == expected_sha256
    assert cart["hash"]["algorithm"] == "sha1"
    assert cart["hash"]["expected"] == n64_tree.digest
    assert cart["cartridge_id"] == "NUS-NSYE-0"
    assert cart["region"] == "USA"
    assert cart["description"] == "Synthetic NTSC cart."

    readme = (root / "README.md").read_text()
    assert (
        '<a href="https://example.org/map/#synth-us"><img src="docs/Artifacts/overview-us.svg" width="720"></a>'
        in readme
    )
    assert f"us (NUS-NSYE-0, USA). Synthetic NTSC cart. SHA256 `{expected_sha256}`" in readme
    assert "|---|" in readme.splitlines()


def test_bar_uses_whole_numbers_only() -> None:
    total = 10**18
    assert bar(total - 1, total - 1, total) == "█" * 19 + "░"
    assert bar(29, 29, 100, width=100).count("█") == 29
    assert bar(50, 10, 100) == "█" * 10 + "░" * 10
    assert bar(5, 9, 0) == "░" * 20
    assert bar(200, 300, 100) == "█" * 20


def test_the_block_counts_compressed_blocks_as_rom_bytes(tmp_path: Path) -> None:
    cart = _cart(
        "us", rom_size=1000, code=(300, 100, 600), data=(0, 0, 0), functions=(1, 1, 2), blobs=(0, 0), sha256="a" * 64
    )
    cart["code"]["packed"] = {"exact": 100, "fuzzy": 100, "total": 200}
    cart["packed_rom"] = {"exact": 50, "fuzzy": 50, "total": 100}
    project = _project(tmp_path, ["us"])
    text = readme_block_from_carts(project, [cart])
    assert text == readme_block(project, n64, [cart])
    assert "25.00% (~30.00%)  250 of 1,000 bytes" in text


def test_the_docs_folder_is_the_project_setting(tmp_path: Path, n64_tree: Tree) -> None:
    assert art_dir(_project(tmp_path, ["us"])) == "docs/Artifacts"
    assert load(n64_tree.root).docs_dir == "docs/Artifacts"
    with (n64_tree.root / "cakeunbake.toml").open("a") as handle:
        handle.write('\n[report]\ndocs_dir = "pages"\n')
    (n64_tree.root / "pages" / "Artifacts").mkdir(parents=True)
    assert art_dir(load(n64_tree.root)) == "pages"
