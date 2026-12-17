"""The one seam through which the framework starts heavy work: compiles, cross assembles and tool runs.

A shared build host can admit such work through a queue. The project file (`[host] runner`) or the
`CAKEUNBAKE_RUNNER` variable names a command prefix, and every heavy child runs behind it. With no prefix the
child runs directly. Tests replace `execute` to watch the seam.
"""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Result:
    argv: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str


class HostError(RuntimeError):
    """A heavy child that failed. The message holds its argv and the tail of its error output."""


def execute(argv: Sequence[str], cwd: Path | None) -> Result:
    proc = subprocess.run(list(argv), cwd=cwd, capture_output=True, text=True, check=False)
    return Result(tuple(argv), proc.returncode, proc.stdout, proc.stderr)


def run(argv: Sequence[str], runner: Sequence[str] = (), cwd: Path | None = None, check: bool = True) -> Result:
    """Run one heavy child behind the runner prefix. The prefix carries its own `--` when its tool needs one."""
    result = execute([*runner, *argv], cwd)
    if check and result.returncode != 0:
        tail = (result.stderr or result.stdout).strip().splitlines()[-5:]
        raise HostError(f"{' '.join(argv)} failed with {result.returncode}: " + " | ".join(tail))
    return result
