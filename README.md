# CakeUnbakeFramework

Decompilation framework with N64 and PS2 plugins. Personal tool, not officially maintained.

## Install

```sh
pip install git+https://github.com/MoAttic/CakeUnbakeFramework
```

Python 3.12+, zero external dependencies. Run `cakeunbake --help` for every command.

## Guardrails

One command runs every guardrail that fits the repository:

```sh
cakeunbake check
cakeunbake install-hooks
```

`check` reads the repository. A `cakeunbake.toml` makes it a decomp, a root `CMakeLists.txt` makes it a port. It runs
hygiene everywhere, lint and the phase structure for a decomp, and release, quality and cache for a port. A guard
that does not apply is named as skipped. `install-hooks` writes a local pre-push hook that runs `check`.

No rule has a switch. A cheat, a machine name or a stub file takes no budget. See `docs/Handoff.md` for the three
layers and the handoff workflow.

## Phases

Five phases: hints, map, recreate, proof, port. `cakeunbake phase` reports them. A later phase is never done while
an earlier one is open. `cakeunbake lint --diff <ref>` ratchets touched functions.

## Release

Releases ship an Installer and a Portable archive, and every game extracts its media through one generic first run
call. `cakeunbake release check` guards both, see `docs/ReleaseStandard.md`.

## License

[GNU GPL v3 or later](LICENSE)
