# CakeUnbakeFramework

Decompilation framework with N64 and PS2 plugins. Personal tool, not officially maintained.

## Install

```sh
pip install git+https://github.com/MoAttic/CakeUnbakeFramework
```

Python 3.12+, zero external dependencies. Run `cakeunbake --help` for commands (`dig`, `proposal`, `verify`, `report`, `recipe`, `lint`, `phase`, `plugins`).

Five phases: hints, map, recreate, proof, port. `cakeunbake phase` reports them, `lint --diff <ref>` ratchets touched functions.

## License

[GNU GPL v3 or later](LICENSE)
