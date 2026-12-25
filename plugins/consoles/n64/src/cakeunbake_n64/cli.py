"""The `cakeunbake n64` subcommands, one table row per build pass.

Each pass takes every path it reads or writes as an argument. None of them knows a game, a version name or a folder
layout beyond what its arguments say.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cakeunbake_n64 import data, dates, deps, fsplit, objects, preprocess, sweep, symbols, text

Argument = tuple[tuple[str, ...], dict[str, Any]]


def arg(*flags: str, **options: Any) -> Argument:
    return flags, options


@dataclass(frozen=True)
class Pass:
    """One subcommand: `run` returns its exit code, or None for success."""

    name: str
    help: str
    run: Callable[[argparse.Namespace], int | None]
    arguments: tuple[Argument, ...]


def _edit_text(path: str, change: Callable[[str], str], out: str = "") -> None:
    content = change(Path(path).read_text(encoding="utf-8"))
    Path(out or path).write_text(content, encoding="utf-8")


def _edit_object(path: str, change: Callable[[bytes, str], bytes]) -> None:
    target = Path(path)
    target.write_bytes(change(target.read_bytes(), path))


def _asm_deps(args: argparse.Namespace) -> None:
    count = deps.asm_deps(args.asm_root, args.build, args.sources.split(","), args.out, args.versions)
    print(f"asm-deps: {count} rules written to {args.out}")


def _fill_data(args: argparse.Namespace) -> None:
    count = data.fill_data(Path(args.data), Path(args.rom), Path(args.splat))
    print(f"fill-data: {count} data files rewritten")


def _fsplit(args: argparse.Namespace) -> None:
    phase = {k: int(v) for k, _, v in (a.partition(":") for a in args.phase)}
    _edit_text(args.input, lambda source: fsplit.fsplit(source, phase), args.out)


def _hilo_hazard(args: argparse.Namespace) -> None:
    _edit_text(args.file, text.hilo_hazard)


def _keep_dates(args: argparse.Namespace) -> None:
    dates.keep_dates(args.asm_root, args.build, args.mode, args.version)


def _nm_pick(args: argparse.Namespace) -> None:
    print(objects.nm_pick(args.raw, args.matching, args.out, args.ld))


def _preprocess(args: argparse.Namespace) -> int:
    return preprocess.preprocess(args.build, args.stamp, args.flags, args.hdrkey, args.preprocessor, args.args)


def _stamp_sweep(args: argparse.Namespace) -> None:
    removed = sweep.stamp_sweep(args.build, args.versions)
    if removed:
        print(f"stamp sweep: {removed} outputs made from other bytes than their inputs now hold were dropped")


def _strip_align(args: argparse.Namespace) -> None:
    sections = [n for n in args.sections.split(",") if n]
    _edit_text(args.file, lambda source: text.strip_align(source, args.start, sections))


def _textcut(args: argparse.Namespace) -> None:
    _edit_object(args.file, lambda raw, path: objects.textcut(raw, path, args.cuts))


def _unreloc(args: argparse.Namespace) -> None:
    _edit_object(args.file, objects.unrelocate)


def _trim_text(args: argparse.Namespace) -> None:
    _edit_object(args.file, lambda raw, path: objects.trim_text(raw, path, int(args.size, 0)))


def _splat_check(args: argparse.Namespace) -> int:
    found = list(symbols.splat_check(Path(p) for p in args.files))
    for overlap in found:
        print(overlap.text())
    return 1 if found else 0


ASM_ROOT = arg("--asm-root", required=True, help="the folder that holds one folder of extracted files per version")
BUILD = arg("--build", required=True, help="the build folder")
ASSEMBLY = arg("file", help="the compiler assembly, rewritten in place")
OBJECT = arg("file", help="the object, rewritten in place")
VERSIONS = arg("versions", nargs="+")

PASSES = (
    Pass(
        "asm-deps",
        "write the make rules that tie each object to the extracted files it names",
        _asm_deps,
        (
            ASM_ROOT,
            BUILD,
            arg("--sources", required=True, help="source folders, comma separated"),
            arg("--out", required=True, help="the rules file to write"),
            VERSIONS,
        ),
    ),
    Pass(
        "fill-data",
        "rewrite each extracted data file as its image slice",
        _fill_data,
        (
            arg("--data", required=True, help="the folder of extracted data files, one per splitter row name"),
            arg("--rom", required=True, help="the image to cut the slices from"),
            arg("--splat", required=True, help="the splitter YAML that lists the rows"),
        ),
    ),
    Pass(
        "fsplit",
        "give each function and each read-only block a section of its own",
        _fsplit,
        (
            arg("input", help="the compiler assembly to read"),
            arg("out", help="the assembly to write"),
            arg("--phase", action="append", default=[], metavar="KEY:PHASE", help="a block the image holds at 4 mod 8"),
        ),
    ),
    Pass("hilo-hazard", "put two nops between an mfhi or mflo and the next mult or div", _hilo_hazard, (ASSEMBLY,)),
    Pass(
        "keep-dates",
        "give unchanged extracted files their old dates back",
        _keep_dates,
        (ASM_ROOT, BUILD, arg("mode", choices=("save", "restore")), arg("version")),
    ),
    Pass(
        "nm-pick",
        "pick a draft object or the matching one for a unit",
        _nm_pick,
        (
            arg("raw", help="the draft object"),
            arg("matching", help="the matching object"),
            arg("out", help="the object to link, with a .pick verdict beside it"),
            arg("--ld", required=True, help="the linker that pads a shorter draft"),
        ),
    ),
    Pass(
        "preprocess",
        "preprocess a unit and keep its date while its compile key holds",
        _preprocess,
        (
            BUILD,
            arg("--flags", required=True, help="the flags text recorded beside the stamp"),
            arg("--hdrkey", default="", help="a tool that prints the compile key of a text"),
            arg("--preprocessor", required=True),
            arg("stamp", help="the .i.ok stamp, whose text sits beside it"),
            arg("args", nargs=argparse.REMAINDER, help="the arguments of the preprocessor"),
        ),
    ),
    Pass(
        "stamp-sweep", "drop outputs made from other bytes than their inputs now hold", _stamp_sweep, (BUILD, VERSIONS)
    ),
    Pass(
        "strip-align",
        "drop data alignment a start off an 8 byte boundary cannot meet",
        _strip_align,
        (
            ASSEMBLY,
            arg("--start", required=True, type=int, help="the address of the data start, mod 8 is what counts"),
            arg("--sections", default="", help="limit to these sections, comma separated"),
        ),
    ),
    Pass(
        "textcut",
        "cut a function's text section where the image holds it in several runs",
        _textcut,
        (OBJECT, arg("cuts", nargs="+", metavar="SECTION:SIZE:NEXT")),
    ),
    Pass("unreloc", "zero relocated fields and empty the relocation sections of an object", _unreloc, (OBJECT,)),
    Pass("trim-text", "cut an object's text to a size when the rest is zero", _trim_text, (OBJECT, arg("size"))),
    Pass(
        "splat-check",
        "fail when a symbol starts inside another declared symbol",
        _splat_check,
        (arg("files", nargs="+", help="symbol address files"),),
    ),
)


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add `n64` and its passes to the top parser."""
    top = sub.add_parser("n64", help="Nintendo 64 build passes: assembly, objects, dates and data files")
    parsers = top.add_subparsers(dest="pass_name", required=True)
    for row in PASSES:
        parser = parsers.add_parser(row.name, help=row.help)
        for flags, options in row.arguments:
            parser.add_argument(*flags, **options)
        parser.set_defaults(run=lambda args, run=row.run: run(args) or 0)
