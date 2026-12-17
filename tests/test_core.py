"""The project file, the plugin registry, the cache, the host seam and the command line."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import Tree

from cakeunbake import host
from cakeunbake import plugin as plugins
from cakeunbake.cache import Store, key
from cakeunbake.cli import main
from cakeunbake.project import ProjectError, find_root, load


def test_project_file(n64_tree: Tree) -> None:
    project = load(n64_tree.root)
    assert project.plugin == "n64" and project.versions[0].hash == n64_tree.digest
    assert project.versions[0].segments[0].vram == 0x80000400
    assert project.scheme.functions == "PascalCase"
    assert project.toolchain.family == "gcc" and project.toolchain.cc[-1].endswith("fakecc.py")
    assert find_root(n64_tree.root / "roms") == n64_tree.root
    with pytest.raises(ProjectError):
        project.version("eu")
    with pytest.raises(ProjectError):
        find_root(Path("/"))


def test_project_file_refusals(tmp_path: Path) -> None:
    (tmp_path / "cakeunbake.toml").write_text('[project]\nname = "x"\n')
    with pytest.raises(ProjectError, match="plugin"):
        load(tmp_path)
    (tmp_path / "cakeunbake.toml").write_text('[project]\nplugin = "n64"\n')
    with pytest.raises(ProjectError, match="version"):
        load(tmp_path)
    (tmp_path / "cakeunbake.toml").write_text(
        '[project]\nplugin = "n64"\n[scheme]\ncolour = "x"\n[[version]]\nname="a"\ndump="b"\n'
    )
    with pytest.raises(ProjectError, match="colour"):
        load(tmp_path)


def test_runner_from_environment(n64_tree: Tree, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CAKEUNBAKE_RUNNER", "queue --class Normal --")
    assert load(n64_tree.root).runner == ("queue", "--class", "Normal", "--")


def test_plugins_registry() -> None:
    assert {"n64", "ps2"} <= set(plugins.available())
    assert plugins.load("n64").hash_algorithm == "sha1"
    with pytest.raises(plugins.PluginError):
        plugins.load("dreamcast")


def test_cache_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = Store(tmp_path / "cache")
    name = key("object", b"bytes", ["cc", "-O2"], Path("a"), {"b": 1})
    assert name == key("object", b"bytes", ["cc", "-O2"], Path("a"), {"b": 1})
    assert name != key("object", b"other", ["cc", "-O2"], Path("a"), {"b": 1})
    assert store.get(name) is None
    store.put(name, b"value")
    assert store.get(name) == b"value"
    assert store.stats().entries == 1 and store.stats().bytes == 5
    store.clear()
    assert store.stats().entries == 0
    monkeypatch.setenv("CAKEUNBAKE_CACHE", str(tmp_path / "shared"))
    assert Store.for_project(tmp_path).root == tmp_path / "shared"


def test_host_seam_puts_the_runner_first(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, ...]] = []

    def fake(argv: list[str], cwd: Path | None) -> host.Result:
        seen.append(tuple(argv))
        return host.Result(tuple(argv), 0 if argv[-1] != "fail" else 3, "", "it broke\n")

    monkeypatch.setattr(host, "execute", fake)
    host.run(["cc", "a.c"], ("admit", "--width", "1", "--"))
    assert seen == [("admit", "--width", "1", "--", "cc", "a.c")]
    with pytest.raises(host.HostError, match="it broke"):
        host.run(["cc", "fail"])
    assert host.run(["cc", "fail"], check=False).returncode == 3


def test_build_compiles_behind_the_runner_and_caches(n64_tree: Tree, monkeypatch: pytest.MonkeyPatch) -> None:
    from test_n64 import PLAYER_C

    root = n64_tree.root
    for step in ("map", "split"):
        assert main(["--project", str(root), step]) == 0
    for argv in (
        ("name", "func_80000400", "PlayerUpdate"),
        ("name", "func_80000420", "PlayerHelper"),
        ("move", "unmapped/main_80000400.s", "game/player.c"),
    ):
        assert main(["--project", str(root), "recipe", *argv]) == 0
    assert main(["--project", str(root), "recipe", "apply"]) == 0
    assert main(["--project", str(root), "split"]) == 0
    (root / "src" / "game").mkdir(parents=True)
    (root / "src" / "game" / "player.c").write_text(PLAYER_C)
    calls: list[tuple[str, ...]] = []
    real = host.execute

    def counting(argv: list[str], cwd: Path | None) -> host.Result:
        calls.append(tuple(argv))
        return real(argv[2:], cwd)

    monkeypatch.setattr(host, "execute", counting)
    monkeypatch.setenv("CAKEUNBAKE_RUNNER", "admit --")
    assert main(["--project", str(root), "build"]) == 0
    assert len(calls) == 1 and calls[0][:2] == ("admit", "--")
    assert main(["--project", str(root), "build"]) == 0
    assert len(calls) == 1
    assert main(["--project", str(root), "cache", "stats"]) == 0
    assert main(["--project", str(root), "cache", "clear"]) == 0


def test_a_failing_compile_is_reported(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    root = n64_tree.root
    for step in ("map", "split"):
        assert main(["--project", str(root), step]) == 0
    (root / "src" / "unmapped").mkdir(parents=True)
    (root / "src" / "unmapped" / "main_80000400.c").write_text("// fakecc: fail syntax error in line 1\n")
    assert main(["--project", str(root), "build"]) == 1
    assert "syntax error in line 1" in capsys.readouterr().err


def test_cli_without_a_project(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["map"]) == 1
    assert "no cakeunbake.toml" in capsys.readouterr().err
    assert main(["plugins"]) == 0
    out = capsys.readouterr().out
    assert "n64: Nintendo 64, vr4300 o32, hash of record sha1" in out
    assert "ps2: PlayStation 2, r5900 eabi, hash of record sha256" in out


def test_lone_dig_and_proposal(tmp_path: Path) -> None:
    from conftest import ps2_elf

    dump = tmp_path / "program.elf"
    dump.write_bytes(ps2_elf())
    out = tmp_path / "dig"
    assert main(["dig", "--dump", str(dump), "--plugin", "ps2", "--out", str(out)]) == 0
    assert (out / "table1-finds.tsv").is_file() and (out / "table2-files.tsv").is_file()
    assert main(["proposal", str(out), "--plugin", "ps2"]) == 0
    assert (out / "proposal.txt").read_text().startswith("SOURCE CODING SCHEME PROPOSAL")
    assert main(["dig", "--dump", str(dump)]) == 1


def test_missing_dump_is_named(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    n64_tree.dump.unlink()
    assert main(["--project", str(n64_tree.root), "map"]) == 1
    assert "place the owner's dump" in capsys.readouterr().err


def test_build_before_split_is_named(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--project", str(n64_tree.root), "build"]) == 1
    assert "run cakeunbake map" in capsys.readouterr().err
    assert main(["--project", str(n64_tree.root), "map"]) == 0
    assert main(["--project", str(n64_tree.root), "build"]) == 1
    assert "run cakeunbake split" in capsys.readouterr().err


def test_verify_fails_on_a_changed_image(n64_tree: Tree) -> None:
    root = n64_tree.root
    for step in ("map", "split"):
        assert main(["--project", str(root), step]) == 0
    asm = root / "asm" / "us" / "unmapped" / "main_80000400.s"
    asm.write_text(asm.read_text().replace(".word 0x27BDFFE8", ".word 0x27BDFFE0", 1))
    assert main(["--project", str(root), "build"]) == 0
    assert main(["--project", str(root), "verify"]) == 1
