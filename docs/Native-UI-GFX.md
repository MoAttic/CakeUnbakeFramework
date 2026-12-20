# Clean Native UI and GFX

The rule for Phase 3 and Phase 4 once a port draws its own menus and game graphics. See [Phases](Phases) and [Phase 4 Shim Removal](Phase-4-Shim-Removal).

## 1. Parity means look and feel, not drawing quirks

Once a port reaches human player look and feel parity plus enhancements, the cartridge or console UI and GFX drawing quirks are not look and feel. Examples are display list ordering tricks, fixed function combiner workarounds and framebuffer or memory layout accidents. They do not need to be preserved.

Gameplay timing, logic quirks that players feel, and save formats keep their own rules and stay preserved as the Phase documents state.

## 2. Objective tests allow a clean refactor

Behavior objective unit tests with full branch coverage give the confidence to rip out legacy cruft. Pin what the code does for a player in tests first, then refactor the drawing code behind those tests until the legacy shape is gone.

## 3. Clean, objective, efficient drawing code

Draw both menus and game graphics with the CakeUnbakeFramework clean drawing pattern: small, objective and efficient code that reads straight through. Each draw path states its intent, takes its inputs as plain parameters, and carries no hidden console state. Document it with the docblock standard in [Javadoc Style](Javadoc-Style).

## 4. Deterministic shader and pipeline prewarming

Because the native renderer is controlled at build time, shader and pipeline prewarming is deterministic. It iterates every valid pipeline state combination for both the base game and loaded mods, so no draw ever compiles a shader or builds a pipeline lazily and stutter cannot occur.

## 5. Dynamic UI scaling

Phase 3 and Phase 4 menus scale to any display with these rules.

- **Normalized space:** Replace hardcoded console pixel tables with one normalized 0.0 to 1.0 coordinate space. Live surface size, aspect ratio and safe zone inset drive it, and every layout reads from it.
- **Authentic chrome:** Build chrome from 9 slice (NinePatchRect) and container layouts. Corners, bevels and medallions keep a fixed aspect. Straight edge rails stretch on one axis only, and center panels fill dynamically.
- **3D menu previews:** Derive embedded 3D preview viewports, scissors and aspect preserving cameras directly from the shared normalized bay rect.
- **Responsive archetypes:** Group menus into archetypes that scale from 9:32 portrait through 4:3, 16:9, 21:9 and 64:9 up to 8K at high DPI.
- **First boot HUD anchor:** When no settings file exists, center the HUD on ultrawide displays (aspect wider than 16:9) and use the four corner anchors on every other display. Persist the pick as an explicit setting (centered or corners). Never store an auto value, so the choice stays stable after the display changes.
- **Safe zone inset:** A slider from 0 to 15 percent insets the normalized rect on every side. Clamp stored values to that range before any layout reads them.
- **Infinite Hz transitions:** Drive UI transitions by delta time, never by frame count, so motion looks the same at 30, 60, 144, 240 or 1000 Hz and beyond. Set no fixed framerate cap. Use a linear step or the exponential damp `1 - exp(-rate * dt)`, and treat a non positive or non finite delta time as no progress.
- **Obsidian black surround:** Paint everything outside the menu stage obsidian black, never a stretched or letterboxed copy of the art.
- **Rail expansion:** Chrome built from 9 slice rails expands with the display up to 16:9. Wider displays such as 21:9 and 64:9 keep the 16:9 stage centered in the dark backdrop.
- **Portrait reflow:** On portrait displays such as 9:32, stack the layout vertically. Put the 3D preview bays in a top row above the main pane or roster.
