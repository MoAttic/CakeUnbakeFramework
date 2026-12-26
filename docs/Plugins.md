# Plugins

The core ships no console and no language. Each one is a package of its own under `plugins/`. Every console pairs with every language.

## Layout

```
plugins/
  consoles/<name>/    pyproject.toml, README.md, src/cakeunbake_<name>/, tests/
  languages/<name>/   pyproject.toml, README.md, src/cakeunbake_<name>/, tests/
```

A console plugin MUST register its instance under the entry point group `cakeunbake.consoles`. A language plugin MUST register under `cakeunbake.languages`. The entry point name MUST equal the plugin name.

## Console plugins

A console extends `ConsolePlugin` from `cakeunbake.plugin`.

- Data: `name`, `title`, `hash_algorithm`, `report_kind`, `abi`, `families`, `asflags` and `libraries`.
- `unpack`, `header`, `readers` and `image_name` read a dump and name the image.
- `target_compile_flags` and `target_assemble_flags` give the flags of the console. An unknown compiler family is refused.
- `supports_language` answers true unless the console overrides it.
- `register_cli` MAY add subcommands, as the [N64 build passes](N64Build) do.

## Language plugins

A language extends `LanguagePlugin` from `cakeunbake.language`. It holds `name`, `title`, `suffixes`, `headers`, `dialect` and `argv(console, toolchain, source, output, includes)`.

`dialect` MUST be `c`, `c++`, `asm` or `other`. The core keeps no suffix list, so the guardrails, the unit map and the dig ask the installed languages which files are source and which belong to the C family.

- `c` owns `.c` and `.h`. It needs `[toolchain] cc`.
- `cpp` owns `.cpp`, `.cc`, `.cxx`, `.hpp`, `.hh` and `.hxx`. It needs `[toolchain] cxx`.
- `asm` owns `.s`, `.S`, `.asm`, `.inc`, `.dsm`, `.vsm` and `.vcl`. It needs `[toolchain] as`.

Two languages MUST NOT claim one suffix.

## Project file

`[project] console` MUST name an installed console. `[project] languages` MAY list the languages of the tree. Every listed language MUST be installed.

```toml
[project]
console = "ps2"
languages = ["c", "cpp", "asm"]
```

`cakeunbake plugins` prints every installed console against every installed language.
