"""The one grading step between what a build measured and what counts exact.

A build judges bytes. A function whose bytes match still counts fuzzy while its source is not clean, so every command
that counts exact functions of a decomp reads the rows through `grade`.
"""

from __future__ import annotations

from cakeunbake.guard.cheats import TaintCache, clean_taints
from cakeunbake.project import Project


def grade(project: Project, rows: list[dict[str, str]], taints: TaintCache) -> list[dict[str, str]]:
    """The measured function rows, with each exact row of a function that is not clean source turned fuzzy.

    A demoted row keeps its score. The given rows are left as they are."""
    dirty: dict[str, dict[str, list[str]]] = {}
    out = []
    for row in rows:
        source = row["source"]
        if row["state"] == "exact" and source:
            if source not in dirty:
                dirty[source] = clean_taints(project.root, source, project.include, taints)
            if row["name"] in dirty[source]:
                row = {**row, "state": "fuzzy"}
        out.append(row)
    return out
