"""Read the dump of a version through its plugin."""

from __future__ import annotations

from cakeunbake.plugin import ConsolePlugin
from cakeunbake.program import Program
from cakeunbake.project import ProjectError, Version


def load_program(plugin: ConsolePlugin, version: Version) -> Program:
    if not version.dump.is_file():
        raise ProjectError(f"version {version.name}: the dump {version.dump} is not there; place the owner's dump")
    return plugin.unpack(version.dump.read_bytes(), version)
