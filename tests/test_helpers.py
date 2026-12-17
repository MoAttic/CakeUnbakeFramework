"""Tests for packaged build helpers and the `cakeunbake helpers` CLI command."""

from __future__ import annotations

import importlib.resources
import tomllib
from pathlib import Path

import pytest

from cakeunbake.cli import main
from cakeunbake.resources import cc_cache

MAKE_HELPERS = (
    "asm_deps.py",
    "fill_data.py",
    "fsplit_pass.py",
    "hdrkey.c",
    "hilo_hazard.py",
    "keep_dates.py",
    "nm_pick.py",
    "stamp_sweep.py",
    "stamprec.c",
    "strip_align.py",
    "textcut_pass.py",
    "unreloc_pass.py",
)


def test_helpers_cli_paths_and_files(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["helpers"]) == 0
    make_dir = Path(capsys.readouterr().out.strip())
    assert make_dir.is_absolute() and make_dir.is_dir()
    for name in MAKE_HELPERS:
        path = make_dir / name
        assert path.is_file(), f"missing make helper: {name}"
        if path.suffix == ".py":
            compile(path.read_text(encoding="utf-8"), str(path), "exec")

    assert main(["helpers", "--cc-cache"]) == 0
    cache_path = Path(capsys.readouterr().out.strip())
    assert cache_path.is_absolute() and cache_path.is_file() and cache_path.name == "cc_cache.py"

    assert main(["helpers", "--cc-front"]) == 0
    front_path = Path(capsys.readouterr().out.strip())
    assert front_path.is_absolute() and front_path.is_file() and front_path.name == "cc_front.sh"


def test_helpers_packaged_via_importlib_and_pyproject() -> None:
    res_root = importlib.resources.files("cakeunbake.resources")
    assert res_root.joinpath("cc_cache.py").is_file()
    assert res_root.joinpath("cc_front.sh").is_file()

    make_root = importlib.resources.files("cakeunbake.resources.make")
    for name in MAKE_HELPERS:
        assert make_root.joinpath(name).is_file(), f"not packaged: {name}"

    pyproject = tomllib.loads((Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(encoding="utf-8"))
    package_data = pyproject["tool"]["setuptools"]["package-data"]
    assert "cakeunbake" in package_data


def test_cc_cache_helpers_basic() -> None:
    assert cc_cache.parse(["-O2", "unit.i", "-o", "unit.s"]) == ("unit.i", "unit.s")
    assert cc_cache.parse(["-O2", "unit.c", "-o", "unit.o"]) is None
    assert cc_cache.store_put(["python3", "-m", "cakeunbake.objcache", "/tmp/s", "100", "put", "a.o"]) is True
    assert cc_cache.store_put(["python3", "-m", "cakeunbake.objcache", "/tmp/s", "100", "get", "a.o"]) is False
