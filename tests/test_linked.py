"""The report reads a linked ELF and link map directly, and the n64 plugin reads its image name from the project."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import synth
from conftest import N64_CODE_BASE, N64_DATA_BASE, Tree, n64_code, n64_data, n64_rom

from cakeunbake import tsv
from cakeunbake.cli import main
from cakeunbake.plugin import PluginError
from cakeunbake.plugins.n64 import plugin as n64
from cakeunbake.project import ProjectError, Version, load

A, X, W = synth.SHF_ALLOC, synth.SHF_EXEC, synth.SHF_WRITE
DATA_SIZE = len(n64_data())
GAME = "build/us/src/game.c.o"
PACK = "build/us/assets/pack.o"


def elf(extra_symbols: list[synth.Sym] | None = None) -> bytes:
    return synth.build_elf(
        synth.ElfSpec(
            little=False,
            entry=N64_CODE_BASE,
            sections=[
                synth.Sec(".text", flags=A | X, addr=N64_CODE_BASE, data=n64_code()),
                synth.Sec(".rodata", flags=A, addr=N64_DATA_BASE, data=n64_data()),
                synth.Sec(".bss", type=8, flags=A | W, addr=0x80100000, size=0x40),
            ],
            symbols=[
                synth.Sym("PlayerUpdate", N64_CODE_BASE, 32, 1, 2, ".text"),
                synth.Sym("PlayerHelper", N64_CODE_BASE + 0x20, 12, 0, 2, ".text"),
                synth.Sym("NoSize", N64_CODE_BASE + 0x2C, 0, 1, 2, ".text"),
                synth.Sym("gTable", N64_DATA_BASE, 8, 1, 1, ".rodata"),
                synth.Sym("gPacked", N64_DATA_BASE + 0x30, 4, 1, 1, ".rodata"),
                synth.Sym("gZero", 0x80100000, 4, 1, 1, ".bss"),
                synth.Sym("Absolute", 0x1234, 4, 1, 1, "ABS"),
                *(extra_symbols or []),
            ],
        )
    )


def link_map(text_size: int = 0x50) -> str:
    return (
        "Memory Configuration\n\nLinker script and memory map\n\n"
        f".text           0x{N64_CODE_BASE:016x}     0x{text_size:x}\n"
        f" .text          0x{N64_CODE_BASE:016x}     0x{text_size:x} {GAME}\n"
        f".rodata         0x{N64_DATA_BASE:016x}     0x{DATA_SIZE:x}\n"
        f" .rodata        0x{N64_DATA_BASE:016x}     0x30 {GAME}\n"
        f" .rodata\n                0x{N64_DATA_BASE + 0x30:016x}     0x{DATA_SIZE - 0x30:x} {PACK}\n"
        f".bss            0x0000000080100000       0x40\n"
        f" .bss           0x0000000080100000       0x40 {GAME}\n"
    )


def link(tree: Tree, *, image: bytes | None = None, text_size: int = 0x50, skip: bool = True) -> None:
    root = tree.root
    folder = root / "build" / "us"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "us.z64").write_bytes(image if image is not None else n64_rom())
    (folder / "game.elf").write_bytes(elf())
    (folder / "game.map").write_text(link_map(text_size))
    (root / "src").mkdir(exist_ok=True)
    (root / "src" / "game.c").write_text("void PlayerUpdate(void) {}\n")
    skipping = '\nskip_objects = ["assets/"]' if skip else ""
    with (root / "cakeunbake.toml").open("a") as handle:
        handle.write(f'\n[report]\nelf = "build/{{version}}/game.elf"\nmap = "build/{{version}}/game.map"{skipping}\n')


def go(tree: Tree, *argv: str) -> int:
    return main(["--project", str(tree.root), *argv])


def test_the_image_name_comes_from_the_project(n64_tree: Tree) -> None:
    project = load(n64_tree.root)
    assert project.versions[0].image == "us.z64"
    assert n64.image_name(project.versions[0], None) == "us.z64"  # type: ignore[arg-type]


def test_a_shared_image_name_serves_every_version_without_its_own(tmp_path: Path) -> None:
    (tmp_path / "cakeunbake.toml").write_text(
        '[project]\nplugin = "n64"\n[build]\nimage = "Game.z64"\n'
        '[[version]]\nname = "a"\ndump = "a.z64"\n[[version]]\nname = "b"\ndump = "b.z64"\nimage = "Other.z64"\n'
    )
    project = load(tmp_path)
    assert [v.image for v in project.versions] == ["Game.z64", "Other.z64"]
    assert "image" not in dict(project.versions[0].facts)


def test_an_image_name_nobody_configured_is_refused() -> None:
    with pytest.raises(PluginError, match=r"version us: the rebuilt image has no file name; set image"):
        n64.image_name(Version("us", Path("x")), None)  # type: ignore[arg-type]


def test_elf_and_map_are_set_together(n64_tree: Tree) -> None:
    with (n64_tree.root / "cakeunbake.toml").open("a") as handle:
        handle.write('\n[report]\nelf = "build/x.elf"\n')
    with pytest.raises(ProjectError, match=r"report\.elf and report\.map are set together"):
        load(n64_tree.root)


def test_linked_writes_the_tables_the_build_would_have_measured(n64_tree: Tree) -> None:
    link(n64_tree)
    assert go(n64_tree, "linked") == 0
    root = n64_tree.root
    functions = tsv.read(root / "build" / "us" / "functions.tsv")
    assert [(f["name"], f["address"], f["size"], f["unit"], f["state"], f["source"]) for f in functions] == [
        ("PlayerUpdate", "0x80000400", "32", "src/game.c", "exact", "src/game.c"),
        ("PlayerHelper", "0x80000420", "12", "src/game.c", "exact", "src/game.c"),
    ]
    symbols = tsv.read(root / "versions" / "us" / "symbols.tsv")
    assert [(s["name"], s["kind"], s["unit"]) for s in symbols] == [
        ("PlayerUpdate", "func", "src/game.c"),
        ("PlayerHelper", "func", "src/game.c"),
        ("gTable", "data", "src/game.c"),
    ]
    units = tsv.read(root / "versions" / "us" / "units.tsv")
    assert [(u["path"], u["region"], u["kind"], u["start"], u["end"]) for u in units] == [
        ("src/game.c", "main", "code", "0x80000400", "0x80000450"),
        ("src/game.c", "rodata", "data", f"0x{N64_DATA_BASE:08x}", f"0x{N64_DATA_BASE + 0x30:08x}"),
    ]
    assert json.loads((root / "build" / "us" / "data-exact.json").read_text()) == [
        [N64_DATA_BASE, N64_DATA_BASE + 0x30]
    ]
    verdict = json.loads((root / "build" / "us" / "verify.json").read_text())
    assert verdict["match"] is True and verdict["image"] == "us.z64" and verdict["built"] == n64_tree.digest


def test_report_reads_the_elf_and_map_without_any_tables(n64_tree: Tree) -> None:
    link(n64_tree)
    assert go(n64_tree, "report") == 0
    root = n64_tree.root
    entry = json.loads((root / "progress.json").read_text())["carts"][0]
    assert entry["functions"] == {"matched": 2, "exact": 2, "fuzzy": 0, "total": 2}
    assert entry["code"]["exact"] == 44
    assert entry["data"]["exact"] == 0x30
    assert entry["image"] == "us.z64" and entry["hash"]["match"] is True
    assert entry["units"] == {"total": 2, "unmapped": 0}
    assert not (root / "versions" / "us" / "units.tsv").exists()
    assert not (root / "build" / "us" / "functions.tsv").exists()
    doc = json.loads((root / "docs" / "Artifacts" / "map-us.json").read_text())
    assert [f[0] for f in doc["fns"]] == ["PlayerUpdate", "PlayerHelper"]
    assert doc["fns"][0][4:] == ["src/game.c", 1]


def test_without_skipped_objects_every_data_object_counts(n64_tree: Tree) -> None:
    link(n64_tree, skip=False)
    assert go(n64_tree, "report") == 0
    entry = json.loads((n64_tree.root / "progress.json").read_text())["carts"][0]
    assert entry["data"]["exact"] == DATA_SIZE
    assert entry["units"]["total"] == 3


def test_a_differing_image_stops_the_report(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    link(n64_tree, image=n64_rom()[:-1] + b"\x01")
    assert go(n64_tree, "report") == 1
    assert "does not hash to the hash of record" in capsys.readouterr().err


def test_a_missing_image_stops_the_report(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    link(n64_tree)
    (n64_tree.root / "build" / "us" / "us.z64").unlink()
    assert go(n64_tree, "report") == 1
    assert "us.z64 is not built" in capsys.readouterr().err


def test_a_function_in_no_object_of_the_map_stops_the_run_with_its_name(
    n64_tree: Tree, capsys: pytest.CaptureFixture[str]
) -> None:
    link(n64_tree, text_size=0x20)
    assert go(n64_tree, "linked") == 1
    assert "function PlayerHelper at 0x80000420 is in no object of" in capsys.readouterr().err


def test_a_map_without_a_memory_map_stops_the_run(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    link(n64_tree)
    (n64_tree.root / "build" / "us" / "game.map").write_text("nothing here\n")
    assert go(n64_tree, "linked") == 1
    assert "has no memory map" in capsys.readouterr().err


def test_a_missing_map_or_elf_stops_the_run(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    link(n64_tree)
    (n64_tree.root / "build" / "us" / "game.map").unlink()
    assert go(n64_tree, "linked") == 1
    assert "game.map is not there" in capsys.readouterr().err
    (n64_tree.root / "build" / "us" / "game.map").write_text(link_map())
    (n64_tree.root / "build" / "us" / "game.elf").write_bytes(b"not an elf")
    assert go(n64_tree, "linked") == 1
    assert "is not a readable ELF" in capsys.readouterr().err


def test_linked_needs_the_report_keys(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    assert go(n64_tree, "linked") == 1
    assert "the project names no linked ELF" in capsys.readouterr().err


# decoded blobs

TABLE = """schema = 1

[blob.alpha]
state = "decoded"
type = "texture"
exact = true
rom.us = [[0x1050, 0x1060], [0x1070, 0x1080]]

[blob.beta]
state = "observed"
type = "texture"
rom.us = [[0x1060, 0x1070]]

[blob.gamma]
state = "decoded"
type = "audio"
exact = false
rom.eu = [[0x1000, 0x1010]]
"""


def test_blobs_decoded_writes_the_spans_of_the_decoded_rows(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    (n64_tree.root / "blobs.toml").write_text(TABLE)
    assert go(n64_tree, "blobs-decoded", "blobs.toml") == 0
    written = json.loads((n64_tree.root / "build" / "us" / "blobs-decoded.json").read_text())
    assert written == [
        {"start": 0x1050, "end": 0x1060, "name": "alpha", "kind": "texture", "exact": True},
        {"start": 0x1070, "end": 0x1080, "name": "alpha", "kind": "texture", "exact": True},
    ]
    assert "decoded us: 2 decoded spans, 32 distinct bytes" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("table", "message"),
    [
        ("schema = 2\n", "has an unknown schema"),
        ('schema = 1\n[blob.a]\nstate = "decoded"\nrom.us = [[0, 4]]\n', "row a has no type"),
        ('schema = 1\n[blob.a]\nstate = "decoded"\ntype = "t"\nrom.us = []\n', "row a names no range for us"),
        ('schema = 1\n[blob.a]\nstate = "decoded"\ntype = "t"\nrom.us = [[0, 4]]\n', "row a says no exact"),
        (
            'schema = 1\n[blob.a]\nstate = "decoded"\ntype = "t"\nexact = true\nrom.us = [[0, 99999999]]\n',
            "outside the",
        ),
        ('schema = 1\n[blob.a]\nstate = "decoded"\ntype = "t"\nexact = true\nrom.us = [[8, 4]]\n', "outside the"),
    ],
)
def test_blobs_decoded_stops_with_the_row_named(
    n64_tree: Tree, capsys: pytest.CaptureFixture[str], table: str, message: str
) -> None:
    (n64_tree.root / "blobs.toml").write_text(table)
    assert go(n64_tree, "blobs-decoded", "blobs.toml") == 1
    assert message in capsys.readouterr().err
    assert not (n64_tree.root / "build" / "us" / "blobs-decoded.json").exists()


def test_blobs_decoded_refuses_a_dump_off_the_hash_of_record(
    n64_tree: Tree, capsys: pytest.CaptureFixture[str]
) -> None:
    (n64_tree.root / "blobs.toml").write_text(TABLE)
    n64_tree.dump.write_bytes(n64_rom()[:-1] + b"\x01")
    assert go(n64_tree, "blobs-decoded", "blobs.toml") == 1
    assert "does not hash to the hash of record" in capsys.readouterr().err
    assert go(n64_tree, "blobs-decoded", "missing.toml") == 1
