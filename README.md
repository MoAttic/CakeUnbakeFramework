# CakeUnbakeFramework

One reverse engineering framework for C, C++ and assembly. A thin plugin per console holds what makes that
console different. The core holds every phase of the work: reading the debug hints a dump keeps, mapping every
function, rebuilding the image byte for byte, giving the tree its original names and files, and keeping the
source clean from the first commit.

> This is a personal tool. It is not officially maintained and may change or break without notice.

## Install

```sh
pip install git+https://github.com/MoAttic/CakeUnbakeFramework
```

Python 3.12 or later. The package has no dependencies.

## Phases

- Phase 0, hints. `cakeunbake dig` reads every hint a dump keeps: the ELF symbol table, `.mdebug` records,
  stabs, Psy-Q SYM files and LNK objects (and Psy-Q records left inside a cartridge), and the strings of the
  program classed as source paths, assert paths, printf labels, formats, versions and asset names. It writes
  `table1-finds.tsv` (one row per find) and `table2-files.tsv` (one row per original source file, merged across
  every reader that names it). `cakeunbake proposal` reads them into `proposal.txt` and `scheme.toml`: the case
  of function, file and type names, the language mix, the folders, and the SDK libraries the plugin knows.
- Phase 1, map. `cakeunbake map` writes `versions/<v>/units.tsv` and `versions/<v>/symbols.tsv`: every source
  file with its address range and every function with its bounds. Names come from the dig, the rest of the code
  is scanned for MIPS function bounds and takes `func_` placeholders. `split` writes the generated assembly of
  each unit, `build` rebuilds the image, `verify` checks it against the hash of record, and `report` writes
  `progress.json`, `docs/map-<v>.json`, `docs/report-<v>.json` (objdiff report v2), `docs/overview-<v>.svg` and
  the progress block of the README. A tree may keep more columns in its maps (an object number, a binding), and
  every rewrite keeps them in the file's own order. A map that lacks a column the framework reads is refused by
  name.
- Phase 2, recipe. `cakeunbake recipe` keeps ordered steps in `recipes/main.toml`: `name` (a symbol takes its
  original name in every map and source token), `type`, `move` (a unit takes its original path and case, with
  its source and header), `split` (a module boundary) and `struct` (a recovered struct in its header).
  `status` reads each step from the tree, `apply` applies the pending ones, and `renameproof` applies them only
  when every version rebuilds to the same bytes with the same exact functions, putting every file back if not.
  A tree with its own build names it in `[proof] command`. The proof runs it from the root, then reads
  `build/<v>/<image>` and `build/<v>/functions.tsv` as the framework's build writes them.
- Phase 3, guard. `cakeunbake lint` runs the clean code guardrails per language. `cakeunbake phase` reads where
  the tree stands in every phase, and `--require N` fails until phases 0 to N are done.

## How the build judges a function

Every unit's generated assembly is assembled by the framework's own data directive assembler and laid at its
address. A unit with source under `src/` is compiled through the plugin's toolchain, and each function of the
object is placed at its mapped address with its references resolved through the map.

- Exact: the placed bytes equal the original, every reference resolved, and no cheat touches its source.
- Fuzzy: source defines it, and its bytes differ, a reference stays unresolved, or a cheat touches it. The
  build records a similarity score and the reason.
- Unmatched: no source defines it yet.

Only exact bytes reach the image, so every version always rebuilds to its hash of record while the progress
counts what the source proves. A data section of an object is placed where the original's own instructions
point at it, and its bytes count exact only when they equal the original.

## Guardrails

- Placeholders: counts of `func_`, `D_`, `unk`, `sub_`, `LAB_` and `code_` names and of `INCLUDE_ASM` stand
  ins. A budget in `[guard.budget]` turns a count above it into an error, so a tree ratchets them down.
- Rule budgets: `[guard.budget]` also takes a rule name, such as `cheat.inline-asm`, `header.owner`,
  `header.unit-extern` or `naming.function`. Findings at or under the budget are listed and do not fail, and
  above it every one is an error. A tree with a baseline gates its CI on the lint and lowers each budget as it
  cleans up. `cakeunbake phase` counts Phase 3 done only when the lint finds nothing at all.
- Cheats: inline assembly, assembler macros, `FAKEMATCH`, `NON_MATCHING`, raw words and `.incbin` in tracked
  assembly, and raw pointer offset casts that stand in for a struct member.
- Headers: a prototype declared in two headers, a function another unit calls that no header declares, and an
  `extern` written in a source file instead of the owning header.
- Naming: function, type and file names against the scheme of the project, and reserved identifiers. SDK code
  under `lib/` keeps its own names.

## Project file

A tree holds `cakeunbake.toml` at its root. Every game fact lives there and in the tree, never in the framework.

```toml
[project]
name = "Example"
plugin = "n64"

[toolchain]
family = "gcc"
cc = ["tools/cc1"]
cflags = ["-O2"]

[scheme]
functions = "PascalCase"
files = "snake_case"
types = "PascalCase"

[guard.budget]
func_ = 120
cheat.inline-asm = 40
header.owner = 12

# Only for a tree with its own build. It writes build/<v>/<image> and build/<v>/functions.tsv.
[proof]
command = ["make", "all"]

[[version]]
name = "us"
dump = "roms/us.z64"
hash = "<sha1 of the dump>"

[[version.segment]]
name = "main"
rom = 0x1000
end = 0xA0000
vram = 0x80000400
```

Dumps, generated assembly and build output are never tracked. `cakeunbake dig` writes into `.cakeunbake/dig`.
Every other key of a `[[version]]` is a fact of that version. The `ps2` report header reads `country` and
`release` from there, and `title` where it differs from the project title.

## Report files

- `progress.json` (schema 2): one cart per version under `carts`, with `code`, `data` and `functions` as
  `matched` (exact and fuzzy), `exact`, `fuzzy` and `total`, the `blobs` no code or data region covers, the
  parsed `header` block from the plugin, and the `hash` the build proved.
- `docs/map-<v>.json` (schema 1): every function as `[name, offset, size, percent, path, line]`, with `blobs`
  and the `data` and `platform` spans by file offset.

A tree with its own build writes `build/<v>/functions.tsv` (`name`, `address`, `size`, `unit`, `state`,
`score`, `source`) and `build/<v>/data-exact.json`, and `cakeunbake report` reads them as it reads its own.

## Plugins

- `n64`: a cartridge ROM in z64, v64 or n64 order (turned into z64), the VR4300 o32 ABI, IDO and GCC
  toolchain flags, the libultra and NuSystem SDK names, and SHA-1 as the hash of record.
- `ps2`: a disc image in 2048 or 2352 byte sectors or the program alone, the program named by `SYSTEM.CNF`, the
  R5900 EABI, EE GCC toolchain flags, the Sony SDK, newlib and libgcc names, and SHA-256 as the hash of record.

A plugin subclasses `cakeunbake.plugin.Plugin`, implements `unpack`, and registers under the
`cakeunbake.plugins` entry point group. `cakeunbake plugins` lists every plugin found.

## Shared hosts and the cache

Every compile and every toolchain run goes through one seam. `CAKEUNBAKE_RUNNER` (or `[host] runner` in the
project file) names a command prefix that admits heavy work on a shared host, and every child runs behind it.
Objects are cached by content: the source, the headers, the exact command and the hash of each tool file.
`CAKEUNBAKE_CACHE` points several trees at one store, and `cakeunbake cache stats` and `cache clear` read and
empty it.

## Development

Run `bin/test`, `bin/lint` and `bin/hygiene`. `bin/test` sets up `.venv` on its first run. The tests make
every ROM, program, disc, debug record and object in memory and never read a byte of a game.

## License

Released under the [GNU GPL version 3 or later](LICENSE).
