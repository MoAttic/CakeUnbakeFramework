"""The records every dig reader returns, and the reader protocol."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from cakeunbake.plugin import Plugin
    from cakeunbake.program import Program

FIND_COLUMNS = ("id", "name", "kind", "file_offset", "address", "length", "source", "meaning", "state")
UNIT_COLUMNS = (
    "order",
    "path",
    "code_start",
    "code_end",
    "code_size",
    "procedures",
    "data_symbols",
    "language",
    "evidence",
    "state",
)


class Absent(Exception):
    """The record a reader looks for is not in the input. The dig skips the reader and says why."""


@dataclass(frozen=True)
class Find:
    """One fact read out of the input: a name, where it sits and what it means."""

    name: str
    kind: str
    source: str
    meaning: str
    file_offset: int | None = None
    address: int | None = None
    length: int | None = None
    state: str = "confirmed"


@dataclass(frozen=True)
class UnitEvidence:
    """One original source file as one reader sees it. A path without a code range reads open."""

    path: str
    evidence: str
    code_start: int | None = None
    code_end: int | None = None
    procedures: int = 0
    data_symbols: int = 0
    language: str = ""

    @property
    def state(self) -> str:
        return "confirmed" if self.code_start is not None and self.code_end is not None else "open"


@dataclass(frozen=True)
class Procedure:
    """A named function with its address, and its size when the record gives one."""

    name: str
    address: int
    size: int
    unit: str
    evidence: str


@dataclass
class Found:
    finds: list[Find] = field(default_factory=list)
    units: list[UnitEvidence] = field(default_factory=list)
    procedures: list[Procedure] = field(default_factory=list)
    tables: dict[str, tuple[tuple[str, ...], list[tuple[object, ...]]]] = field(default_factory=dict)
    report: list[str] = field(default_factory=list)


@dataclass
class DigInput:
    plugin: Plugin
    program: Program | None = None
    sym: list[Path] = field(default_factory=list)
    lnk: list[Path] = field(default_factory=list)


class Reader(Protocol):
    name: str
    tag: str

    def read(self, given: DigInput) -> Found: ...


def hex32(value: int | None) -> str:
    return "" if value is None else f"0x{value:08x}"


def hexoff(value: int | None) -> str:
    return "" if value is None else f"0x{value:x}"
