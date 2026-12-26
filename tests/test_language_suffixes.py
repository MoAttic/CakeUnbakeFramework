"""The core owns no suffix list: every guardrail that asks what a file is asks the installed language plugins."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fakes import FakeEntry, Zig, install

from cakeunbake import language
from cakeunbake.dig.strings import classify
from cakeunbake.guard.cache import CI_FILE, write_template
from cakeunbake.guard.hygiene import has_c_family
from cakeunbake.guard.quality import header_findings, unit_tests
from cakeunbake.language import LanguagePlugin
from cakeunbake.phase1.model import Unit
from cakeunbake.plugin import PluginError


class Quill(LanguagePlugin):
    """A made up C dialect: nothing in the core can know its suffixes."""

    name = "quill"
    title = "Quill"
    suffixes = (".qc", ".qh")
    headers = (".qh",)
    dialect = "c"


class QuillPlus(LanguagePlugin):
    name = "quillpp"
    title = "Quill++"
    suffixes = (".qpp", ".qhh")
    headers = (".qhh",)
    dialect = "c++"


@pytest.fixture(autouse=True)
def quill_only(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    install(monkeypatch, languages=[FakeEntry("quill", Quill()), FakeEntry("quillpp", QuillPlus())])
    yield
    language.registry.cache_clear()


def test_the_c_family_is_whatever_the_plugins_say() -> None:
    assert has_c_family([Path("a.qc")]) and has_c_family([Path("A.QHH")])
    assert not has_c_family([Path("a.c"), Path("a.py")])
    assert language.c_family_suffixes() == (".qc", ".qh", ".qpp", ".qhh")
    assert language.suffixes() == language.c_family_suffixes()


def test_unit_tests_are_the_c_family_units_that_are_not_headers(tmp_path: Path) -> None:
    files = [tmp_path / "tests" / name for name in ("a.qc", "b.qpp", "c.qh", "d.c")]
    assert unit_tests(tmp_path, files) == files[:2]


def test_the_c23_rule_reads_headers_by_dialect(tmp_path: Path) -> None:
    plain = tmp_path / "plain.qh"
    plain.write_text("int a;\n")
    plus = tmp_path / "plus.qhh"
    plus.write_text("int b;\n")
    unit = tmp_path / "unit.qc"
    unit.write_text("namespace n {}\n")
    found = header_findings(tmp_path, [plain, plus, unit])
    assert [(f.rule, f.path) for f in found] == [("quality.c23-header", "plus.qhh")]


def test_the_ci_script_scans_the_suffixes_of_the_plugins(tmp_path: Path) -> None:
    write_template(tmp_path)
    script = (tmp_path / CI_FILE).read_text()
    assert "-- ':(icase)*.qc' ':(icase)*.qh' ':(icase)*.qpp' ':(icase)*.qhh')" in script
    assert "@UNITS@" not in script and ":(icase)*.c'" not in script


def test_a_unit_stem_drops_only_an_owned_suffix() -> None:
    assert Unit("game/a.qc", "text", 0, 4, "c").stem == "game/a"
    assert Unit("game/a.c", "text", 0, 4, "c").stem == "game/a.c"


def test_a_source_string_is_one_an_installed_language_owns() -> None:
    assert classify("src/a.qc") == "source path"
    assert classify("assert: src/a.qc:12") == "assert path"
    assert classify("src/a.c") != "source path"


@pytest.mark.parametrize("dialect", ["", "zig"])
def test_a_language_with_no_known_dialect_fails_fast(monkeypatch: pytest.MonkeyPatch, dialect: str) -> None:
    class Lost(Zig):
        pass

    Lost.dialect = dialect
    install(monkeypatch, languages=[FakeEntry("zig", Lost())])
    with pytest.raises(PluginError, match="needs a dialect, one of c, c\\+\\+, asm, other"):
        language.registry()
