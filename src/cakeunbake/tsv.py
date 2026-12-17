"""Tab separated tables: one header line, then one row per line, written byte for byte the same on every run."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path


def escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


def cell(value: object) -> str:
    if value is None:
        return ""
    return escape(str(value))


def write(path: Path, columns: Sequence[str], rows: Iterable[Sequence[object] | Mapping[str, object]]) -> int:
    """Write a table. A row is a sequence in column order or a mapping by column name. Returns the row count."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["\t".join(columns)]
    for row in rows:
        values = [row.get(c) for c in columns] if isinstance(row, Mapping) else list(row)
        if len(values) != len(columns):
            raise ValueError(f"{path.name}: a row has {len(values)} cells for {len(columns)} columns")
        lines.append("\t".join(cell(v) for v in values))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(lines) - 1


def columns(path: Path) -> list[str]:
    """The header of a table. A missing or empty file has no columns."""
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        head = handle.readline().rstrip("\r\n")
    return head.split("\t") if head else []


def read(path: Path) -> list[dict[str, str]]:
    """The rows of a table as mappings by column name. A missing file reads as no rows."""
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines:
        return []
    head = lines[0].split("\t")
    return [dict(zip(head, line.split("\t"), strict=False)) for line in lines[1:] if line]
