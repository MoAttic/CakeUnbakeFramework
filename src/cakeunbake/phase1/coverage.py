"""Blob coverage of the image and data coverage of the program.

Phase 0 maps every byte of the image. `versions/<v>/blobs.tsv` lists contiguous named spans by file offset, each
with a kind. A tree that keeps the table must cover the whole image with no gap, no overlap and no unnamed span,
and the spans put back together must hash to the hash of record. A verify receipt that says the rebuild differs
fails the same check.

External media and asset blobs (kinds `asset` and `media`) stay Phase 0 spans until Phase 3 decodes them. They are
never program data. Phase 1 counts the program data units (`data`, `rodata`, `sdata`, `bss`) next to the code
units, and holds the data bytes of the loaded regions against them once the tree keeps the table.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from cakeunbake import tsv
from cakeunbake.phase1.model import Symbol, Unit, read_table
from cakeunbake.plugin import ConsolePlugin
from cakeunbake.program import Program
from cakeunbake.project import Project, Version

BLOB_COLUMNS = ("name", "start", "end", "kind")
EXTERNAL_KINDS = ("asset", "media")
"""Spans no region covers: kept as blobs in Phase 0, decoded in Phase 3, never counted as program data."""
DATA_KINDS = ("data", "rodata", "sdata", "bss")
"""The unit kinds that are program data. Code units are kind `code`."""


@dataclass(frozen=True)
class Blob:
    name: str
    start: int
    end: int
    kind: str


@dataclass(frozen=True)
class Coverage:
    """How the spans cover an image. `size` is None when the image size is unknown."""

    size: int | None
    covered: int
    gaps: tuple[tuple[int, int], ...] = ()
    overlaps: tuple[tuple[str, str], ...] = ()
    unnamed: int = 0
    empty: int = 0
    beyond: int = 0

    @property
    def ok(self) -> bool:
        return not (self.gaps or self.overlaps or self.unnamed or self.empty or self.beyond)

    def problems(self) -> list[str]:
        out = [f"gap 0x{a:08x} to 0x{b:08x}" for a, b in self.gaps]
        out += [f"{a} overlaps {b}" for a, b in self.overlaps]
        out += [f"{self.unnamed} unnamed spans"] if self.unnamed else []
        out += [f"{self.empty} empty spans"] if self.empty else []
        out += [f"{self.beyond} bytes past the image"] if self.beyond else []
        return out


def blobs_path(version_dir: Path) -> Path:
    return version_dir / "blobs.tsv"


def read_blobs(version_dir: Path) -> list[Blob]:
    _columns, rows = read_table(blobs_path(version_dir), BLOB_COLUMNS)
    return [Blob(r["name"], int(r["start"], 16), int(r["end"], 16), r["kind"]) for r in rows]


def write_blobs(version_dir: Path, blobs: Sequence[Blob]) -> None:
    tsv.write(
        blobs_path(version_dir), BLOB_COLUMNS, [(b.name, f"0x{b.start:08x}", f"0x{b.end:08x}", b.kind) for b in blobs]
    )


def blob_coverage(blobs: Sequence[Blob], size: int | None) -> Coverage:
    """The spans against the image: every byte from 0 to `size` in exactly one named span."""
    gaps: list[tuple[int, int]] = []
    overlaps: list[tuple[str, str]] = []
    unnamed = empty = covered = 0
    cursor = 0
    last = ""
    for blob in sorted(blobs, key=lambda b: (b.start, b.end, b.name)):
        if not blob.name:
            unnamed += 1
        if blob.end <= blob.start:
            empty += 1
            continue
        if blob.start > cursor:
            gaps.append((cursor, blob.start))
        elif blob.start < cursor:
            overlaps.append((blob.name, last))
        covered += max(0, blob.end - max(blob.start, cursor))
        if blob.end > cursor:
            cursor = blob.end
            last = blob.name
    beyond = 0
    if size is not None:
        if cursor < size:
            gaps.append((cursor, size))
        beyond = max(0, cursor - size)
    counted = min(covered, size) if size is not None else covered
    return Coverage(size, counted, tuple(gaps), tuple(overlaps), unnamed, empty, beyond)


def derive_blobs(program: Program) -> list[Blob]:
    """The spans of an image from its regions: a header, one span per region with bytes, and a blob for every byte
    no region covers. The result has no gap, so a tree starts from it and renames or splits what it learns."""
    spans = sorted((r for r in program.regions if not r.nobits and r.size > 0), key=lambda r: r.offset)
    out: list[Blob] = []
    cursor = 0
    size = len(program.data)
    for index, region in enumerate(spans):
        start = max(region.offset, cursor)
        end = min(region.offset + region.size, size)
        if end <= start:
            continue
        if start > cursor:
            first = not out
            out.append(Blob("header" if first else f"blob_{cursor:08x}", cursor, start, "header" if first else "blob"))
        kind = "code" if region.code else ("rodata" if "rodata" in region.name.lower() else "data")
        out.append(Blob(region.name or f"region_{index}", start, end, kind))
        cursor = end
    if cursor < size:
        out.append(Blob(f"blob_{cursor:08x}", cursor, size, "blob"))
    return out


def roundtrip(data: bytes, blobs: Sequence[Blob]) -> bytes:
    """The image put back together from its spans in order."""
    return b"".join(data[b.start : b.end] for b in sorted(blobs, key=lambda b: (b.start, b.end)))


@dataclass(frozen=True)
class BlobCheck:
    """Phase 0 on one version: whether its blob table or verify receipt exist, and what they say."""

    version: str
    tracked: bool
    receipt: bool
    covered: int = 0
    size: int | None = None
    problems: tuple[str, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return not self.problems


def receipt_match(path: Path) -> bool | None:
    """What a verify receipt says: True or False for its `match`, or None when it is not a receipt."""
    try:
        said = json.loads(path.read_text(encoding="utf-8")).get("match")
    except (OSError, ValueError, AttributeError):
        return None
    return said if isinstance(said, bool) else None


def load_if_dumped(plugin: ConsolePlugin, version: Version) -> Program | None:
    """The program of a version, or None when the owner's dump is not in the tree."""
    if not version.dump.is_file():
        return None
    return plugin.unpack(version.dump.read_bytes(), version)


def check_blobs(project: Project, plugin: ConsolePlugin, version: Version, program: Program | None) -> BlobCheck:
    """A tree with a blob table must map every byte, hash back to the hash of record, and not hold a verify receipt
    that says the rebuild differs. Any verify receipt must carry a match verdict. A tree with neither is not asked."""
    folder = project.version_dir(version.name)
    receipt_path = project.build / version.name / "verify.json"
    tracked, receipt = blobs_path(folder).is_file(), receipt_path.is_file()
    if not tracked and not receipt:
        return BlobCheck(version.name, False, False)
    problems: list[str] = []
    covered = 0
    size: int | None = None
    if tracked:
        blobs = read_blobs(folder)
        size = len(program.data) if program is not None else None
        cov = blob_coverage(blobs, size)
        covered = cov.covered
        problems += [f"{p}" for p in cov.problems()]
        if program is not None and cov.ok:
            expected = version.hash or plugin.digest(program.data)
            if plugin.digest(roundtrip(program.data, blobs)) != expected:
                problems.append("the spans do not hash back to the hash of record")
    said = receipt_match(receipt_path) if receipt else True
    if said is None:
        problems.append("the verify receipt holds no match verdict")
    elif tracked and not said:
        problems.append("the verify receipt says the rebuild differs")
    return BlobCheck(version.name, tracked, receipt, covered, size, tuple(problems))


def _merged(ranges: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for a, b in sorted(ranges):
        if b <= a:
            continue
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


@dataclass(frozen=True)
class DataCoverage:
    """Phase 1 on one version: the data units next to the code units."""

    units: int
    unmapped: int
    unplaced_symbols: int
    mapped: int | None = None
    total: int | None = None

    @property
    def complete(self) -> bool:
        return self.unmapped == 0 and self.unplaced_symbols == 0 and (self.total is None or self.mapped == self.total)


def _minus(piece: tuple[int, int], cuts: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    out = [piece]
    for a, b in cuts:
        out = [p for lo, hi in out for p in ((lo, min(hi, a)), (max(lo, b), hi)) if p[0] < p[1]]
    return out


def external_spans(blobs: Sequence[Blob]) -> list[tuple[int, int]]:
    """The file spans of asset and media blobs, which are Phase 0 spans and never program data."""
    return [(b.start, b.end) for b in blobs if b.kind in EXTERNAL_KINDS]


def data_coverage(
    units: Sequence[Unit],
    symbols: Sequence[Symbol],
    program: Program | None,
    strict: bool,
    external: Sequence[tuple[int, int]] = (),
) -> DataCoverage:
    """Data units are placed and every data symbol sits in a mapped unit. With `strict` and a loaded program, the
    data regions (data, rodata, sdata and bss) are covered by data units. Asset and media blob spans, given by file
    offset in `external`, are cut out of the regions first: they stay blobs until Phase 3."""
    data_units = [u for u in units if u.kind in DATA_KINDS]
    unmapped = sum(1 for u in data_units if u.path.startswith("unmapped/"))
    mapped_paths = {u.path for u in units if not u.path.startswith("unmapped/")}
    unplaced = sum(1 for s in symbols if s.kind == "data" and s.unit not in mapped_paths)
    if not (strict and program is not None):
        return DataCoverage(len(data_units), unmapped, unplaced)
    spans = _merged([(u.start, u.end) for u in data_units if not u.path.startswith("unmapped/")])
    total = mapped = 0
    for region in [*program.regions, *(p.region for p in program.packed)]:
        if region.code or region.size <= 0:
            continue
        cuts: list[tuple[int, int]] = []
        if not region.nobits:
            for a, b in external:
                lo, hi = max(a, region.offset), min(b, region.offset + region.size)
                if lo < hi:
                    cuts.append((region.vaddr + lo - region.offset, region.vaddr + hi - region.offset))
        for lo, hi in _minus((region.vaddr, region.end), cuts):
            total += hi - lo
            for a, b in spans:
                mapped += max(0, min(b, hi) - max(a, lo))
    return DataCoverage(len(data_units), unmapped, unplaced, mapped, total)
