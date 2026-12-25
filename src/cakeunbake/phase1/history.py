"""Progress history: signed percentage and denominator deltas from git history of progress.json.

Walks `git log --reverse -- progress.json`, parses schema 2 carts, and computes exact
percentage deltas (`+` or `-`) and denominator changes whenever discovery or matching shifts
completion across versions.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from cakeunbake.project import ProjectError


def _floor_pct(part: int, total: int) -> float:
    return (10000 * int(part) // int(total)) / 100 if total else 0.0


@dataclass(frozen=True)
class Metrics:
    all_matched: int
    all_total: int
    code_matched: int
    code_total: int
    data_matched: int
    data_total: int
    funcs_matched: int
    funcs_total: int
    blobs_decoded: int
    blobs_total: int

    @property
    def all_pct(self) -> float:
        return _floor_pct(self.all_matched, self.all_total)

    @property
    def code_pct(self) -> float:
        return _floor_pct(self.code_matched, self.code_total)

    @property
    def data_pct(self) -> float:
        return _floor_pct(self.data_matched, self.data_total)

    @property
    def funcs_pct(self) -> float:
        return _floor_pct(self.funcs_matched, self.funcs_total)

    @property
    def blobs_pct(self) -> float:
        return _floor_pct(self.blobs_decoded, self.blobs_total)


@dataclass(frozen=True)
class HistoryEntry:
    sha: str
    short_sha: str
    date: str
    subject: str
    all_pct: float
    code_pct: float
    data_pct: float
    funcs_pct: float
    blobs_pct: float
    delta_all_pct: float
    delta_code_pct: float
    delta_data_pct: float
    delta_funcs_pct: float
    delta_blobs_pct: float
    funcs_matched: int
    funcs_total: int
    delta_funcs_matched: int
    delta_funcs_total: int
    all_matched: int
    all_total: int
    notes: list[str]


def parse_progress(raw: dict[str, Any]) -> Metrics | None:
    """Aggregate schema 2 progress.json carts into combined totals."""
    carts = raw.get("carts")
    if not isinstance(carts, list) or not carts:
        return None

    all_matched = 0
    all_total = 0
    code_matched = 0
    code_total = 0
    data_matched = 0
    data_total = 0
    funcs_matched = 0
    funcs_total = 0
    blobs_decoded = 0
    blobs_total = 0

    for cart in carts:
        if not isinstance(cart, dict):
            continue
        part = cart.get("partition")
        if isinstance(part, dict):
            hdr = int((part.get("header") or {}).get("bytes", 0))
            c_obj = part.get("code") or {}
            d_obj = part.get("data") or {}
            b_obj = part.get("blob") or {}
            u_obj = part.get("unknown") or {}
            f_obj = cart.get("functions") or {}

            c_m = int(c_obj.get("exact", c_obj.get("matched", 0)))
            c_t = int(c_obj.get("bytes", c_obj.get("total", 0)))
            d_m = int(d_obj.get("exact", d_obj.get("matched", 0)))
            d_t = int(d_obj.get("bytes", d_obj.get("total", 0)))
            b_m = int(b_obj.get("decoded", 0))
            b_t = int(b_obj.get("bytes", b_obj.get("total", 0)))
            u_t = int(u_obj.get("bytes", 0))
            f_m = int(f_obj.get("exact", f_obj.get("matched", 0)))
            f_t = int(f_obj.get("total", 0))
            all_matched += hdr + c_m + d_m + b_m
            all_total += hdr + c_t + d_t + b_t + u_t
        else:
            hdr = int((cart.get("header") or {}).get("bytes", 0))
            c_obj = cart.get("code") or {}
            d_obj = cart.get("data") or {}
            b_obj = cart.get("blobs") or {}
            f_obj = cart.get("functions") or {}

            c_m = int(c_obj.get("exact", c_obj.get("matched", 0)))
            c_t = int(c_obj.get("total", c_obj.get("bytes", 0)))
            d_m = int(d_obj.get("exact", d_obj.get("matched", 0)))
            d_t = int(d_obj.get("total", d_obj.get("bytes", 0)))
            b_m = int(b_obj.get("decoded", 0))
            b_t = int(b_obj.get("total", b_obj.get("bytes", 0)))
            f_m = int(f_obj.get("exact", f_obj.get("matched", 0)))
            f_t = int(f_obj.get("total", 0))
            rom_sz = int(cart.get("rom_size", 0))
            # Packed code and data have no ROM bytes of their own, their compressed blocks do. Snapshots from
            # before these were measured hold none.
            c_packed = c_obj.get("packed") or {}
            d_packed = d_obj.get("packed") or {}
            blocks = cart.get("packed_rom") or {}
            unpacked_m = int(c_packed.get("exact", 0)) + int(d_packed.get("exact", 0))
            unpacked_t = int(c_packed.get("total", 0)) + int(d_packed.get("total", 0))
            all_matched += hdr + c_m + d_m - unpacked_m + int(blocks.get("exact", 0)) + b_m
            parts = hdr + c_t + d_t - unpacked_t + int(blocks.get("total", 0)) + b_t
            all_total += rom_sz if rom_sz > 0 else parts

        code_matched += c_m
        code_total += c_t
        data_matched += d_m
        data_total += d_t
        blobs_decoded += b_m
        blobs_total += b_t
        funcs_matched += f_m
        funcs_total += f_t

    if all_total == 0:
        return None
    return Metrics(
        all_matched=all_matched,
        all_total=all_total,
        code_matched=code_matched,
        code_total=code_total,
        data_matched=data_matched,
        data_total=data_total,
        funcs_matched=funcs_matched,
        funcs_total=funcs_total,
        blobs_decoded=blobs_decoded,
        blobs_total=blobs_total,
    )


def _git(root: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=off", "-C", str(root), *args], capture_output=True, text=True, check=False
    )
    if proc.returncode != 0:
        raise ProjectError(f"git {' '.join(args)}: {proc.stderr.strip() or 'failed'}")
    return proc.stdout


def _diff_notes(prev: Metrics, cur: Metrics) -> list[str]:
    notes: list[str] = []
    if cur.funcs_total != prev.funcs_total:
        notes.append(f"funcs total {prev.funcs_total:,} to {cur.funcs_total:,}")
    if cur.code_total != prev.code_total:
        notes.append(f"code total {prev.code_total:,} to {cur.code_total:,}")
    if cur.data_total != prev.data_total:
        notes.append(f"data total {prev.data_total:,} to {cur.data_total:,}")
    if cur.blobs_total != prev.blobs_total:
        notes.append(f"blobs total {prev.blobs_total:,} to {cur.blobs_total:,}")
    return notes


def extract_history(root: Path, progress_path: str = "progress.json") -> list[HistoryEntry]:
    """Extract every commit where progress.json percentages or totals changed."""
    log_out = _git(root, "log", "--reverse", "--format=%H\x1f%cI\x1f%s", "--", progress_path)
    entries: list[HistoryEntry] = []
    prev: Metrics | None = None

    for line in log_out.splitlines():
        if not line.strip():
            continue
        parts = line.split("\x1f", 2)
        if len(parts) != 3:
            continue
        sha, date_iso, subject = parts
        proc = subprocess.run(
            ["git", "-C", str(root), "show", f"{sha}:{progress_path}"], capture_output=True, text=True, check=False
        )
        if proc.returncode != 0:
            continue
        try:
            raw = json.loads(proc.stdout)
        except json.JSONDecodeError:
            continue
        cur = parse_progress(raw)
        if cur is None:
            continue

        if prev is None:
            d_all = round(cur.all_pct, 2)
            d_code = round(cur.code_pct, 2)
            d_data = round(cur.data_pct, 2)
            d_funcs = round(cur.funcs_pct, 2)
            d_blobs = round(cur.blobs_pct, 2)
            d_fm = cur.funcs_matched
            d_ft = cur.funcs_total
            notes = ["initial snapshot"]
            changed = True
        else:
            d_all = round(cur.all_pct - prev.all_pct, 2)
            d_code = round(cur.code_pct - prev.code_pct, 2)
            d_data = round(cur.data_pct - prev.data_pct, 2)
            d_funcs = round(cur.funcs_pct - prev.funcs_pct, 2)
            d_blobs = round(cur.blobs_pct - prev.blobs_pct, 2)
            d_fm = cur.funcs_matched - prev.funcs_matched
            d_ft = cur.funcs_total - prev.funcs_total
            notes = _diff_notes(prev, cur)
            changed = any(
                (
                    d_all != 0.0,
                    d_code != 0.0,
                    d_data != 0.0,
                    d_funcs != 0.0,
                    d_blobs != 0.0,
                    d_fm != 0,
                    d_ft != 0,
                    bool(notes),
                )
            )

        if changed:
            entries.append(
                HistoryEntry(
                    sha=sha,
                    short_sha=sha[:8],
                    date=date_iso[:10],
                    subject=subject.strip(),
                    all_pct=cur.all_pct,
                    code_pct=cur.code_pct,
                    data_pct=cur.data_pct,
                    funcs_pct=cur.funcs_pct,
                    blobs_pct=cur.blobs_pct,
                    delta_all_pct=d_all,
                    delta_code_pct=d_code,
                    delta_data_pct=d_data,
                    delta_funcs_pct=d_funcs,
                    delta_blobs_pct=d_blobs,
                    funcs_matched=cur.funcs_matched,
                    funcs_total=cur.funcs_total,
                    delta_funcs_matched=d_fm,
                    delta_funcs_total=d_ft,
                    all_matched=cur.all_matched,
                    all_total=cur.all_total,
                    notes=notes,
                )
            )
            prev = cur

    return entries


def format_signed(val: float) -> str:
    if val == 0.0:
        return "0.00%"
    sign = "+" if val > 0 else ""
    return f"{sign}{val:.2f}%"


def format_markdown(entries: list[HistoryEntry]) -> str:
    """Format history entries as a compact Markdown table, newest first."""
    lines = [
        "| Date | Commit | All | Code | Data | Functions | Blobs | Change |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for e in reversed(entries):
        desc = e.subject.replace("|", "/")
        if e.notes and e.notes != ["initial snapshot"]:
            desc = f"{desc} ({', '.join(e.notes)})"
        lines.append(
            f"| {e.date} | `{e.short_sha}` | {e.all_pct:.2f}% ({format_signed(e.delta_all_pct)}) | "
            f"{e.code_pct:.2f}% ({format_signed(e.delta_code_pct)}) | "
            f"{e.data_pct:.2f}% ({format_signed(e.delta_data_pct)}) | "
            f"{e.funcs_pct:.2f}% ({format_signed(e.delta_funcs_pct)}) | "
            f"{e.blobs_pct:.2f}% ({format_signed(e.delta_blobs_pct)}) | {desc} |"
        )
    return "\n".join(lines)


def format_json(entries: list[HistoryEntry]) -> str:
    """Serialize history entries as JSON."""
    return json.dumps([asdict(e) for e in entries], indent=2)
