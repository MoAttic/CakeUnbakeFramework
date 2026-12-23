"""The `cakeunbake n64` subcommands: the build passes a Nintendo 64 tree runs between its tools.

Each pass takes every path it reads or writes as an argument. None of them knows a game, a version name or a folder
layout beyond what its arguments say.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from cakeunbake.plugins.n64 import data, deps, objects, text


def _rewrite(path: str, change: str) -> None:
    Path(path).write_text(change, encoding="utf-8")


def cmd_asm_deps(args: argparse.Namespace) -> int:
    count = deps.asm_deps(args.asm_root, args.build, args.sources.split(","), args.out, args.versions)
    print(f"asm-deps: {count} rules written to {args.out}")
    return 0


def cmd_fill_data(args: argparse.Namespace) -> int:
    count = data.fill_data(Path(args.data), Path(args.rom), Path(args.splat))
    print(f"fill-data: {count} data files rewritten")
    return 0


def cmd_fsplit(args: argparse.Namespace) -> int:
    phase = {k: int(v) for k, _, v in (a.partition(":") for a in args.phase)}
    _rewrite(args.out, text.fsplit(Path(args.input).read_text(encoding="utf-8"), phase))
    return 0


def cmd_hilo_hazard(args: argparse.Namespace) -> int:
    _rewrite(args.file, text.hilo_hazard(Path(args.file).read_text(encoding="utf-8")))
    return 0


def cmd_keep_dates(args: argparse.Namespace) -> int:
    deps.keep_dates(args.asm_root, args.build, args.mode, args.version)
    return 0


def cmd_nm_pick(args: argparse.Namespace) -> int:
    print(objects.nm_pick(args.raw, args.matching, args.out, args.ld))
    return 0


def cmd_preprocess(args: argparse.Namespace) -> int:
    return deps.preprocess(args.build, args.stamp, args.flags, args.hdrkey, args.preprocessor, args.args)


def cmd_stamp_sweep(args: argparse.Namespace) -> int:
    removed = deps.stamp_sweep(args.build, args.versions)
    if removed:
        print(f"stamp sweep: {removed} outputs made from other bytes than their inputs now hold were dropped")
    return 0


def cmd_strip_align(args: argparse.Namespace) -> int:
    sections = [n for n in args.sections.split(",") if n]
    _rewrite(args.file, text.strip_align(Path(args.file).read_text(encoding="utf-8"), args.start, sections))
    return 0


def cmd_textcut(args: argparse.Namespace) -> int:
    path = Path(args.file)
    path.write_bytes(objects.textcut(path.read_bytes(), args.file, args.cuts))
    return 0


def cmd_unreloc(args: argparse.Namespace) -> int:
    path = Path(args.file)
    path.write_bytes(objects.unrelocate(path.read_bytes(), args.file))
    return 0


def cmd_trim_text(args: argparse.Namespace) -> int:
    path = Path(args.file)
    path.write_bytes(objects.trim_text(path.read_bytes(), args.file, int(args.size, 0)))
    return 0


def cmd_splat_check(args: argparse.Namespace) -> int:
    found = list(data.splat_check(Path(p) for p in args.files))
    for overlap in found:
        print(overlap.text())
    return 1 if found else 0


def register(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Add `n64` and its passes to the top parser."""
    top = sub.add_parser("n64", help="Nintendo 64 build passes: assembly, objects, dates and data files")
    passes = top.add_subparsers(dest="pass_name", required=True)

    p = passes.add_parser("asm-deps", help="write the make rules that tie each object to the extracted files it names")
    p.add_argument("--asm-root", required=True, help="the folder that holds one folder of extracted files per version")
    p.add_argument("--build", required=True, help="the build folder objects are written under")
    p.add_argument("--sources", required=True, help="source folders, comma separated")
    p.add_argument("--out", required=True, help="the rules file to write")
    p.add_argument("versions", nargs="+")
    p.set_defaults(run=cmd_asm_deps)

    p = passes.add_parser("fill-data", help="rewrite each extracted data file as its image slice")
    p.add_argument("--data", required=True, help="the folder of extracted data files, one per splitter row name")
    p.add_argument("--rom", required=True, help="the image to cut the slices from")
    p.add_argument("--splat", required=True, help="the splitter YAML that lists the rows")
    p.set_defaults(run=cmd_fill_data)

    p = passes.add_parser("fsplit", help="give each function and each read-only block a section of its own")
    p.add_argument("input", help="the compiler assembly to read")
    p.add_argument("out", help="the assembly to write")
    p.add_argument(
        "--phase", action="append", default=[], metavar="KEY:PHASE", help="a block the image holds at 4 mod 8"
    )
    p.set_defaults(run=cmd_fsplit)

    p = passes.add_parser("hilo-hazard", help="put two nops between an mfhi or mflo and the next mult or div")
    p.add_argument("file", help="the compiler assembly, rewritten in place")
    p.set_defaults(run=cmd_hilo_hazard)

    p = passes.add_parser("keep-dates", help="give unchanged extracted files their old dates back")
    p.add_argument("--asm-root", required=True)
    p.add_argument("--build", required=True)
    p.add_argument("mode", choices=("save", "restore"))
    p.add_argument("version")
    p.set_defaults(run=cmd_keep_dates)

    p = passes.add_parser("nm-pick", help="pick a draft object or the matching one for a unit")
    p.add_argument("raw", help="the draft object")
    p.add_argument("matching", help="the matching object")
    p.add_argument("out", help="the object to link, with a .pick verdict beside it")
    p.add_argument("--ld", required=True, help="the linker that pads a shorter draft")
    p.set_defaults(run=cmd_nm_pick)

    p = passes.add_parser("preprocess", help="preprocess a unit and keep its date while its compile key holds")
    p.add_argument("--build", required=True, help="the build folder the stamp log is kept in")
    p.add_argument("--flags", required=True, help="the flags text recorded beside the stamp")
    p.add_argument("--hdrkey", default="", help="a tool that prints the compile key of a text")
    p.add_argument("--preprocessor", required=True)
    p.add_argument("stamp", help="the .i.ok stamp, whose text sits beside it")
    p.add_argument("args", nargs=argparse.REMAINDER, help="the arguments of the preprocessor")
    p.set_defaults(run=cmd_preprocess)

    p = passes.add_parser("stamp-sweep", help="drop outputs made from other bytes than their inputs now hold")
    p.add_argument("--build", required=True)
    p.add_argument("versions", nargs="+")
    p.set_defaults(run=cmd_stamp_sweep)

    p = passes.add_parser("strip-align", help="drop data alignment a start off an 8 byte boundary cannot meet")
    p.add_argument("file", help="the compiler assembly, rewritten in place")
    p.add_argument("--start", required=True, type=int, help="the address of the data start, mod 8 is what counts")
    p.add_argument("--sections", default="", help="limit to these sections, comma separated")
    p.set_defaults(run=cmd_strip_align)

    p = passes.add_parser("textcut", help="cut a function's text section where the image holds it in several runs")
    p.add_argument("file", help="the object, rewritten in place")
    p.add_argument("cuts", nargs="+", metavar="SECTION:SIZE:NEXT")
    p.set_defaults(run=cmd_textcut)

    p = passes.add_parser("unreloc", help="zero relocated fields and empty the relocation sections of an object")
    p.add_argument("file", help="the object, rewritten in place")
    p.set_defaults(run=cmd_unreloc)

    p = passes.add_parser("trim-text", help="cut an object's text to a size when the rest is zero")
    p.add_argument("file", help="the object, rewritten in place")
    p.add_argument("size")
    p.set_defaults(run=cmd_trim_text)

    p = passes.add_parser("splat-check", help="fail when a symbol starts inside another declared symbol")
    p.add_argument("files", nargs="+", help="symbol address files")
    p.set_defaults(run=cmd_splat_check)
