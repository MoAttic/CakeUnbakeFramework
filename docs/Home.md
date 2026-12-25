# CakeUnbakeFramework Documentation

Vendor neutral reference documentation for CakeUnbakeFramework. Canonical Markdown and D2 diagrams live under `docs/` in git and mirror one way to GitHub Wiki on `main` pushes.

## Two-Track Timeline

Every game runs across two repositories that overlap naturally: the **Decomp** repository moves from a raw dump to `100%` byte-exact clean C, while the **Port** repository transitions from **Recomp** to an **Exact Native Port** as each gate unlocks.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="Artifacts/phases-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="Artifacts/phases-light.svg">
    <img src="Artifacts/phases-light.svg" alt="CakeUnbakeFramework Two-Track Decomp and Port Timeline">
  </picture>
</p>

## Pages

- [Getting Started](GettingStarted): Install the core with its plugins, then run `cakeunbake check` and `cakeunbake install-hooks`.
- [Plugins](Plugins): The console and language plugin contract, the standalone package layout and the `[project]` keys.
- [Phases](Phases): All seven vertical phases (Phase 0 Dig through Phase 6 Pure Native Engine), hard Port Gates, 100% blob mapping in Phase 0, program data units beside code units in Phase 1, and the touched function ratchet.
- [Phase 4 Shim Removal](Phase4ShimRemoval): The console agnostic contract for Phases 3 through 6: graphics shims, then OS tick and audio, then assets storage and input, then deleting `shim/`, with console saves kept.
- [Build Caching](BuildCaching): The five build cache rules (ThinLTO cache, no precompiled headers or git describe for deps, shared offline pinned deps, shared content hashed object cache, incremental ABI scan and parallel tests) behind `cakeunbake cache template` and `cakeunbake cache check`.
- [Guardrails](Guardrails): Exact versus fuzzy grading with clean code rules folded in: a byte exact function with dirty source counts fuzzy, and which rules take a budget.
- [Handoff](Handoff): The three layer guardrail stack, what `cakeunbake check` runs, and the workflow for a contributor who takes over a decomp or a port.
- [Meta](Meta): The one home of every documentation rule: folder, file names, generated pages, the Findings folder, the Home overview SVG link, wording limits, and the `wiki.no-meta-leak` gate.
- [Code Sourced Handbook](CodeSourcedHandbook): The inline `@behavior`, `@invariant`, `@bug`, `@hazard` and `@blob` docblock tags, the binary anatomy they generate (Header, Blobs, Artifacts, the mirrored Source tree and Findings), and the hard `cakeunbake check` gate.
- [Release Standard](ReleaseStandard): The dual Installer plus Portable release, the Portable archive contents, the checksum, scan and attestation job, and the generic first run extraction contract behind `cakeunbake release check`.
- [Organic Headers](OrganicHeaders): The four zero rejiggle invariants that grow clean 1 to 1 headers and canonical structs without cascading edits across matched files.
- [Native UI and GFX](NativeUiGfx): Phase 3 and 4 rule that drawing quirks need not be preserved, tests give refactor confidence, and menus and graphics are drawn with the clean CakeUnbakeFramework drawing pattern.
- [Standalone Decomp](StandaloneDecomp): A decomp repository builds with only its compiler toolchain and has zero hard dependency on CakeUnbakeFramework, which only produces it, checks it and generates specs.
- [README Generator](ReadmeGenerator): The golden decomp README format, its optional restoration block and its `[report]` keys.
- [N64 Build Passes](N64Build): The `cakeunbake n64` subcommands, the linked ELF and link map report keys, the image name key and `blobs-decoded`.
- [Javadoc Style](JavadocStyle): Rule `style.javadoc` for the CakeUnbakeFramework C docblock standard with `@param`, `@return` and `@note`, its budget, the strict touched function ratchet, and `cakeunbake spec` wiki page generation.
- [Vertical Phases Diagram](diagrams/phases.d2): Clean D2 source showing Phases 0 through 4 and both Port Gates.
- [Phase 4 Waves Diagram](diagrams/phase4-waves.d2): Clean D2 source showing Pre-Wave through Wave D shim removal and permanent preservation invariants.
