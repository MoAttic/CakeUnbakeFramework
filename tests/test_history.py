"""Tests for cakeunbake.phase1.history signed delta and denominator tracking."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from cakeunbake.phase1.history import extract_history, format_json, format_markdown, parse_progress


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


def _progress(code_m: int, code_t: int, funcs_m: int, funcs_t: int) -> dict[str, object]:
    return {
        "schema": 2,
        "carts": [
            {
                "version": "us",
                "functions": {"matched": funcs_m, "fuzzy": 0, "total": funcs_t, "asm": 0},
                "partition": {
                    "header": {"bytes": 4096},
                    "code": {"bytes": code_t, "matched": code_m},
                    "data": {"bytes": 1000, "matched": 500},
                    "blob": {"bytes": 4000, "decoded": 4000},
                    "unknown": {"bytes": 0},
                },
            }
        ],
    }


def test_extract_history_tracks_gains_and_denominator_drops(tmp_path: Path) -> None:
    _git(tmp_path, "init")
    _git(tmp_path, "config", "user.name", "Test")
    _git(tmp_path, "config", "user.email", "test@example.com")

    pj = tmp_path / "progress.json"
    pj.write_text(json.dumps(_progress(500, 1000, 50, 100)), encoding="utf-8")
    _git(tmp_path, "add", "progress.json")
    _git(tmp_path, "commit", "-m", "chore: initial baseline")

    # Matching gain (+)
    pj.write_text(json.dumps(_progress(750, 1000, 75, 100)), encoding="utf-8")
    _git(tmp_path, "commit", "-am", "feat: match 25 functions")

    # No-op progress commit should be skipped
    (tmp_path / "progress.json").write_text(json.dumps(_progress(750, 1000, 75, 100), indent=2), encoding="utf-8")
    _git(tmp_path, "commit", "-am", "chore: reformat progress json")

    # Discovery drop (-): overlay adds 50 new functions and 500 code bytes
    pj.write_text(json.dumps(_progress(750, 1500, 75, 150)), encoding="utf-8")
    _git(tmp_path, "commit", "-am", "feat: discover overlay functions")

    entries = extract_history(tmp_path)
    assert len(entries) == 3
    assert entries[0].notes == ["initial snapshot"]
    assert entries[1].delta_code_pct == 25.0
    assert entries[1].delta_funcs_pct == 25.0
    assert entries[2].delta_code_pct == -25.0
    assert entries[2].delta_funcs_pct == -25.0
    assert "funcs total 100 to 150" in entries[2].notes
    assert "code total 1,000 to 1,500" in entries[2].notes

    md = format_markdown(entries)
    assert "-25.00%" in md
    assert "+25.00%" in md
    parsed = json.loads(format_json(entries))
    assert len(parsed) == 3


def test_parse_canonical_report_schema(tmp_path: Path) -> None:
    _git(tmp_path, "init")
    _git(tmp_path, "config", "user.name", "Test")
    _git(tmp_path, "config", "user.email", "test@example.com")
    pj = tmp_path / "progress.json"
    pj.write_text(
        json.dumps(
            {
                "schema": 2,
                "carts": [
                    {
                        "version": "us",
                        "rom_size": 10000,
                        "header": {"bytes": 1000},
                        "code": {"exact": 500, "fuzzy": 200, "matched": 700, "total": 1000},
                        "data": {"exact": 0, "fuzzy": 0, "matched": 0, "total": 1000},
                        "blobs": {"decoded": 0, "total": 7000},
                        "functions": {"exact": 10, "fuzzy": 5, "matched": 15, "total": 20},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    _git(tmp_path, "add", "progress.json")
    _git(tmp_path, "commit", "-m", "feat: canonical report schema")
    entries = extract_history(tmp_path)
    assert len(entries) == 1
    assert entries[0].code_pct == 50.0
    assert entries[0].funcs_pct == 50.0
    assert entries[0].all_pct == 15.0


def test_compressed_blocks_count_as_their_rom_bytes() -> None:
    cart = {
        "header": {"bytes": 1000},
        "code": {"exact": 500, "total": 1000, "packed": {"exact": 200, "total": 400}},
        "data": {"exact": 300, "total": 600, "packed": {"exact": 100, "total": 200}},
        "packed_rom": {"exact": 150, "total": 300},
        "blobs": {"decoded": 0, "total": 700},
    }
    for extra in ({"rom_size": 3000}, {}):
        got = parse_progress({"schema": 2, "carts": [{**cart, **extra}]})
        assert got is not None
        assert (got.all_matched, got.all_total) == (1650, 3000)
        assert (got.code_matched, got.code_total) == (500, 1000)
