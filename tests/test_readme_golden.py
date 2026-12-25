"""The decomp README generator against a golden README, byte for byte, with and without the restoration block."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from cakeunbake.phase1.report import render_readme
from cakeunbake.plugins.n64 import plugin as n64
from cakeunbake.project import Project

GOLDEN = (Path(__file__).parent / "golden" / "decomp-readme.golden").read_text(encoding="utf-8")
RESTORATION = (
    '<p align="center">\n'
    '  <a href="https://github.com/MoAttic/MonkeyWars">\n'
    '    <img src="Docs/monkeywars-restoration-banner.png" width="540" alt="See the restoration effort: MonkeyWars">\n'
    "  </a>\n"
    "</p>\n\n"
)

# version, rom size, platform header bytes, code, data, functions, blobs, cartridge id, region, description, sha256
CARTS = [
    ("de", 8387905, 36288, 1109496, 254445, 4250, 6987676, "NUS-NRWD-0", "Germany", "Censored German release.",
     "9dc401252bacb2ad7412ef003f97f28cb225d76b3cc76f430fbc27fa05067ca8"),
    ("eu", 8388046, 20192, 1114888, 346734, 4254, 6906232, "NUS-NRWP-0", "Europe", "PAL release.",
     "d763cbbe485a5f9e1b7be97d5ac16735087e23d0bb62c05dc844e01b7e1156d1"),
    ("eu-x", 8388007, 20192, 1115600, 251419, 4256, 7000796, "NUS-NRWX-0", "Europe", "PAL multi-language release.",
     "511f6c876586bf401faf01a270c67f26fcb7db55ed3f35759c71ab15a29de750"),
    ("us", 8388039, 20192, 1178308, 190027, 4337, 6999512, "NUS-NRWE-0", "North America",
     "First NTSC release (black cartridge).", "0433043aaba2649bdd1fe717c4020550ac663c0362527aa082490f5977a3e46b"),
    ("us-rev1", 8386789, 20192, 1133540, 234917, 4355, 6998140, "NUS-NRWE-1", "North America",
     "Revised NTSC release (grey cartridge).", "5dfbae59e4a3860b740ccbb28f33aad624315e30bfca6d60abd62d12a89e0089"),
]  # fmt: skip


def cart(row: tuple[Any, ...]) -> dict[str, Any]:
    version, rom, head, code, data, funcs, blobs, cart_id, region, description, sha = row
    done = {"exact": 0, "fuzzy": 0}
    return {
        "version": version,
        "rom_size": rom,
        "header": {"bytes": head},
        "code": {**done, "exact": code, "total": code, "packed": {"exact": 0, "fuzzy": 0, "total": 0}},
        "packed_rom": {"exact": 0, "fuzzy": 0, "total": 0},
        "data": {**done, "exact": data, "total": data, "packed": {"exact": 0, "total": 0}},
        "functions": {**done, "exact": funcs, "total": funcs},
        "blobs": {"decoded": blobs, "estimate": 0, "total": blobs},
        "cartridge_id": cart_id,
        "region": region,
        "description": description,
        "sha256": sha,
    }


def project(**extra: Any) -> Project:
    root = Path("/nonexistent")
    base = Project(
        root=root,
        name="nrw",
        plugin="n64",
        versions=[],
        src=root / "src",
        include=[],
        asm=root / "asm",
        build=root / "build",
        title="Turok: Rage Wars",
        platform="Nintendo 64",
        docs_dir="Docs",
        map_version="us-rev1",
        map_link="https://itsmo.me/attic/cake-unbake/nrw/",
        dependencies=(
            ("GCC 2.8.1", "https://github.com/pmret/gcc-papermario"),
            ("abumas", "https://github.com/MoAttic/AbuMasN64"),
        ),
    )
    return replace(base, **extra)


def render(**extra: Any) -> str:
    return render_readme(project(**extra), n64, [cart(row) for row in CARTS])


def test_the_readme_matches_the_golden_byte_for_byte_with_the_restoration_block() -> None:
    made = render(
        restoration_link="https://github.com/MoAttic/MonkeyWars",
        restoration_image="Docs/monkeywars-restoration-banner.png",
        restoration_alt="See the restoration effort: MonkeyWars",
    )
    assert made.encode("utf-8") == GOLDEN.encode("utf-8")


def test_the_readme_matches_the_golden_without_the_restoration_block() -> None:
    assert RESTORATION in GOLDEN
    assert render().encode("utf-8") == GOLDEN.replace(RESTORATION, "").encode("utf-8")


def test_a_restoration_image_alone_or_link_alone_is_still_centered() -> None:
    image = render(restoration_image="Docs/b.png", restoration_alt="A")
    assert '<p align="center">\n  <img src="Docs/b.png" width="540" alt="A">\n</p>\n\n## Progress' in image
    link = render(restoration_link="https://example.test/x", restoration_alt="X")
    assert '<p align="center">\n  <a href="https://example.test/x">X</a>\n</p>\n\n## Progress' in link
