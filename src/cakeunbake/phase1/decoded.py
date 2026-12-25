"""Write `build/<v>/blobs-decoded.json` from a table of decoded blob rows.

The table is a TOML file with `schema = 1` and one `[blob.<name>]` table per row. A row is decoded when its `state` is
`decoded`. It names a `type`, says `exact = true` when an encoder writes the same bytes again from the decoded content
and `exact = false` when only a decoder or a token replay accepted them, and names, under `rom.<version>`, one or more
`[start, end]` ranges by file offset. Every decoded row of the version must name at least one range and each range must
lie inside the dump. The dump must hash to the hash of record. Anything else stops the run with the row named: nothing
is clamped and nothing is skipped. Rows that are only observed are not written, and container rows may overlap the rows
decoded from them.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

from cakeunbake.plugin import ConsolePlugin
from cakeunbake.project import Project, ProjectError, Version

SCHEMA = 1


def decoded_spans(table: dict[str, Any], version: str, size: int, where: Path) -> list[tuple[int, int, str, str, bool]]:
    """The decoded spans of one version as (start, end, name, kind, exact), in file order."""
    if table.get("schema") != SCHEMA:
        raise ProjectError(f"{where} has an unknown schema: expected {SCHEMA}")
    spans: list[tuple[int, int, str, str, bool]] = []
    for name, row in table.get("blob", {}).items():
        if row.get("state") != "decoded":
            continue
        ranges = row.get("rom", {}).get(version)
        if ranges is None:
            continue
        if not row.get("type"):
            raise ProjectError(f"{where}: row {name} has no type")
        if not ranges:
            raise ProjectError(f"{where}: row {name} names no range for {version}")
        if not isinstance(row.get("exact"), bool):
            raise ProjectError(f"{where}: row {name} says no exact = true or false")
        for pair in ranges:
            if len(pair) != 2 or not 0 <= pair[0] < pair[1] <= size:
                raise ProjectError(f"{where}: row {name} has range {pair!r} outside the {size} byte dump")
            spans.append((pair[0], pair[1], name, row["type"], row["exact"]))
    spans.sort(key=lambda s: (s[0], -s[1], s[2]))
    return spans


def write_decoded(project: Project, plugin: ConsolePlugin, version: Version, table_path: Path) -> str:
    """Write the decoded spans of one version beside its build tables and say what they cover."""
    if not version.dump.is_file():
        raise ProjectError(f"version {version.name}: the dump {version.dump} is not there")
    data = version.dump.read_bytes()
    if version.hash and plugin.digest(data) != version.hash:
        raise ProjectError(f"{version.dump} does not hash to the hash of record")
    if not table_path.is_file():
        raise ProjectError(f"{table_path} is not there")
    table = tomllib.loads(table_path.read_text(encoding="utf-8"))
    spans = decoded_spans(table, version.name, len(data), table_path)
    out = [{"start": s, "end": e, "name": n, "kind": k, "exact": x} for s, e, n, k, x in spans]
    target = project.build / version.name / "blobs-decoded.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(out, indent=0) + "\n", encoding="utf-8")
    covered = 0
    end = 0
    for s, e, *_ in spans:
        covered += max(0, e - max(s, end))
        end = max(end, e)
    return f"decoded {version.name}: {len(out)} decoded spans, {covered} distinct bytes"
