"""The console and language plugin seams and the Console x Language matrix, on fake plugins only."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fakes import FakeConsole, FakeEntry, Zig, install

from cakeunbake import language, plugin
from cakeunbake.cli import main
from cakeunbake.language import LanguagePlugin
from cakeunbake.plugin import ConsolePlugin, PluginError
from cakeunbake.project import Toolchain

TOY = FakeEntry("toy", FakeConsole())
ZIG = FakeEntry("zig", Zig())


@pytest.fixture(autouse=True)
def fresh_registry() -> Iterator[None]:
    language.registry.cache_clear()
    yield
    language.registry.cache_clear()


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, [TOY], [ZIG])


@pytest.mark.usefixtures("fakes")
def test_the_registries_hold_only_what_is_installed() -> None:
    assert plugin.available() == ["toy"] and language.available() == ["zig"]
    assert plugin.load("toy").title == "Toy Box" and language.load("zig").title == "Zig"
    with pytest.raises(PluginError, match="no console named n64: the installed console plugins are toy"):
        plugin.load("n64")
    with pytest.raises(PluginError, match="no language named c: the installed language plugins are zig"):
        language.load("c")


def test_nothing_installed_fails_fast(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    install(monkeypatch)
    with pytest.raises(PluginError, match="the installed console plugins are none"):
        plugin.load("toy")
    with pytest.raises(PluginError, match="no language plugin is installed"):
        language.title_of("a.c")
    assert main(["plugins"]) == 1
    assert "no console plugin is installed" in capsys.readouterr().err


@pytest.mark.usefixtures("fakes")
@pytest.mark.parametrize(
    ("path", "title", "header"), [("a.zig", "Zig", False), ("A.ZI", "Zig", True), ("notes.txt", "", False)]
)
def test_a_path_belongs_to_the_language_that_owns_its_suffix(path: str, title: str, header: bool) -> None:
    assert language.title_of(path) == title and language.is_header(path) is header
    assert language.header_suffixes() == (".zi",)


@pytest.mark.parametrize(
    ("group", "entry", "message"),
    [
        ("consoles", FakeEntry("toy", object()), "not a ConsolePlugin"),
        ("consoles", FakeEntry("other", FakeConsole()), "loads a console named toy"),
        ("languages", FakeEntry("zig", object()), "not a LanguagePlugin"),
        ("languages", FakeEntry("other", Zig()), "loads a language named zig"),
    ],
)
def test_a_broken_entry_point_fails_fast(
    monkeypatch: pytest.MonkeyPatch, group: str, entry: FakeEntry, message: str
) -> None:
    install(monkeypatch, **{group: [entry]})
    load = plugin.registry if group == "consoles" else language.registry
    with pytest.raises(PluginError, match=message):
        load()


def test_a_repeated_console_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, [TOY, TOY])
    with pytest.raises(PluginError, match="console name toy is claimed twice"):
        plugin.registry()


def test_a_claimed_suffix_or_name_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    class Twin(Zig):
        name = "twin"
        suffixes = (".ZIG",)

    install(monkeypatch, languages=[FakeEntry("twin", Twin()), ZIG])
    with pytest.raises(PluginError, match=r"suffix \.zig is claimed by both twin and zig"):
        language.registry()
    install(monkeypatch, languages=[ZIG, ZIG])
    with pytest.raises(PluginError, match="claimed twice"):
        language.registry()


def test_a_language_without_a_title_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    class Bare(Zig):
        title = ""

    install(monkeypatch, languages=[FakeEntry("zig", Bare())])
    with pytest.raises(PluginError, match="needs a name, a title and suffixes"):
        language.registry()


def test_the_base_classes_build_nothing_and_add_no_command() -> None:
    toolchain = Toolchain(family="toycc")
    with pytest.raises(NotImplementedError):
        LanguagePlugin().argv(FakeConsole(), toolchain, Path("a"), Path("b"), [])
    assert ConsolePlugin().supports_language(Zig())
    ConsolePlugin().register_cli(None)  # type: ignore[arg-type]
    assert FakeConsole().target_assemble_flags(toolchain) == ("-mtoyas",)


def test_an_unknown_compiler_family_fails_fast() -> None:
    with pytest.raises(PluginError, match=r"toy console knows no compiler family '': set .* to one of toycc"):
        FakeConsole().target_compile_flags(Toolchain())


@pytest.mark.usefixtures("fakes")
def test_a_console_that_refuses_a_language_is_marked_and_cannot_build_it(monkeypatch: pytest.MonkeyPatch) -> None:
    class Picky(FakeConsole):
        def supports_language(self, lang: LanguagePlugin) -> bool:
            return False

    assert language.matrix([Picky()])[3].split()[-1] == "no"
    with pytest.raises(PluginError, match="the toy console builds no Zig units"):
        Zig().argv(Picky(), Toolchain(family="toycc"), Path("a"), Path("b"), [])


@pytest.mark.usefixtures("fakes")
def test_the_plugins_command_prints_the_matrix(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["plugins"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Console x Language" and lines[2].split()[-1] == "Zig"
    assert lines[3].split()[0] == "toy" and lines[3].split()[-1] == "yes"
    assert "  zig: Zig, suffixes .zig .zi" in lines
