<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/cakeunbake-banner-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/cakeunbake-banner-light.png">
    <img alt="CakeUnbakeFramework" src="docs/assets/cakeunbake-banner-light.png" width="380">
  </picture>
</p>

CakeUnbakeFramework is a decompilation framework.

## Features

- Phase reports from the first dig to a [native port](docs/Phases.md).
- Exact and fuzzy [match grading](docs/Guardrails.md) for every function.
- One `check` command for every [guardrail](docs/Handoff.md).
- Reference pages generated from [code comments](docs/CodeSourcedHandbook.md).
- Console and language [plugins](plugins/README.md) on one [contract](docs/Plugins.md), each a package of its own.

## Tenets

- **Matching bytes and clean source**: A function counts as exact only when its bytes match and its source is clean ([Guardrails](docs/Guardrails.md)).
- **No cheats**: Inline assembly, fake matches and machine names never get a budget ([Guardrails](docs/Guardrails.md)).
- **Phases in order**: A phase closes only after every earlier phase passes ([Phases](docs/Phases.md)).
- **No off switch**: The local hook, CI and the phase gates hold the same rules, and no rule can be turned off ([Handoff](docs/Handoff.md)).
- **Decomps stand alone**: A decomp never needs this framework to be worked on ([Standalone Decomp](docs/StandaloneDecomp.md)).
- **Code writes the reference**: Behavior, original bugs and hazards are documented beside the code, and stale pages fail the check ([Code Sourced Handbook](docs/CodeSourcedHandbook.md)).
- **Two release kinds**: Every port ships an Installer and a Portable archive with the same first run ([Release Standard](docs/ReleaseStandard.md)).

## Documentation

[Wiki](docs/Home.md) | [Plugins](docs/Plugins.md) | [Phases](docs/Phases.md) | [Guardrails](docs/Guardrails.md) | [Getting Started](docs/GettingStarted.md) | [GNU GPL v3 or later](LICENSE)
