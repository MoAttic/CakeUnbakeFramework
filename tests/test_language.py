"""The language plugin seam and the Console x Language matrix."""

from __future__ import annotations

from pathlib import Path

import pytest

from cakeunbake import language, plugin
from cakeunbake.cli import main
from cakeunbake.language import LanguagePlugin
from cakeunbake.plugin import PluginError


class FakeEntry:
    def __init__(self, name: str, value: object) -> None:
        self.name = name
        self._value = value

    def load(self) -> object:
        return self._value


class Zig(LanguagePlugin):
    name = "zig"
    title = "Zig"
    suffixes = (".zig",)


@pytest.fixture(autouse=True)
def fresh_registry() -> None:
    language.registry.cache_clear()
    yield
    language.registry.cache_clear()


def entries(monkeypatch: pytest.MonkeyPatch, *found: FakeEntry) -> None:
    monkeypatch.setattr(language, "entry_points", lambda group: list(found) if group == language.GROUP else [])
    language.registry.cache_clear()


def test_the_built_in_languages_are_c_cpp_and_asm() -> None:
    assert language.available() == ["c", "cpp", "asm"]
    assert [lang.title for lang in language.registry()] == ["C", "C++", "ASM"]


def test_the_entry_point_group_is_declared_in_the_package() -> None:
    assert language.GROUP == "cakeunbake.languages"
    text = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text()
    assert '[project.entry-points."cakeunbake.languages"]' in text
    for name in ("c", "cpp", "asm"):
        assert f'{name} = "cakeunbake.language:' in text


@pytest.mark.parametrize(
    ("path", "title", "header"),
    [
        ("a.c", "C", False),
        ("a.h", "C", True),
        ("A.H", "C", True),
        ("A.C", "C", False),
        ("a.cpp", "C++", False),
        ("a.hpp", "C++", True),
        ("A.HPP", "C++", True),
        ("a.S", "ASM", False),
    ],
)
def test_a_path_belongs_to_one_language(path: str, title: str, header: bool) -> None:
    assert language.title_of(path) == title and language.is_header(path) is header


def test_an_unknown_suffix_belongs_to_no_language() -> None:
    assert language.for_path("notes.txt") is None and language.title_of("notes.txt") == ""
    assert not language.is_header("notes.txt")


def test_header_suffixes_cover_c_and_cpp() -> None:
    assert set(language.header_suffixes()) == {".h", ".hpp", ".hh", ".hxx"}


def test_an_entry_point_adds_a_language(monkeypatch: pytest.MonkeyPatch) -> None:
    entries(monkeypatch, FakeEntry("zig", Zig()))
    assert language.available() == ["c", "cpp", "asm", "zig"]
    assert language.title_of("a.zig") == "Zig" and language.load("zig").name == "zig"


def test_an_entry_point_that_is_no_language_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    entries(monkeypatch, FakeEntry("zig", object()))
    with pytest.raises(PluginError, match="not a LanguagePlugin"):
        language.registry()


def test_an_entry_point_named_unlike_its_language_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    entries(monkeypatch, FakeEntry("other", Zig()))
    with pytest.raises(PluginError, match="loads a language named zig"):
        language.registry()


def test_a_claimed_suffix_or_name_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    class Twin(Zig):
        suffixes = (".c",)

    entries(monkeypatch, FakeEntry("zig", Twin()))
    with pytest.raises(PluginError, match=r"suffix \.c is claimed by both c and zig"):
        language.registry()

    class Upper(Zig):
        suffixes = (".H",)

    entries(monkeypatch, FakeEntry("zig", Upper()))
    with pytest.raises(PluginError, match=r"suffix \.H is claimed by both c and zig"):
        language.registry()

    class Same(Zig):
        name = "c"

    entries(monkeypatch, FakeEntry("c", Same()))
    with pytest.raises(PluginError, match="claimed twice"):
        language.registry()


def test_a_language_without_a_title_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    class Bare(Zig):
        title = ""

    entries(monkeypatch, FakeEntry("zig", Bare()))
    with pytest.raises(PluginError, match="needs a name, a title and suffixes"):
        language.registry()


def test_an_unknown_language_name_fails_fast() -> None:
    with pytest.raises(PluginError, match="no language named rust"):
        language.load("rust")


def test_the_base_language_builds_nothing() -> None:
    with pytest.raises(NotImplementedError):
        Zig().argv(plugin.load("n64"), None, Path("a"), Path("b"), [])  # type: ignore[arg-type]


def test_the_matrix_lists_every_console_against_every_language() -> None:
    lines = language.matrix([plugin.load(n) for n in plugin.available()])
    assert lines[0] == "Console x Language"
    header = lines[2].split()
    assert header[:1] == ["Console"] and header[-3:] == ["C", "C++", "ASM"]
    rows = {line.split()[0]: line for line in lines[3:5]}
    assert set(rows) == {"n64", "ps2"}
    assert all(line.split()[-3:] == ["yes", "yes", "yes"] for line in rows.values())
    assert "  asm: ASM, suffixes .s .S .asm .inc" in lines


def test_the_matrix_says_no_for_a_language_a_console_cannot_build(monkeypatch: pytest.MonkeyPatch) -> None:
    entries(monkeypatch, FakeEntry("zig", Zig()))
    lines = language.matrix([plugin.load("n64")])
    assert lines[2].split()[-1] == "Zig" and lines[3].split()[-1] == "no"


def test_the_plugins_command_prints_the_matrix(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["plugins"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Console x Language\n") and "n64" in out and "ps2" in out
    assert "hash of record" not in out
