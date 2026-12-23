# Clean Native UI and GFX

The rule for Phase 3 and Phase 4 once a port draws its own menus and game graphics, with the parity evidence and deterministic RNG standard behind that refactor. It binds N64 and PS2 ports alike. See [Phases](Phases) and [Phase 4 Shim Removal](Phase4ShimRemoval).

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

## 6. Side by side parity evidence

Every parity journal and phase proof compares the baseline on the left with the refactored native build on the right. The baseline is the cartridge, the disc or the prior release. Both sides get equal size and the same inputs.

The side by side comparison covers rendered graphics and GUI only.

- **Coverage:** Every menu combination and every quick gameplay demo clip has a pair.
- **Stills:** Keep each shot as its own PNG file and lay the pairs out in a 2 column grid. Never use contact sheets.
- **Clips:** Pair each demo as H.264 video with AAC audio in faststart MP4, one baseline clip and one native clip.
- **Capture:** Record from outside the game, as the capture rule in [Phases](Phases) states.
- **Matched fullscreen:** Record the baseline and native sides fullscreen in the same way, with matching video quality: the same output resolution, frame rate and encode settings. Never record the native side as a floating window.
- **One continuous session:** On each side, navigate all menu combinations in one unbroken session. Move from one combination to the next without restarting from scratch.

## 7. Deterministic RNG seeding

Every port routes randomness through one seedable seam, `motech_rng`, with its seed in the `g_rngSeed` cvar. Settings and the console both set it.

- **Seed values:** 0 draws boot entropy. A non zero value pins a deterministic seed.
- **Independent streams:** Gameplay draws from its own stream, apart from cosmetic and UI draws, so an added effect or menu animation never shifts a gameplay result.
- **Snapshot and restore:** The state of every stream can be saved and restored, so a scenario restarts from the same point.
- **Display Hz independence:** Draw from fixed simulation ticks and game events, never from rendered frames. With a pinned seed and the same inputs, a scenario or quick gameplay demo reproduces identically on every run at any display Hz.
- **Authentic odds:** Keep the original generator math wherever players can feel its results.

## 8. Behavior parity gives refactor confidence

The goal is full parity of everything a player can see, hear or feel. With that pinned, a port can refactor away from N64 and PS2 quirks and keep the authentic look and feel. Three layers enforce it together.

- **Engine mechanisms:** The seeded RNG seam, the fixed tick clock and demo replay make a run repeatable.
- **Conformance tests:** The tests in section 2 pin each player visible behavior and must pass before and after a refactor.
- **Phase gates:** The exit gates in [Phases](Phases), such as matching golden frames for graphics, prove the result. The side by side evidence in section 6 proves graphics and GUI. A difference a player can notice fails parity unless it is a listed enhancement.
