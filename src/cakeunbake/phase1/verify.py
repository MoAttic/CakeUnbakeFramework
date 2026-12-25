"""The verify command: the rebuilt image against the hash of record of its version."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from cakeunbake.plugin import ConsolePlugin
from cakeunbake.program import Program
from cakeunbake.project import Version


@dataclass(frozen=True)
class Verdict:
    version: str
    image: str
    algorithm: str
    expected: str
    built: str
    match: bool

    def line(self) -> str:
        state = "matches" if self.match else "DIFFERS from"
        return f"verify {self.version}: {self.image} {self.algorithm} {self.built} {state} {self.expected}"


def verify_version(plugin: ConsolePlugin, version: Version, program: Program, image: Path) -> Verdict:
    if not image.is_file():
        raise FileNotFoundError(f"{image} is not built: run cakeunbake build")
    expected = version.hash or plugin.digest(program.data)
    built = plugin.digest(image.read_bytes())
    verdict = Verdict(version.name, image.name, plugin.hash_algorithm, expected, built, built == expected)
    (image.parent / "verify.json").write_text(json.dumps(asdict(verdict), sort_keys=True) + "\n", encoding="utf-8")
    return verdict
