# Handoff

This page is normative. The key words MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119.

## The three layers

A contributor who takes over a decomp or a port meets three layers. Each layer runs the same rules.

1. The local hook MUST be installed with `cakeunbake install-hooks`. It writes `.git/hooks/pre-push` and runs `cakeunbake check` before each push.
2. The CI gate MUST run `bin/test`, `bin/lint` and `bin/hygiene` on every pull request and push. It MUST check every commit message.
3. The phase gates MUST hold. `cakeunbake phase` reads five phases from the files. A later phase MUST NOT be done while an earlier phase is open.

A rule MUST NOT have a switch. A bypass of one layer is caught by the next.

## The check command

`cakeunbake check` MUST read the repository and run every guard that applies. It MUST name each guard it skips, with the reason.

- Every repository runs hygiene.
- A decomp repository has `cakeunbake.toml`. It runs lint and the phase structure rules.
- A port repository has a root `CMakeLists.txt`. It runs release, quality and cache.
- A decomp or a port repository runs the wiki rules.

The exit code MUST be 1 when any guard that ran has a finding.

## Hygiene rules

- A tree MUST NOT track a ROM, a disc image, a game binary or a binary over 1 MiB.
- A tree MUST NOT track a private host name, a private address or an absolute host path.
- A commit MUST be one `type(scope): subject` line. It MUST NOT carry an AI trailer.
- A port repository MUST NOT hold Python, JavaScript, Ruby, Perl, Lua, PHP, PowerShell or batch files.

## Release and quality rules

- A release MUST publish an Installer and a Portable archive.
- A pack MUST set an `edition` key. The install manifest MUST set `pack_schema_version` and name the `user_bucket`.
- Code MUST NOT remove the user bucket. Code MUST NOT keep a legacy or fallback path for packs.
- Code MUST NOT bind F1 or L1 plus R1 as a host hotkey.
- A string a player reads MUST NOT name an internal toolkit.
- The build MUST turn on strict compiler warnings and a clang-tidy config with warnings as errors.
- CI MUST run address and undefined behavior sanitizer presets.
- A unit test MUST time out within 100 ms. A unit test MUST NOT do real I/O.
- When CMake declares C23, a header MUST be pure ISO C23. It MUST NOT hold a C++ guard.

## Code rules

- Code MUST NOT hold inline assembly, a pointer offset cast, byte array indexing, a raw hex address cast or void pointer arithmetic.
- A name MUST NOT be a Ghidra or m2c machine name. That covers `uVar1`, `local_20`, `param_1`, `FUN_` and `DAT_`.
- A C, C++ or header file MUST hold at least two lines of code.
- A cheat MUST NOT have a budget above zero in `[guard.budget]`.

## Structure rules

- The repository root MUST NOT hold a source file.
- Recipes MUST live under `recipes/`. The `versions/` folder MUST hold one folder per version.
- A folder MUST NOT be named for a phase.
- A claim `[guard] phase = N` MUST fail while an earlier phase is open.

## Wiki rules

- The repository MUST track Markdown pages under `docs/`. It MUST NOT track a `wiki/` folder.
- Every page name MUST be strict PascalCase. `_Sidebar.md` is the only exception.
- The repository MUST track `docs/Meta.md` and `.github/workflows/wiki-sync.yml`.
- A basename MUST be unique across every subfolder of `docs/`.
- The generated handbook MUST be fresh and every public function and struct MUST have `@behavior`.
- `Home.md` MUST NOT have a Scope or Rules heading. It MUST link the ROM Map when `map_link` is set.
- A normative page MUST use RFC 2119 keywords in capitals.
- A sentence MUST NOT pass 25 words. A paragraph MUST NOT pass 120 words.
- A page MUST NOT hold filler words, hype, shouting or rhetorical questions.

## The handoff workflow

1. Clone the repository and run `bin/dev-setup`.
2. Run `cakeunbake install-hooks`.
3. Run `cakeunbake check` and `cakeunbake phase`. Read what is open before touching code.
4. Work on a branch. Run `bin/test`, `bin/lint` and `bin/hygiene` before each push.
5. Commit with one line and no trailer.
6. Fix a finding in the code. A contributor MUST NOT lower a rule to pass.
7. A wrong rule SHOULD be changed in this framework, in its own commit, with a test.
