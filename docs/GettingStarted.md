# Getting Started

## Install

A tree MUST install the core with its console and each language it holds. One command takes them all.

```sh
repo=git+https://github.com/MoAttic/CakeUnbakeFramework
pip install "cakeunbake @ $repo" \
    "cakeunbake-n64 @ $repo#subdirectory=plugins/consoles/n64" \
    "cakeunbake-c @ $repo#subdirectory=plugins/languages/c" \
    "cakeunbake-asm @ $repo#subdirectory=plugins/languages/asm"
```

The other packages are `cakeunbake-ps2` in `plugins/consoles/ps2` and `cakeunbake-cpp` in `plugins/languages/cpp`. A library or port with no `cakeunbake.toml` still needs the language plugins.

## Quickstart

Run these inside a decomp, port or library repository.

```sh
cakeunbake check
cakeunbake install-hooks
```

`check` runs every guard that fits the repository and names the ones it skips. `install-hooks` runs it before each push. `cakeunbake --help` lists every command.

A decomp names its console in `cakeunbake.toml`, as the [plugin contract](Plugins) describes.

## Working on the framework

`bin/test`, `bin/lint` and `bin/hygiene` MUST pass before a change is sent, and `ci/build` runs all three. The first run makes `.venv` with the core and every plugin.
