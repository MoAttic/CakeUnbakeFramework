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
- A decomp repository has `cakeunbake.toml`. It runs lint, the phase structure rules and the readme rules.
- A library repository has a root `CMakeLists.txt` that declares a library target named after its project. Its public headers sit in `include/<target>/`, and no executable has that name.
- A library runs quality and the wiki rules. It skips release, cache, spec and the Header and Blobs pages, which are rules of a game port.
- A port repository has any other root `CMakeLists.txt`. It runs release, quality and cache.
- A decomp or a port repository runs the wiki rules and the spec freshness rules.
- `cakeunbake plugins` prints the Console by Language matrix of the console and language plugins.

The exit code MUST be 1 when any guard that ran has a finding.

## Hygiene rules

- A tree MUST NOT track a ROM, a disc image, a game binary or a binary over 1 MiB.
- A tree MUST NOT track a private host name, a private address or an absolute host path.
- A commit MUST be one `type(scope): subject` line. It MUST NOT carry an AI trailer.
- A tracked text file and a commit message MUST NOT write an internal ruling number. Rule `hygiene.internal-ruling` has no waiver.
- A port or a library repository MUST NOT hold Python, JavaScript, Ruby, Perl, Lua, PHP, PowerShell or batch files.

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

## Readme rules

A decomp repository MUST hold the one canonical `README.md` that [ReadmeGenerator](ReadmeGenerator) writes.
The readme guard reads the text and names the rule, as `readme.title` or `readme.sections`.

- Line 1 MAY be the centered Ko-fi badge. The H1 MUST end in `decompilation`, and the intro line MUST name the same title.
- The no game content notice MUST follow the intro. A centered restoration card MAY follow it.
- The H2 sections MUST be Progress, License and Dependencies, in that order.
- The file MUST NOT hold any other H2 section such as Status, Setup, Commands or Layout, and MUST NOT hold an H3.
- Progress MUST hold the progress markers, an `all` row, one row per version, and one single column table per version.
- Each table MUST hold the SHA256 and the code, data, functions and blobs rows.
- License MUST link the CC0 1.0 `LICENSE`, and Dependencies MUST hold the dependency markers.

## Wiki rules

The wiki guard reads the repository with the rules of [Meta](Meta). A finding names the rule and the line.
A contributor MUST fix the finding and MUST NOT lower a rule to pass.

A contributor MAY record a notable reverse engineering discovery or a recurring engine defect in the Findings folder.
It is written by hand in a mechanical tone, and `cakeunbake spec` adds its navbar and its Related footer.
The rules for the folder live in [Meta](Meta).

## The handoff workflow

1. Clone the repository and run `bin/dev-setup`.
2. Run `cakeunbake install-hooks`.
3. Run `cakeunbake check` and `cakeunbake phase`. Read what is open before touching code.
4. Work on a branch. Run `bin/test`, `bin/lint` and `bin/hygiene` before each push.
5. Commit with one line and no trailer.
6. Fix a finding in the code. A contributor MUST NOT lower a rule to pass.
7. A wrong rule SHOULD be changed in this framework, in its own commit, with a test.
