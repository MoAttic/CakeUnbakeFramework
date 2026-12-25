# C++ language plugin

The `cpp` language owns `.cpp`, `.cc`, `.cxx`, `.hpp`, `.hh` and `.hxx` files. The last three are headers.

- Builds a unit with `[toolchain] cxx`, the console target flags and `cxxflags`.
- A project with no `cxx` is refused. The C compiler is never used in its place.
- Pairs with the [Nintendo 64](../../consoles/n64/README.md) and [PlayStation 2](../../consoles/ps2/README.md) plugins.

See the [plugin contract](../../../docs/Plugins.md).
