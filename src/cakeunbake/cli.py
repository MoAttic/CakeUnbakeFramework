"""cakeunbake: one command for every phase of a C, C++ and assembly reverse engineering tree.

Phase 0 hints: dig, proposal, blobs. Phase 1 map: verify, report. Phase 2 recreate: recipe, lint. Phase 3 proof: verify,
phase. Phase 4 port: phase, with the Recomp and Exact Native Port gates.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

from cakeunbake import __version__, language, pipeline
from cakeunbake import plugin as plugins
from cakeunbake.dig.base import DigInput
from cakeunbake.dig.proposal import write_proposal
from cakeunbake.dig.run import dig
from cakeunbake.guard import umbrella
from cakeunbake.guard.cache import check as cache_check
from cakeunbake.guard.cache import write_template
from cakeunbake.guard.lint import lint
from cakeunbake.guard.phase import blockers, gate_lines, phases, structure_findings
from cakeunbake.guard.ratchet import ratchet
from cakeunbake.guard.release import check as release_check
from cakeunbake.guard.spec import DOCS, check_pages, overview_of, project_sources, standalone_sources, write_pages
from cakeunbake.host import HostError
from cakeunbake.phase1.coverage import blob_coverage, derive_blobs, read_blobs, roundtrip, write_blobs
from cakeunbake.phase1.decoded import write_decoded
from cakeunbake.phase1.history import extract_history, format_json, format_markdown
from cakeunbake.phase1.linked import read_linked, write_linked
from cakeunbake.phase1.load import load_program
from cakeunbake.plugin import PluginError
from cakeunbake.project import FILE_NAME, Project, ProjectError, Version, find_root, load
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
    consoles = plugins.registry()
    if not consoles:
        raise PluginError("no console plugin is installed")
    _say(language.matrix(consoles))
    return 0


def cmd_dig(args: argparse.Namespace) -> int:
    if args.dump:
        if not args.console or not args.out:
            raise ProjectError("a dig of a lone dump needs --console and --out")
        chosen = plugins.load(args.console)
        version = Version(name="dump", dump=Path(args.dump), program=args.program or "")
        given = DigInput(chosen, load_program(chosen, version))
        _say(dig(given, Path(args.out)))
        return 0
    project = _project(args)
    chosen = plugins.load(project.console)
    for v in project.version(args.version):
        given = DigInput(chosen, load_program(chosen, v))
        _say([f"dig {v.name}:", *dig(given, pipeline.dig_dir(project, v.name))])
    return 0


def cmd_proposal(args: argparse.Namespace) -> int:
    if args.dig:
        chosen = plugins.load(args.console) if args.console else plugins.load(_project(args).console)
        _say(write_proposal(Path(args.dig), chosen, Path(args.out) if args.out else None))
        return 0
    project = _project(args)
    chosen = plugins.load(project.console)
    for v in project.version(args.version):
        _say(write_proposal(pipeline.dig_dir(project, v.name), chosen))
    return 0


def _phase1(step: str) -> Handler:
    def run(args: argparse.Namespace) -> int:
        project = _project(args)
        chosen = plugins.load(project.console)
        if step == "verify":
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
        _say(renameproof(project, plugins.load(project.console), recipe))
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
    plugin = plugins.load(project.console)
    report = lint(project, plugin, paths)
    _say(report.lines())
    failures = ratchet(project, plugin, args.diff) if args.diff else []
    if args.diff:
        _say([f.text() for f in failures] + [f"ratchet: {len(failures)} touched function smells new since {args.diff}"])
    return 1 if report.errors or failures else 0


def cmd_cache(args: argparse.Namespace) -> int:
    """Write the build cache template or check a tree against the five cache rules."""
    root = Path(args.project).resolve() if args.project else Path.cwd()
    if args.action == "template":
        for path in write_template(root):
            print(f"cache: wrote {path.relative_to(root)}")
        return 0
    findings = cache_check(root)
    _say([f.text() for f in findings] + [f"cache: {len(findings)} findings"])
    return 1 if findings else 0


def cmd_release(args: argparse.Namespace) -> int:
    """Check a tree against the Installer plus Portable release standard."""
    root = Path(args.project).resolve() if args.project else Path.cwd()
    findings = release_check(root)
    _say([f.text() for f in findings] + [f"release: {len(findings)} findings"])
    return 1 if findings else 0


def cmd_check(args: argparse.Namespace) -> int:
    """Run every guardrail that applies to the repository, read from its files."""
    root = Path(args.project).resolve() if args.project else Path.cwd()
    lines, code = umbrella.report(root)
    _say(lines)
    return code


def cmd_history(args: argparse.Namespace) -> int:
    """Print signed progress percentage and denominator deltas from git history of progress.json."""
    root = Path(args.project).resolve() if args.project else Path.cwd()
    entries = extract_history(root)
    print(format_json(entries) if args.json else format_markdown(entries))
    return 0


def cmd_install_hooks(args: argparse.Namespace) -> int:
    """Install the local pre-push hook that runs `cakeunbake check`."""
    root = Path(args.project).resolve() if args.project else Path.cwd()
    print(f"install-hooks: wrote {umbrella.install_hook(root)}")
    return 0


def cmd_spec(args: argparse.Namespace) -> int:
    """Write Markdown spec pages from the docblocks of the game code."""
    root = Path(args.project).resolve() if args.project else None
    if root is None:
        try:
            root = find_root(Path.cwd())
        except ProjectError:
            root = Path.cwd().resolve()
    source = (root / args.source).resolve() if args.source else None
    overview = overview_of(load(root)) if (root / FILE_NAME).is_file() else None
    if (root / FILE_NAME).is_file() and source is None:
        sources = project_sources(load(root))
    else:
        sources = standalone_sources(root, source)
    out = Path(args.out).resolve() if args.out else root / DOCS
    if args.check:
        findings = check_pages(root, sources, out, overview)
        _say([f.text() for f in findings] + [f"spec: {len(findings)} stale"])
        return 1 if findings else 0
    _say(write_pages(root, sources, out, overview))
    return 0


def cmd_blobs(args: argparse.Namespace) -> int:
    """Phase 0: check that the blob table maps every byte of each image, or write the one the regions give."""
    project = _project(args)
    plugin = plugins.load(project.console)
    status = 0
    for version in project.version(args.version):
        program = load_program(plugin, version)
        folder = project.version_dir(version.name)
        if args.write:
            write_blobs(folder, derive_blobs(program))
        blobs = read_blobs(folder)
        coverage = blob_coverage(blobs, len(program.data))
        expected = version.hash or plugin.digest(program.data)
        same = plugin.digest(roundtrip(program.data, blobs)) == expected
        problems = coverage.problems() + ([] if same else ["the spans do not hash back to the hash of record"])
        _say([f"blobs {version.name}: {coverage.covered} of {len(program.data)} bytes in {len(blobs)} spans"])
        _say([f"  {p}" for p in problems])
        status = status or (1 if problems else 0)
    return status


def cmd_linked(args: argparse.Namespace) -> int:
    """Phase 1: write the tracked map and the build tables from the linked ELF and link map of each version."""
    project = _project(args)
    plugin = plugins.load(project.console)
    for version in project.version(args.version):
        if project.linked(version.name) is None:
            raise ProjectError("the project names no linked ELF: set [report] elf and map in cakeunbake.toml")
        found = read_linked(project, plugin, version, load_program(plugin, version))
        _say(write_linked(project, version, found))
    return 0


def cmd_blobs_decoded(args: argparse.Namespace) -> int:
    """Phase 1: write build/<v>/blobs-decoded.json from a table of decoded blob rows."""
    project = _project(args)
    plugin = plugins.load(project.console)
    for version in project.version(args.version):
        _say([write_decoded(project, plugin, version, project.root / args.table)])
    return 0


def cmd_phase(args: argparse.Namespace) -> int:
    project = _project(args)
    recipes = sorted((project.root / "recipes").glob("*.toml")) if (project.root / "recipes").is_dir() else []
    states = phases(project, plugins.load(project.console), recipes)
    _say([s.line() for s in states])
    layout = structure_findings(project, states)
    _say([f.text() for f in layout])
    if layout:
        return 1
    if args.unlock:
        _say(gate_lines(states, args.unlock))
        return 1 if blockers(states, args.unlock) else 0
    if args.require is not None:
        return 0 if all(s.done for s in states if s.number <= args.require) else 1
    return 0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="cakeunbake", description=__doc__)
    top.add_argument("--version", action="version", version=__version__)
    top.add_argument("--project", help="the tree that holds cakeunbake.toml (default: this folder or one above)")
    sub = top.add_subparsers(dest="command", required=True)

    sub.add_parser(
        "plugins", help="print the Console x Language matrix of the console and language plugins"
    ).set_defaults(run=cmd_plugins)

    d = sub.add_parser("dig", help="phase 0: read every debug hint into table one and table two")
    d.add_argument("--version", dest="version", help="one version of the project")
    d.add_argument("--dump", help="dig a lone dump outside a project")
    d.add_argument("--console", help="the console of a lone dump")
    d.add_argument("--program", help="the program to read inside a disc")
    d.add_argument("--out", help="the folder a lone dig writes")
    d.set_defaults(run=cmd_dig)

    p = sub.add_parser("proposal", help="phase 0: propose the source coding scheme from a dig")
    p.add_argument("dig", nargs="?", help="a dig folder outside a project")
    p.add_argument("--console", help="the console of that dig")
    p.add_argument("--out", help="where proposal.txt and scheme.toml go")
    p.add_argument("--version", dest="version")
    p.set_defaults(run=cmd_proposal)

    for step, text in (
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

    lnt = sub.add_parser("lint", help="phase 2: the source recreation guardrails")
    lnt.add_argument("paths", nargs="*", help="files, or folders to read recursively")
    lnt.add_argument(
        "--diff",
        metavar="REF",
        help="also fail when a function touched since REF gains any smell, whatever guard.budget holds",
    )
    lnt.set_defaults(run=cmd_lint)

    ca = sub.add_parser("cache", help="build cache rules: write the CMake and CI template or check a tree")
    ca.add_argument("action", choices=("template", "check"))
    ca.set_defaults(run=cmd_cache)

    rl = sub.add_parser("release", help="release standard: Installer plus Portable files and the Shimmy first run")
    rl.add_argument("action", choices=("check",))
    rl.set_defaults(run=cmd_release)

    ck = sub.add_parser("check", help="every guardrail that applies, found from the repository traits")
    ck.set_defaults(run=cmd_check)

    hs = sub.add_parser("history", help="signed percentage and total deltas from git history of progress.json")
    hs.add_argument("--json", action="store_true", help="emit structured JSON instead of Markdown")
    hs.set_defaults(run=cmd_history)

    ih = sub.add_parser("install-hooks", help="install the local pre-push hook that runs check")
    ih.set_defaults(run=cmd_install_hooks)

    sc = sub.add_parser("spec", help="the binary anatomy handbook: Header, Blobs, the Data and Functions trees")
    sc.add_argument("--out", metavar="DIR", help="the folder to write, docs under the project by default")
    sc.add_argument("--check", action="store_true", help="write nothing and fail when a generated file is stale")
    sc.add_argument("--source", metavar="DIR", help="one code folder, else every include and src folder")
    sc.set_defaults(run=cmd_spec)

    bl = sub.add_parser("blobs", help="phase 0: every byte of the image in one named span")
    bl.add_argument("--version", dest="version", help="one version of the project")
    bl.add_argument("--write", action="store_true", help="write versions/<v>/blobs.tsv from the regions of the dump")
    bl.set_defaults(run=cmd_blobs)

    ln = sub.add_parser("linked", help="phase 1: write units, symbols, functions and exact data from the linked ELF")
    ln.add_argument("--version", dest="version", help="one version of the project")
    ln.set_defaults(run=cmd_linked)

    bd = sub.add_parser("blobs-decoded", help="phase 1: write the decoded blob spans of a version from a table")
    bd.add_argument("table", help="the TOML table of decoded blob rows, relative to the project")
    bd.add_argument("--version", dest="version", help="one version of the project")
    bd.set_defaults(run=cmd_blobs_decoded)

    for console in plugins.registry():
        console.register_cli(sub)

    ph = sub.add_parser("phase", help="phase 4: where the tree stands in every phase, and the port gates")
    ph.add_argument("--require", type=int, help="fail unless every phase up to this one is done")
    ph.add_argument(
        "--unlock", choices=("recomp", "native"), help="fail unless the Recomp or Exact Native Port gate is open"
    )
    ph.set_defaults(run=cmd_phase)

    return top


def main(argv: list[str] | None = None) -> int:
    try:
        args = parser().parse_args(argv)
        code: int = args.run(args)
        return code
    except (ProjectError, PluginError, RecipeError, HostError, FileNotFoundError) as error:
        print(f"cakeunbake: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
