# N64 Build Passes

The `n64` [console plugin](Plugins) ships the passes a Nintendo 64 tree runs between its compiler, assembler and linker. They are the `cakeunbake n64` subcommands. Each takes every path it reads or writes as an argument, so a tree wires them into its own build file and needs no script of its own.

## Subcommands

- `n64 asm-deps --asm-root DIR --build DIR --sources A,B --out FILE VERSION...` writes the make rules that tie each object to the extracted files its `INCLUDE_ASM`, `INCLUDE_RODATA` and `INCLUDE_DATA` lines name.
- `n64 keep-dates --asm-root DIR --build DIR save|restore VERSION` gives unchanged extracted files their old dates back after an extraction wrote them all again.
- `n64 stamp-sweep --build DIR VERSION...` dates a stamp and drops an object made from other bytes than its inputs now hold.
- `n64 preprocess --build DIR --flags=TEXT [--hdrkey TOOL] --preprocessor TOOL STAMP ARG...` runs the preprocessor, keeps the text's date while its compile key holds and records the stamp for the next sweep.
- `n64 fsplit IN OUT [--phase KEY:N]...` gives each function and each read-only block a section of its own.
- `n64 hilo-hazard FILE` puts two nops between an `mfhi` or `mflo` and the next `mult`, `div`, `mthi` or `mtlo`.
- `n64 strip-align FILE --start N [--sections a,b]` drops data alignment a start off an 8 byte boundary cannot meet.
- `n64 textcut FILE SECTION:SIZE:NEXT...` cuts a function's text section where the image holds it in several runs.
- `n64 unreloc FILE` zeroes relocated fields, empties the relocation sections and stops loading read-only data.
- `n64 trim-text FILE SIZE` cuts an object's text to a size when the rest is zero.
- `n64 nm-pick RAW MATCHING OUT --ld TOOL` picks a draft object or the matching one, and writes a `.pick` verdict beside it.
- `n64 fill-data --data DIR --rom FILE --splat FILE` rewrites each extracted data file as its image slice.
- `n64 splat-check FILE...` fails when a symbol starts inside another declared symbol of the same segment.

## The linked report

The report reads the units, symbols, functions and exact data of a version from its linked ELF and link map when `[report]` names them. A path may hold `{version}`.

```toml
[report]
elf = "build/{version}/game.elf"
map = "build/{version}/game.map"
skip_objects = ["assets/"]
```

- `cakeunbake report` then reads both files directly and needs no `units.tsv`, `symbols.tsv`, `functions.tsv` or `data-exact.json`.
- `cakeunbake linked [--version V]` writes those four tables and `verify.json` from the same files, for the commands that read tables.
- A function counts exact because the whole rebuilt image hashes to the hash of record. A differing image stops the run.
- A function that no object of the link map holds stops the run with its name.
- `skip_objects` lists object path prefixes, below `build/<version>/`, that the map leaves out.

## The image name

The rebuilt image of a version is the file the project names. Set `image` in a `[[version]]` table, or once for every version in a `[build]` table.

```toml
[build]
image = "Game.z64"
```

A version with neither is refused.

## Packed segments

Program code or data that the cartridge holds only inside an RNC block is a segment of its own. It takes exactly these keys.

```toml
[[version.segment]]
name = "main_data"
rnc = 0x783690      # ROM offset of the RNC block header
at = 0xB4A6C        # first byte of the segment in the unpacked block
size = 0x43404
vram = 0x800B5D6C
code = false
```

The plugin unpacks the block with both CRCs checked. Set `code = true` for compressed code and `code = false` for data. The report counts the segment in the `code` or `data` figures, and again under `code.packed` or `data.packed`. Those bytes are not bytes of the ROM, so the `all` row leaves them out. The report counts the ROM bytes of the compressed block as `packed_rom`, not as blob bytes. It credits them in the proportion of the unpacked bytes that match.

## Decoded blobs

`cakeunbake blobs-decoded TABLE [--version V]` writes `build/<v>/blobs-decoded.json` from a TOML table of decoded blob rows. The table holds `schema = 1` and one `[blob.<name>]` per row with `state`, `type`, `exact` and `rom.<version>` ranges.

The file is a list of `{start, end, name, kind, exact}` objects. Any other entry is refused.

- `exact = true`: an encoder writes the same bytes again from the decoded content. The report counts these as `blobs.decoded`.
- `exact = false`: a decoder or a token replay accepted the bytes. The report counts these as `blobs.estimate` and shows them as the `~` share of the blobs bar.

A tree declares blob decoding with a `blobs-decoded` target in its `Makefile`, or with `blobs_decoded = true` under `[report]`. `cakeunbake report` then stops with an error when any version lacks `build/<v>/blobs-decoded.json`, and writes nothing.
