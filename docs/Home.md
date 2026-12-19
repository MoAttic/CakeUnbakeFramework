# CakeUnbakeFramework Documentation

Vendor neutral reference documentation for CakeUnbakeFramework. Canonical Markdown and D2 diagrams live under `docs/` in git and mirror one way to GitHub Wiki on `main` pushes.

## Pages

- [Phases](Phases): All five vertical phases (Phase 0 Dig through Phase 4 Shim Removal and Full Modern Overhaul), hard Port Gates, 100% blob mapping in Phase 0, program data units beside code units in Phase 1, and the touched function ratchet.
- [Phase 4 Shim Removal](Phase-4-Shim-Removal): Permanent console save interoperability, N64 CC vs PS2 GS shader compile stutter strategy, dependency-ordered Waves A through D, and port roadmap mapping.
- [Organic Headers](Organic-Headers): The four zero rejiggle invariants that grow clean 1 to 1 headers and canonical structs without cascading edits across matched files.
- [Native UI and GFX](Native-UI-GFX): Phase 3 and 4 rule that drawing quirks need not be preserved, tests give refactor confidence, and menus and graphics are drawn with the clean CakeUnbakeFramework drawing pattern.
- [Standalone Decomp](Standalone-Decomp): A decomp repository builds with only its compiler toolchain and has zero hard dependency on CakeUnbakeFramework, which only produces it, checks it and generates specs.
- [README Generator](README-Generator): The golden decomp README format, its optional restoration block and its `[report]` keys.
- [Javadoc Style](Javadoc-Style): Rule `style.javadoc` for the CakeUnbakeFramework C docblock standard with `@param`, `@return` and `@note`, its budget, the strict touched function ratchet, and `cakeunbake spec` wiki page generation.
- [Vertical Phases Diagram](diagrams/phases.d2): Clean D2 source showing Phases 0 through 4 and both Port Gates.
- [Phase 4 Waves Diagram](diagrams/phase4-waves.d2): Clean D2 source showing Pre-Wave through Wave D shim removal and permanent preservation invariants.
