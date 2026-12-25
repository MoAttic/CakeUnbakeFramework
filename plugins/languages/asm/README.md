# Assembly language plugin

The `asm` language owns `.s`, `.S`, `.asm`, `.inc`, `.dsm`, `.vsm` and `.vcl` files. It covers boot blocks, startup units, microcode and units not yet recreated.

- Builds a unit with `[toolchain] as`, the console assembler flags and `asflags`.
- A project with no assembler is refused.
- Pairs with the [Nintendo 64](../../consoles/n64/README.md) and [PlayStation 2](../../consoles/ps2/README.md) plugins.

See the [plugin contract](../../../docs/Plugins.md).
