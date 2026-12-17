"""cakeunbake: one command for every phase of a C, C++ and assembly reverse engineering tree.

Phase 0: dig, proposal. Phase 1: map, split, build, verify, report. Phase 2: recipe. Phase 3: lint, phase.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

from cakeunbake import __version__, pipeline
from cakeunbake import plugin as plugins
from cakeunbake.binary.asm import AsmError
from cakeunbake.cache import Store
from cakeunbake.dig.base import DigInput
from cakeunbake.dig.proposal import write_proposal
from cakeunbake.dig.run import dig
from cakeunbake.guard.lint import lint
from cakeunbake.guard.phase import phases
from cakeunbake.host import HostError
from cakeunbake.phase1.build import BuildError
from cakeunbake.phase1.load import load_program
from cakeunbake.plugin import PluginError
from cakeunbake.project import Project, ProjectError, Version, find_root, load
from cakeunbake.recipe.run import apply_all, renameproof, status_lines
from cakeunbake.recipe.steps import DEFAULT_RECIPE, RecipeError, Step, append

Handler = Callable[[argparse.Namespace], int]


def _project(args: argparse.Namespace) -> Project:
    root = Path(args.project) if args.project else find_root(Path.cwd())
    return load(root)


def _say(lines: list[str]) -> None:
    for line in lines:
        print(line)


def cmd_plugins(args: argparse.Namespace) -> int:
    for name in plugins.available():
        found = plugins.load(name)
        print(f"{name}: {found.title}, {found.abi.processor} {found.abi.name}, hash of record {found.hash_algorithm}")
    return 0


def cmd_dig(args: argparse.Namespace) -> int:
    if args.dump:
        if not args.plugin or not args.out:
            raise ProjectError("a dig of a lone dump needs --plugin and --out")
        chosen = plugins.load(args.plugin)
        version = Version(name="dump", dump=Path(args.dump), program=args.program or "")
        given = DigInput(chosen, load_program(chosen, version), list(args.sym), list(args.lnk))
        _say(dig(given, Path(args.out)))
        return 0
    project = _project(args)
    chosen = plugins.load(project.plugin)
    for v in project.version(args.version):
        given = DigInput(chosen, load_program(chosen, v), list(args.sym), list(args.lnk))
        _say([f"dig {v.name}:", *dig(given, pipeline.dig_dir(project, v.name))])
    return 0


def cmd_proposal(args: argparse.Namespace) -> int:
    if args.dig:
        chosen = plugins.load(args.plugin) if args.plugin else plugins.load(_project(args).plugin)
        _say(write_proposal(Path(args.dig), chosen, Path(args.out) if args.out else None))
        return 0
    project = _project(args)
    chosen = plugins.load(project.plugin)
    for v in project.version(args.version):
        _say(write_proposal(pipeline.dig_dir(project, v.name), chosen))
    return 0


def _phase1(step: str) -> Handler:
    def run(args: argparse.Namespace) -> int:
        project = _project(args)
        chosen = plugins.load(project.plugin)
        if step == "map":
            _say(pipeline.run_map(project, chosen, args.version))
        elif step == "split":
            _say(pipeline.run_split(project, chosen, args.version))
        elif step == "build":
            for result in pipeline.run_build(project, chosen, args.version):
                _say(result.lines())
        elif step == "verify":
            verdicts = pipeline.run_verify(project, chosen, args.version)
            _say([v.line() for v in verdicts])
            return 0 if all(v.match for v in verdicts) else 1
        elif step == "report":
            _say(pipeline.run_report(project, chosen))
        return 0

    return run


def cmd_recipe(args: argparse.Namespace) -> int:
    project = _project(args)
    recipe = project.root / (args.recipe or DEFAULT_RECIPE)
    action = args.action
    if action == "status":
        _say(status_lines(project, recipe))
    elif action == "apply":
        _say(apply_all(project, recipe))
    elif action == "renameproof":
        _say(renameproof(project, plugins.load(project.plugin), recipe))
    elif action in ("name", "type", "move"):
        append(recipe, Step(action, {"from": args.old, "to": args.new}))
        print(f"recipe {recipe.name}: {action} {args.old} to {args.new} added")
    elif action == "split":
        append(recipe, Step("split", {"unit": args.unit, "at": int(args.at, 0), "to": args.new}))
        print(f"recipe {recipe.name}: split {args.unit} at {args.at} added")
    elif action == "struct":
        append(recipe, Step("struct", {"header": args.header, "name": args.name, "fields": list(args.field)}))
        print(f"recipe {recipe.name}: struct {args.name} added")
    return 0


def cmd_lint(args: argparse.Namespace) -> int:
    project = _project(args)
    paths = [Path(p).resolve() for p in args.paths] if args.paths else None
    report = lint(project, plugins.load(project.plugin), paths)
    _say(report.lines())
    return 1 if report.errors else 0


def cmd_phase(args: argparse.Namespace) -> int:
    project = _project(args)
    recipes = sorted((project.root / "recipes").glob("*.toml")) if (project.root / "recipes").is_dir() else []
    states = phases(project, plugins.load(project.plugin), recipes)
    _say([s.line() for s in states])
    if args.require is not None:
        return 0 if all(s.done for s in states if s.number <= args.require) else 1
    return 0


def cmd_cache(args: argparse.Namespace) -> int:
    store = Store.for_project(_project(args).state_dir)
    if args.action == "clear":
        store.clear()
        print(f"cache cleared: {store.root}")
    else:
        stats = store.stats()
        print(f"cache {store.root}: {stats.entries} entries, {stats.bytes} bytes")
    return 0


def cmd_helpers(args: argparse.Namespace) -> int:
    resources = (Path(__file__).resolve().parent / "resources").resolve()
    if args.cc_cache:
        print(resources / "cc_cache.py")
    elif args.cc_front:
        print(resources / "cc_front.sh")
    else:
        print(resources / "make")
    return 0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="cakeunbake", description=__doc__)
    top.add_argument("--version", action="version", version=__version__)
    top.add_argument("--project", help="the tree that holds cakeunbake.toml (default: this folder or one above)")
    sub = top.add_subparsers(dest="command", required=True)

    sub.add_parser("plugins", help="list the console plugins").set_defaults(run=cmd_plugins)

    d = sub.add_parser("dig", help="phase 0: read every debug hint into table one and table two")
    d.add_argument("--version", dest="version", help="one version of the project")
    d.add_argument("--dump", help="dig a lone dump outside a project")
    d.add_argument("--plugin", help="the plugin of a lone dump")
    d.add_argument("--program", help="the program to read inside a disc")
    d.add_argument("--out", help="the folder a lone dig writes")
    d.add_argument("--sym", action="append", default=[], help="a Psy-Q SYM file")
    d.add_argument("--lnk", action="append", default=[], help="a Psy-Q LNK object")
    d.set_defaults(run=cmd_dig)

    p = sub.add_parser("proposal", help="phase 0: propose the source coding scheme from a dig")
    p.add_argument("dig", nargs="?", help="a dig folder outside a project")
    p.add_argument("--plugin", help="the plugin of that dig")
    p.add_argument("--out", help="where proposal.txt and scheme.toml go")
    p.add_argument("--version", dest="version")
    p.set_defaults(run=cmd_proposal)

    for step, text in (
        ("map", "phase 1: map every function boundary and source file"),
        ("split", "phase 1: write the generated assembly of every unit"),
        ("build", "phase 1: rebuild every image and judge every function"),
        ("verify", "phase 1: check every image against its hash of record"),
        ("report", "phase 1: write progress.json, the maps, the overviews and the README block"),
    ):
        s = sub.add_parser(step, help=text)
        if step != "report":
            s.add_argument("--version", dest="version")
        s.set_defaults(run=_phase1(step), version=None)

    r = sub.add_parser("recipe", help="phase 2: names, moves, module bounds, structs and types")
    r.add_argument("--recipe", help="the recipe file (default recipes/main.toml)")
    rs = r.add_subparsers(dest="action", required=True)
    rs.add_parser("status", help="each step as applied, pending or blocked")
    rs.add_parser("apply", help="apply every pending step")
    rs.add_parser("renameproof", help="apply the pending steps only if every image and exact function stays")
    for op in ("name", "type", "move"):
        o = rs.add_parser(op, help=f"add a {op} step")
        o.add_argument("old")
        o.add_argument("new")
    sp = rs.add_parser("split", help="add a module boundary step")
    sp.add_argument("unit")
    sp.add_argument("at")
    sp.add_argument("new")
    st = rs.add_parser("struct", help="add a struct step")
    st.add_argument("header")
    st.add_argument("name")
    st.add_argument("--field", action="append", default=[], help="one member declaration, such as 's32 health;'")
    r.set_defaults(run=cmd_recipe)

    lnt = sub.add_parser("lint", help="phase 3: the clean code guardrails")
    lnt.add_argument("paths", nargs="*")
    lnt.set_defaults(run=cmd_lint)

    ph = sub.add_parser("phase", help="phase 3: where the tree stands in every phase")
    ph.add_argument("--require", type=int, help="fail unless every phase up to this one is done")
    ph.set_defaults(run=cmd_phase)

    c = sub.add_parser("cache", help="the content cache")
    c.add_argument("action", choices=("stats", "clear"))
    c.set_defaults(run=cmd_cache)

    h = sub.add_parser("helpers", help="print the path to the installed build helpers")
    hg = h.add_mutually_exclusive_group()
    hg.add_argument("--cc-cache", action="store_true", help="print the path to cc_cache.py")
    hg.add_argument("--cc-front", action="store_true", help="print the path to cc_front.sh")
    h.set_defaults(run=cmd_helpers)
    return top


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        code: int = args.run(args)
        return code
    except (ProjectError, PluginError, BuildError, RecipeError, HostError, AsmError, FileNotFoundError) as error:
        print(f"cakeunbake: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
