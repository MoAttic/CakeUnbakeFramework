# Decomp README Generator

`cakeunbake report` writes the whole decomp README when the project has none, and otherwise rewrites only the block between `<!-- progress -->` and `<!-- /progress -->`. A golden test holds the format byte for byte.

## Layout

- Title `# <title> decompilation`, the matching decompilation line, and the no game content notice.
- An optional centered restoration block, written only when a link or image is configured.
- `## Progress` with the exact markers, an `all` row plus one row per version, the optional overview link, and one single column table per version holding its SHA256 and its code, data, functions and blobs rows.
- `## Development & Contributions`, `## License` and `## Dependencies` with the dependency markers.

## Configuration

These keys sit in the `[report]` table of `cakeunbake.toml`.

- `platform`, `docs_dir`, `map_version`, `map_link` and `map_repo` shape the intro and the overview image.
- `restoration_link`, `restoration_image` and `restoration_alt` turn on the restoration block.
- `dependencies` is a list of `[name, url]` pairs.

The `all` row counts the platform header bytes of each image as done, so a finished tree reads 100.00% of its image bytes.
