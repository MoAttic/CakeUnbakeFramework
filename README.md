<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/cakeunbake-banner-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/cakeunbake-banner-light.png">
    <img alt="CakeUnbakeFramework" src="docs/assets/cakeunbake-banner-light.png" width="380">
  </picture>
</p>

CakeUnbakeFramework is a decompilation framework with N64 and PS2 plugins. It is a personal tool and is not officially maintained.

## Features

- Phase reports from the first dig to a [native port](docs/Phases.md).
- Exact and fuzzy [match grading](docs/Guardrails.md) for every function.
- One `check` command for every [guardrail](docs/Handoff.md).
- Reference pages generated from [code comments](docs/CodeSourcedHandbook.md).
- Python 3.12 or newer, no runtime dependencies.

## Tenets

- **Matching bytes and clean source**: A function counts as exact only when its bytes match and its source is clean ([Guardrails](docs/Guardrails.md)).
- **No cheats**: Inline assembly, fake matches and machine names never get a budget ([Guardrails](docs/Guardrails.md)).
- **Phases in order**: A phase closes only after every earlier phase passes ([Phases](docs/Phases.md)).
- **No off switch**: The local hook, CI and the phase gates hold the same rules, and no rule can be turned off ([Handoff](docs/Handoff.md)).
- **Decomps stand alone**: A decomp builds with only its compiler toolchain and never needs this framework ([Standalone Decomp](docs/StandaloneDecomp.md)).
- **Code writes the reference**: Behavior, original bugs and hazards are documented beside the code, and stale pages fail the check ([Code Sourced Handbook](docs/CodeSourcedHandbook.md)).
- **Two ways to install**: Every port ships an Installer and a Portable archive with the same first run ([Release Standard](docs/ReleaseStandard.md)).

## Install

```sh
pip install git+https://github.com/MoAttic/CakeUnbakeFramework
```

Run these inside a decomp, port or library repository:

```sh
cakeunbake check
cakeunbake install-hooks
```

`check` runs every guard that fits the repository and names the ones it skips. `install-hooks` runs it before each push. `cakeunbake --help` lists every command.

## Documentation

[Wiki](docs/Home.md) | [Phases](docs/Phases.md) | [Guardrails](docs/Guardrails.md) | [Handoff](docs/Handoff.md) | [GNU GPL v3 or later](LICENSE)
