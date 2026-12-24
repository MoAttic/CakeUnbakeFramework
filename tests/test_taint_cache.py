"""The clean taint cache: same output as no cache, and each file read once however many sources use it."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest

from cakeunbake.guard import cheats
from cakeunbake.guard.cheats import TaintCache, clean_taints
from cakeunbake.guard.fields import Readers
from cakeunbake.phase1.report import MeasureCache

DIRTY_H = "typedef struct Padded {\n    u8 pad[8];\n} Padded;\ntypedef struct View {\n    s32 x;\n} View;\n"
WHOLE_H = '#include "dirty.h"\n\ntypedef struct Whole {\n    s32 x;\n} Whole;\n'
PLACE_H = "typedef struct Holder {\n    s32 field_0x10;\n} Holder;\n"


def make_tree(root: Path, sources: int) -> list[str]:
    (root / "include").mkdir()
    (root / "src").mkdir()
    (root / "include" / "dirty.h").write_text(DIRTY_H)
    (root / "include" / "whole.h").write_text(WHOLE_H)
    (root / "include" / "place.h").write_text(PLACE_H)
    names = []
    for i in range(sources):
        name = f"src/f{i}.c"
        body = (
            '#include "whole.h"\n#include "place.h"\n#include "dirty.h"\n#include "whole.h"\n\n'
            "void UsesWhole(Whole *w) {\n    w->x = 1;\n}\n\n"
            "void UsesPadded(Padded *p) {\n    p->pad[0] = 1;\n}\n\n"
            "void UsesHolder(Holder *h) {\n    s32 uVar1 = 1;\n    h->field_0x10 = uVar1;\n}\n\n"
            "void Both(Padded *p, Holder *h) {\n    p = 0;\n    h = 0;\n}\n\n"
            "void Clean(s32 *v) {\n    *v = 1;\n}\n"
        )
        (root / name).write_text(body)
        names.append(name)
    return names


def test_cached_result_equals_uncached_for_every_source(tmp_path: Path) -> None:
    names = make_tree(tmp_path, 4)
    cache = TaintCache()
    plain = {n: clean_taints(tmp_path, n) for n in names}
    for _ in range(2):
        assert {n: clean_taints(tmp_path, n, None, cache) for n in names} == plain
    assert plain[names[0]]["UsesPadded"] and plain[names[0]]["UsesHolder"]
    assert "Clean" not in plain[names[0]]
    assert "UsesWhole" not in plain[names[0]]
    assert list(plain[names[0]]["Both"]) == list(clean_taints(tmp_path, names[0], None, cache)["Both"])


def test_cache_never_changes_the_include_dirs_it_answers_for(tmp_path: Path) -> None:
    names = make_tree(tmp_path, 1)
    cache = TaintCache()
    default = clean_taints(tmp_path, names[0], None, cache)
    elsewhere = clean_taints(tmp_path, names[0], [tmp_path / "nowhere"], cache)
    assert elsewhere == clean_taints(tmp_path, names[0], [tmp_path / "nowhere"])
    assert clean_taints(tmp_path, names[0], None, cache) == default


def test_returned_dict_is_a_copy_the_cache_does_not_see_mutated(tmp_path: Path) -> None:
    names = make_tree(tmp_path, 1)
    cache = TaintCache()
    first = clean_taints(tmp_path, names[0], None, cache)
    expected = {k: list(v) for k, v in first.items()}
    first["UsesPadded"].append("junk")
    first["Extra"] = ["junk"]
    assert clean_taints(tmp_path, names[0], None, cache) == expected


def test_a_shared_cache_reads_each_file_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    names = make_tree(tmp_path, 6)
    reads: list[Path] = []
    original = Path.read_text

    def counting(self: Path, *args: object, **kwargs: object) -> str:
        reads.append(self)
        return original(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "read_text", counting)
    cache = TaintCache()
    for _ in range(3):
        for n in names:
            clean_taints(tmp_path, n, None, cache)
    inside = [p for p in reads if tmp_path in p.parents]
    headers = [p for p in inside if p.suffix == ".h"]
    # Each header is read twice, once for its includes and once for its structs, however many sources use it.
    assert len(headers) == 6
    assert all(headers.count(h) == 2 for h in set(headers))
    # Each source is read twice, for its includes and for its text, and no more over three passes.
    assert len([p for p in inside if p.suffix == ".c"]) == len(names) * 2


def test_tainted_structs_parse_once_per_header_across_sources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    names = make_tree(tmp_path, 5)
    calls: list[int] = []
    original = cheats._tainted_structs

    def counting(text: str, library: bool, readers: Readers | None) -> dict[str, list[str]]:
        calls.append(1)
        return original(text, library, readers)

    monkeypatch.setattr(cheats, "_tainted_structs", counting)
    cache = TaintCache()
    for n in names:
        clean_taints(tmp_path, n, None, cache)
    assert len(calls) == 3


def test_a_source_result_is_computed_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    names = make_tree(tmp_path, 1)
    calls: list[int] = []
    original = cheats.c_hits

    def counting(text: str, included: Sequence[cheats.Macro] = ()) -> list[cheats.Hit]:
        calls.append(1)
        return original(text, included)

    monkeypatch.setattr(cheats, "c_hits", counting)
    cache = TaintCache()
    for _ in range(4):
        clean_taints(tmp_path, names[0], None, cache)
    assert len(calls) == 1


def test_measure_cache_holds_one_taint_cache_and_one_line_reader(tmp_path: Path) -> None:
    taints = TaintCache()
    cache = MeasureCache(tmp_path, taints)
    assert cache.taints is taints
    assert cache.lines.root == tmp_path
