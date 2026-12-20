# Release Standard

Every game port ships two kinds of desktop release, an Installer and a Portable archive, and one first run extraction contract that every game gets from the shared runtime library. `cakeunbake release check` fails when a tree breaks a rule below (rule ids start with `release.`). The code lives in `src/cakeunbake/guard/release.py`.

## The dual release

A release holds these files, each named `Product-Version-Platform-Arch-Kind.Ext` by the runtime library's release naming module, and the kind is always spelled out.

- Installer, Windows: an exe such as `Game-1.2.3-Windows-x86_64-Installer.exe`.
- Installer, Linux: a run such as `Game-1.2.3-Linux-x86_64-Installer.run`.
- Installer, Android: an apk such as `Game-1.2.3-Android-Universal-Installer.apk`.
- Portable, Windows: a zip such as `Game-1.2.3-Windows-x86_64-Portable.zip`.
- Portable, Linux: a tar.gz such as `Game-1.2.3-Linux-x86_64-Portable.tar.gz`.
- `SHA256SUMS`, one line per file above.

A game that already spells its names in lower case keeps that spelling for both kinds. The kind stays in the name, so a portable launcher glob never matches an installer.

## The Portable archive

A Portable archive holds four files at its top level, the clean game binary, `portable.txt`, `README.txt` and `LICENSE`. It carries no game media and no installer payload. The runtime library ships one CMake helper that names and packs it, for a build target or for a packaging script run with `cmake -P`.

- **release.marker:** the packaging writes `portable.txt` beside the binary. The marker is the very text the game writes for a Portable install, so the game and the archive agree.
- Unpacking over an older Portable folder keeps the saves, because first run extraction keeps the preserved paths.

## The release job

- **release.installer:** the workflow builds and publishes the exe, the run and the apk.
- **release.portable:** it also publishes the zip and the tar.gz.
- **release.checksums:** `SHA256SUMS` lists every file with its hash.
- **release.scan:** a YARA-X scan runs over every file, and the receipt must show zero matches and zero errors.
- **release.attest:** build provenance attestations cover every file, and the receipt names the attestation id.

The release notes show one row per file, so both kinds sit in the same scan table.

## The first run contract

A game calls the runtime library's first run function once before it boots, with its descriptor and a ready callback. The callback answers true when extracted assets exist and names the folder to boot from. Its name is `shimmy_firstrun_ensure`.

- **Root:** the library's path resolver picks it. A `portable.txt` beside the binary makes the executable folder the root. Without it the root is the per user data folder (AppData or XDG). A launcher data folder or an explicit user folder moves the root and never the mode.
- **Order:** when the ready callback answers false, the call tries an explicit media path, then an environment variable the game names, then a scan of the root, then the in place wizard when a display exists.
- **Scan:** the scan takes the first file in name order that matches the descriptor media filter and passes its media validator. A Portable root is the executable folder, so a disc dropped beside the binary is found. A standard install never scans the binary folder.
- **Atomic extraction:** the extractor writes into a staging folder beside the target. An edition folder is swapped in whole, and the old one is restored when anything fails. Paths named in the descriptor's preserved paths are copied into the new folder first, so saves survive.
- **Wizard:** the setup window runs in place. It skips the install folder and the shortcut options, extracts straight into the root, writes no shortcut and launches the game in the same process.
- **Result:** the call answers ready, extracted, wizard, cancelled, no media or error, with the folder to boot from and whether to launch.

## The guardrail

- **release.first-run:** the game source calls `shimmy_firstrun_ensure`, and no source keeps staging names such as `.extracting` or `.previous-` of its own.
- **release.markdown:** a Markdown file keeps under 150 lines and 8 KiB. The README keeps under 80 lines and 4 KiB, holds no pipe table, and no file holds a middle dot.

Run `cakeunbake release check` from the project folder, or pass `--project DIR`. It prints one line per finding and exits 1 when any rule fails.

See [Standalone Decomp](Standalone-Decomp) for the zero dependency rule and [Phases](Phases) for where the port gate sits.
