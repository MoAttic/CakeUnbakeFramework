# Decomp README Generator

`cakeunbake report` writes the whole decomp README when the project has none, and otherwise rewrites only the block between `<!-- progress -->` and `<!-- /progress -->`. A golden test holds the format byte for byte.

## Layout

- An optional centered Ko-fi badge on line 1. The generator always writes it.
- Title `# <title> decompilation`, the matching decompilation line, and the no game content notice.
- An optional centered restoration block, written only when a link or image is configured.
- `## Progress` with the exact markers, an `all` row plus one row per version, the optional website overview link when `map_link` is set, and one single column table per version holding its SHA256 and its code, data, functions and blobs rows.
- `## License` and `## Dependencies` with the dependency markers.

## Configuration

These keys sit in the `[report]` table of `cakeunbake.toml`.

- `platform`, `docs_dir`, `map_version`, `map_link` and `map_repo` shape the intro and the overview image.
- `restoration_link`, `restoration_image` and `restoration_alt` turn on the restoration block.
- `dependencies` is a list of `[name, url]` pairs.
- `elf`, `map` and `skip_objects` make the report read the linked ELF and link map directly, see [N64 Build Passes](N64Build).

The overview image, the maps and the reports sit in `docs_dir`. It is `docs/Artifacts` unless the project file names another folder.

## The readme guard

`cakeunbake check` runs the readme guard on every decomp repository, the ones with a `cakeunbake.toml`. It reads `README.md` against the layout above and allows no extra top level section, so Status, Setup, Commands and Layout sections are findings. The generated README always passes. A repository with another README MUST be regenerated or brought to this format by hand. See [Handoff](Handoff) for the rules.

The `all` row counts the platform header bytes of each image as done, so a finished tree reads 100.00% of its image bytes.
