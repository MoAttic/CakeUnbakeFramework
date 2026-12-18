# Phase 4: Shim Removal and Full Modern Overhaul

Phase 4 begins only after **Port Gate 2** (Phase 3 passes 100% byte exact proof with zero cheats, and the port runs on recreated original source). Every decision below leans on the hardware quirks, binary formats, and timing invariants recorded across Phases 0 through 3.

## Permanent Invariants (Never Removed)

Some console compatibility components are preservation features, not temporary shims. Phase 4 keeps these permanently across every console:

- **Native console save and memory card format interoperability:** Always keep authentic console save formats readable and writable directly (for example N64 Controller Pak `.mpk` / PFS images, PS2 Memory Card `.ps2` images, GameCube `.gci` / `.raw`, and equivalent console formats). Players should always be able to move saves freely between real hardware, flashcarts, emulators, and the native port. Keep host-only preferences (resolution, keybinds, audio sliders, mod selection) in a separate host config file so console saves stay 100% authentic.
- **Cross-platform installer, crash reporter, and uninstaller kit:** Shared packaging, first-run dump validation, and portable user layouts stay separate from console hardware emulation.
- **Regression, determinism, and replay harnesses:** Golden frame, audio, input, and TAS playback tests stay permanently to catch behavioral drift during each removal wave.

## Graphics Pipeline and Shader Compile Stutter Strategy

Different consoles face very different shader compilation profiles when translating console drawing commands to modern GPUs:

- **N64 (RDP 2-cycle Color Combiner):** The N64 Reality Display Processor exposes a large 2-cycle combinatorial mux (`(A - B) * C + D` across color and alpha, combined with geometry mode, blender, fog, and alpha-compare state). Display-list shims such as Fast3D compile a distinct GPU shader program lazily the first time each state tuple appears. Any newly met explosion, flash, particle, or split-screen HUD pass stutters on synchronous compilation.
  - **Pre-Wave mitigation (1.0 launch window):** Do not rip out the display-list shim during a 1.0 stabilization window. Prewarm the observed shader set from census recordings at startup, or route unseen states through a small uber-shader fallback, so gameplay hits target framerates without risking visual regressions across maps and split-screen modes.
  - **Phase 4 Wave B permanent fix:** Replace `gSP` / `gDP` display-list emission with native renderer passes backed by a small fixed material set (for example modulate, untextured, texture-only, decal, and sky/effect passes) compiled once at startup. Eliminating arbitrary N64 combiner permutations permanently removes shader compile stutter.
- **PS2 (Graphics Synthesizer):** PS2 GS has no programmable 2-cycle combiner mux. Draw state reduces to four fixed texture functions (`TFX`: modulate, decal, highlight, highlight2), RGB vs RGBA toggle (`TCC`), Gouraud or flat shading, fog, alpha test, CLUT palette lookup, and fixed alpha blending.
  - **Software-to-GPU transition:** A software GS rasterizer has zero shader compile stutter at the cost of CPU rasterization. Moving PS2 GS to GPU shaders is far less susceptible to stutter than N64 CC because one compact uber-shader or a few dozen pipelines precompiled at startup covers virtually every draw call.
  - **Phase 4 Wave B permanent fix:** Replace GS register streams and VRAM texture uploads with native renderer passes and decoded textures, eliminating GS state emulation completely.

## Dependency-Ordered Shim Removal Waves

Track every remaining console API symbol in a monotonic deprecation ledger (open symbol count may only fall, and marking a symbol removed bans it across game source). Remove shims in dependency order so each wave cleanly unlocks the next milestone:

### Pre-Wave: 1.0 Stability and Ledger Baseline

- Freeze the byte-exact decomp at Port Gate 2 and ship the 1.0 native port over the hardware shim.
- Mitigate N64 CC shader compile stutter with startup prewarming or uber-shader fallback.
- Record every open console shim entry point in the port's deprecation ledger and keep replay/smoke tests green on every commit.

### Wave A: UI and Host Input (Lowest Risk)

- Move menus, prompts, button glyphs, control bindings, and host options out of console shim wrappers into native `code/ui/` and `code/client/` modules.
- Retire fake controller polling packets (such as N64 SI / PIF or PS2 IOP pad RPC wrappers) in favor of native action-based input across gamepad, keyboard, and mouse.
- **Keep console save and memory card format handling untouched and interoperable** (N64 Controller Pak, PS2 Memory Card, and equivalent formats remain native first-class storage alongside separate host configs).

### Wave B: Graphics and Display Lists (Highest FPS and Stutter Payoff)

- Retire console display-list and register-stream shims pass by pass so regressions stay isolated:
  1. HUD, menus, and 2D overlays first
  2. Particles, decals, and post-processing effects second
  3. World geometry, lighting, and skinned actors third
- Submit geometry directly to a native `code/renderer/` backend using a small fixed material shader set compiled once at startup.
- Unlocks permanent freedom from shader compile stutter, removes Fast3D / GS emulation overhead, enables 4K/8K high-framerate rendering, WebAssembly WebGL2/WebGPU builds, and native modern model overrides.

### Wave C: Audio and DSP / RSP Microcode (Prerequisite for Rollback)

- Replace vendored audio microcode interpreters (such as N64 RSP audio ABI or PS2 SPU2/IOP sound RPC shims) and virtual-clock audio FIFOs with a direct native mixer in `code/client/` streaming decoded sound banks and WAV/OGG overrides.
- Breaks the coupling between audio buffer refills and fake console interrupt clocks, so rollback netcode can re-simulate frames cleanly without audio stalls or crackling, and WebAssembly audio runs cleanly without guest threads.

### Wave D: Asset DMA, OS Scheduler, Clock, and Guest Memory / TLB (Unlocks Rollback, WASM, and Sandboxed Modding)

- Once Waves B and C stop passing display lists and audio buffers through guest addresses, only the main loop and asset loader still call console OS primitives (`osCreateThread`, `osRecvMesg`, `osPiStartDma`, `osMapTLB`, or PS2 EE kernel / SIF / CDVD equivalents).
- Replace cartridge or disc DMA with a layered native pack virtual filesystem in `code/qcommon/` (base extracted assets plus loose and `.pk3` / `.zip` mod overrides, zero raw ROM offsets or endian swapping at runtime).
- Replace cooperative guest threads, virtual clocks, and VI / VBlank interrupt shims with one deterministic native fixed-timestep `SV_Frame` / `CL_Frame` loop decoupled from display refresh rate.
- Delete guest RDRAM / TLB virtual address windows, Win32 placeholder reservations, and signal-handler register fault shims in favor of typed 64-bit native structs.
- Unlocks deterministic state snapshots for client/server rollback netcode, zero-shim WebAssembly browser builds, and sandboxed Quake 3-style modding.

## Two Clean Code Milestones

Both land in the Pre-Wave, before Wave A, because every wave check, replay and rollback leans on them.

- **Seedable random seam:** Find every use of the game random generator and route it through one deterministic, seedable module. A test or replay pins the seed and gets identical draws, so a problem spot replays on demand. Draw counts are visible to tests.
- **One timing module:** Unify frame rate caps, pacing, sleeps, menu periods, and frame unlock for menus and gameplay in one Quake 3 style module. It runs on a pure integer clock with a fake clock for tests, and no path keeps its own timer.

## Mapping Phases to Port Roadmaps

- **Phases 0 and 1 -> Port Gate 1:** Recompilation and Installers milestone.
- **Phases 2 and 3 -> Port Gate 2:** 1.0 Native Port milestone, byte-exact across regional releases.
- **Phase 4 (Waves A through D):** Hardware Shim Removal, high-framerate overhaul, Rollback Netcode, WebAssembly, and Sandboxed Modding milestones, with console save interoperability kept.
