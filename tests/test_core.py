"""The project file, the plugin registry, the host seam and the command line."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import Tree, seed_n64_build, seed_n64_map

from cakeunbake import host
from cakeunbake import plugin as plugins
from cakeunbake.cli import main
from cakeunbake.project import ProjectError, find_root, load


def test_project_file(n64_tree: Tree) -> None:
    project = load(n64_tree.root)
    assert project.console == "n64" and project.versions[0].hash == n64_tree.digest
    assert project.languages == ()
    assert project.versions[0].segments[0].vram == 0x80000400
    assert project.scheme.functions == "PascalCase"
    assert project.toolchain.family == "gcc" and project.toolchain.cc == ("cc",)
    assert find_root(n64_tree.root / "roms") == n64_tree.root
    with pytest.raises(ProjectError):
        project.version("eu")
    with pytest.raises(ProjectError):
        find_root(Path("/"))


def test_project_file_refusals(tmp_path: Path) -> None:
    (tmp_path / "cakeunbake.toml").write_text('[project]\nname = "x"\n')
    with pytest.raises(ProjectError, match=r"project\.console is required"):
        load(tmp_path)
    for old in ('plugin = "n64"\n', 'console = "n64"\nplugin = "n64"\n'):
        (tmp_path / "cakeunbake.toml").write_text(f"[project]\n{old}")
        with pytest.raises(ProjectError, match=r"project\.plugin is not a key"):
            load(tmp_path)
    (tmp_path / "cakeunbake.toml").write_text('[project]\nconsole = "n64"\n')
    with pytest.raises(ProjectError, match="version"):
        load(tmp_path)
    (tmp_path / "cakeunbake.toml").write_text(
        '[project]\nconsole = "n64"\n[scheme]\ncolour = "x"\n[[version]]\nname="a"\ndump="b"\n'
    )
    with pytest.raises(ProjectError, match="colour"):
        load(tmp_path)


def test_project_languages_are_checked(tmp_path: Path) -> None:
    def write(languages: str) -> None:
        (tmp_path / "cakeunbake.toml").write_text(
            f'[project]\nconsole = "ps2"\nlanguages = {languages}\n[[version]]\nname="a"\ndump="b"\n'
        )

    write('["c", "cpp", "asm"]')
    assert load(tmp_path).languages == ("c", "cpp", "asm")
    write('["c", "rust"]')
    with pytest.raises(plugins.PluginError, match="no language named rust"):
        load(tmp_path)
    write('"c"')
    with pytest.raises(ProjectError, match="list of language names"):
        load(tmp_path)


def test_runner_from_environment(n64_tree: Tree, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CAKEUNBAKE_RUNNER", "queue --class Normal --")
    assert load(n64_tree.root).runner == ("queue", "--class", "Normal", "--")


def test_plugins_registry() -> None:
    assert {"n64", "ps2"} <= set(plugins.available())
    assert plugins.load("n64").hash_algorithm == "sha1"
    with pytest.raises(plugins.PluginError):
        plugins.load("dreamcast")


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


def test_cli_without_a_project(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["verify"]) == 1
    assert "no cakeunbake.toml" in capsys.readouterr().err
    assert main(["plugins"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Console x Language\n")
    assert "Nintendo 64" in out and "PlayStation 2" in out


def test_removed_commands_are_gone(n64_tree: Tree) -> None:
    for name in ("map", "split", "build", "cache", "helpers"):
        with pytest.raises(SystemExit):
            main(["--project", str(n64_tree.root), name])


def test_lone_dig_and_proposal(tmp_path: Path) -> None:
    from conftest import ps2_elf

    dump = tmp_path / "program.elf"
    dump.write_bytes(ps2_elf())
    out = tmp_path / "dig"
    assert main(["dig", "--dump", str(dump), "--console", "ps2", "--out", str(out)]) == 0
    assert (out / "table1-finds.tsv").is_file() and (out / "table2-files.tsv").is_file()
    assert main(["proposal", str(out), "--console", "ps2"]) == 0
    assert (out / "proposal.txt").read_text().startswith("SOURCE CODING SCHEME PROPOSAL")
    assert main(["dig", "--dump", str(dump)]) == 1


def test_missing_dump_is_named(n64_tree: Tree, capsys: pytest.CaptureFixture[str]) -> None:
    n64_tree.dump.unlink()
    assert main(["--project", str(n64_tree.root), "dig"]) == 1
    assert "place the owner's dump" in capsys.readouterr().err


def test_verify_passes_on_the_image_and_fails_on_a_changed_one(n64_tree: Tree) -> None:
    root = n64_tree.root
    seed_n64_map(n64_tree)
    seed_n64_build(n64_tree)
    assert main(["--project", str(root), "verify"]) == 0
    image = root / "build" / "us" / "us.z64"
    data = bytearray(image.read_bytes())
    data[0x1000] ^= 1
    image.write_bytes(bytes(data))
    assert main(["--project", str(root), "verify"]) == 1
