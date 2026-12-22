# CakeUnbakeFramework Documentation

Vendor neutral reference documentation for CakeUnbakeFramework. Canonical Markdown and D2 diagrams live under `docs/` in git and mirror one way to GitHub Wiki on `main` pushes.

## Two-Track Timeline

Every game runs across two repositories that overlap naturally: the **Decomp** repository moves from a raw dump to `100%` byte-exact clean C, while the **Port** repository transitions from **Recomp** to an **Exact Native Port** as each gate unlocks.

```mermaid
flowchart TD
    subgraph DECOMP["Decomp Repository"]
        D0["Phase 0: Blobs First\n100% ROM/disc bytes in blobs.tsv\nHash roundtrip + asset banks"]
        D1["Phase 1: Map\n100% code, data, and functions\nCompiling as fuzzy or exact C"]
        D2["Phase 2: Recreate\nAuthentic studio C\n0 cheats, 0 placeholders, mirrored docs"]
        D3["Phase 3: Proof\n100% exact functions, data, and blobs\nByte-exact hash match, 0 cheats"]
        D0 --> D1
        D1 --> D2
        D2 --> D3
    end

    subgraph PORT["Port Repository"]
        P0["Dump and Asset Setup\nVerify user dump\nUnpack Phase 0 asset banks"]
        P1["Recomp Port\nPlayable over hardware shims\nWidescreen, stable FPS, seedable RNG"]
        P2["Exact Native Cutover\nReplace recomp with exact C\nRemove graphics shims"]
        P3["Phases 4 to 6: Pure Native Engine\nOS/tick/audio, storage/input\nDelete shim/, keep console saves"]
        P0 --> P1
        P1 --> P2
        P2 --> P3
    end

    D0 -. "Asset decoders" .-> P0
    D1 == "Port Gate 1: Unlocks Recomp" ==> P1
    D2 -. "Clean structs and fixes" .-> P1
    D3 == "Port Gate 2: Unlocks Exact Native" ==> P2
```

## Pages

- [Phases](Phases): All seven vertical phases (Phase 0 Dig through Phase 6 Pure Native Engine), hard Port Gates, 100% blob mapping in Phase 0, program data units beside code units in Phase 1, and the touched function ratchet.
- [Phase 4 Shim Removal](Phase4ShimRemoval): The console agnostic contract for Phases 3 through 6: graphics shims, then OS tick and audio, then assets storage and input, then deleting `shim/`, with console saves kept.
- [Build Caching](BuildCaching): The five build cache rules (ThinLTO cache, no precompiled headers or git describe for deps, shared offline pinned deps, shared content hashed object cache, incremental ABI scan and parallel tests) behind `cakeunbake cache template` and `cakeunbake cache check`.
- [Handoff](Handoff): The three layer guardrail stack, what `cakeunbake check` runs, and the workflow for a contributor who takes over a decomp or a port.
- [Meta](Meta): The one home of every documentation rule: folder, file names, generated pages, the Findings folder, the Home overview SVG link, wording limits, and the `wiki.no-meta-leak` gate.
- [Code Sourced Handbook](CodeSourcedHandbook): The inline `@behavior`, `@invariant`, `@bug`, `@hazard` and `@blob` docblock tags, the binary anatomy they generate (Header, Blobs, Artifacts, the mirrored Source tree and Findings), and the hard `cakeunbake check` gate.
- [Release Standard](ReleaseStandard): The dual Installer plus Portable release, the Portable archive contents, the checksum, scan and attestation job, and the generic first run extraction contract behind `cakeunbake release check`.
- [Organic Headers](OrganicHeaders): The four zero rejiggle invariants that grow clean 1 to 1 headers and canonical structs without cascading edits across matched files.
- [Native UI and GFX](NativeUiGfx): Phase 3 and 4 rule that drawing quirks need not be preserved, tests give refactor confidence, and menus and graphics are drawn with the clean CakeUnbakeFramework drawing pattern.
- [Standalone Decomp](StandaloneDecomp): A decomp repository builds with only its compiler toolchain and has zero hard dependency on CakeUnbakeFramework, which only produces it, checks it and generates specs.
- [README Generator](ReadmeGenerator): The golden decomp README format, its optional restoration block and its `[report]` keys.
- [Javadoc Style](JavadocStyle): Rule `style.javadoc` for the CakeUnbakeFramework C docblock standard with `@param`, `@return` and `@note`, its budget, the strict touched function ratchet, and `cakeunbake spec` wiki page generation.
- [Vertical Phases Diagram](diagrams/phases.d2): Clean D2 source showing Phases 0 through 4 and both Port Gates.
- [Phase 4 Waves Diagram](diagrams/phase4-waves.d2): Clean D2 source showing Pre-Wave through Wave D shim removal and permanent preservation invariants.
