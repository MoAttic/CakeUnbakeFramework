# Clean Native UI and GFX

The rule for Phase 3 and Phase 4 once a port draws its own menus and game graphics. See [Phases](Phases) and [Phase 4 Shim Removal](Phase-4-Shim-Removal).

## 1. Parity means look and feel, not drawing quirks

Once a port reaches human player look and feel parity plus enhancements, the cartridge or console UI and GFX drawing quirks are not look and feel. Examples are display list ordering tricks, fixed function combiner workarounds and framebuffer or memory layout accidents. They do not need to be preserved.

Gameplay timing, logic quirks that players feel, and save formats keep their own rules and stay preserved as the Phase documents state.

## 2. Objective tests allow a clean refactor

Behavior objective unit tests with full branch coverage give the confidence to rip out legacy cruft. Pin what the code does for a player in tests first, then refactor the drawing code behind those tests until the legacy shape is gone.

## 3. Clean, objective, efficient drawing code

Draw both menus and game graphics with the CakeUnbakeFramework clean drawing pattern: small, objective and efficient code that reads straight through. Each draw path states its intent, takes its inputs as plain parameters, and carries no hidden console state. Document it with the docblock standard in [Javadoc Style](Javadoc-Style).
