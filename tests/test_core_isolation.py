"""The core names no concrete plugin, and it imports and runs with none of them."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[1] / "src" / "cakeunbake"
CONCRETE = ("cakeunbake_n64", "cakeunbake_ps2", "cakeunbake_c", "cakeunbake_cpp", "cakeunbake_asm")
NAMED = re.compile(r"\b(?:" + "|".join(CONCRETE) + r")\b|cakeunbake\.plugins\b")

IMPORT_ALL = """
import importlib, pkgutil, sys

for name in sys.argv[1:]:
    sys.modules[name] = None

import cakeunbake

for found in pkgutil.walk_packages(cakeunbake.__path__, "cakeunbake."):
    if found.name != "cakeunbake.__main__":
        importlib.import_module(found.name)
"""


def test_the_core_names_no_concrete_plugin() -> None:
    sources = sorted(CORE.rglob("*.py"))
    assert sources
    found = [
        f"{path.relative_to(CORE)}: {match.group(0)}"
        for path in sources
        for match in NAMED.finditer(path.read_text(encoding="utf-8"))
    ]
    assert found == []


def test_the_old_plugin_folder_and_language_map_are_gone() -> None:
    assert not (CORE / "plugins").exists()
    assert not (CORE / "dig" / "language.py").exists()


def test_every_core_module_imports_with_no_concrete_plugin() -> None:
    done = subprocess.run([sys.executable, "-c", IMPORT_ALL, *CONCRETE], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
