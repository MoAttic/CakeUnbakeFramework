# Shim Removal Contract: Phases 3 Through 6

This is the console agnostic contract for deleting every hardware shim. It starts at **Port Gate 2** (byte exact proof with zero cheats, the port running on recreated source) and ends when `shim/` no longer exists. Each phase closes only after the earlier one passes, and every decision leans on the quirks, formats and timing invariants recorded in Phases 0 through 3.

## Ledger and Gate Rule

Track every remaining console API symbol in a monotonic deprecation ledger. The open count may only fall, and marking a symbol removed bans it across game source. A phase closes when its symbols read zero in the ledger, its replay and determinism harnesses stay green, and its removed shims are deleted from the tree, not bypassed.

## Permanent Invariants (Never Removed)

These are preservation features, not shims, and they survive Phase 6:

- **Console save interoperability:** Authentic console save and memory card images (for example N64 Controller Pak, PS2 Memory Card, GameCube `.gci` and `.raw`) stay readable and writable, so saves move freely between real hardware, flashcarts, emulators and the native port. Host only preferences live in a separate host config.
- **Installer, crash reporter and uninstaller kit:** Packaging, first run dump validation and portable user layouts stay separate from console behavior.
- **Regression, determinism and replay harnesses:** Golden frame, audio, input and demo playback tests stay forever to catch drift in every phase.

## Phase 3: Delete Graphics Shims

Phase 3 proves the decomp byte exact, then deletes the console graphics high level emulation shims.

- **Native renderer:** Replace display list and register stream emission with native passes over a small fixed material set (modulate, untextured, texture only, decal, sky and effect) compiled once at startup. Cut over pass by pass so regressions stay isolated: HUD and menus, then particles and effects, then world and actors.
- **Native UI:** Menus, prompts, glyphs and host options move to native UI modules. See [Native UI and GFX](Native-UI-GFX).
- **Editable asset packs:** Textures, models and tables load from open, editable packs with loose file overrides, never from raw console formats at draw time.
- **Restartable scene decoders:** Each scene decodes from its asset pack through a decoder that can stop and restart on any frame, so loading, snapshots and replay never depend on shim state.
- **Stutter strategy:** Lazy shader compile on a combiner style GPU mux stutters. Before cutover, prewarm the observed shader set at startup or fall back to an uber shader. The fixed material set removes the cause for good. A fixed function rasterizer with few draw states needs only a compact uber shader or a small precompiled set.
- Exit gate: zero graphics shim symbols in the ledger, zero display list or register stream calls in game source, and golden frames match.

## Phase 4: Move Timing Off Display Interrupts

- **OS and scheduler:** Replace cooperative guest threads, message queues and interrupt driven task switching with one deterministic native scheduler.
- **Simulation tick:** One fixed timestep simulation loop owns game time. Display refresh and vertical blank interrupts drive nothing, and presentation interpolates between ticks.
- **Audio:** A native mixer streams decoded banks and open overrides on its own clock, with no refill tied to a display interrupt, no vendored audio microcode and no virtual clock FIFO.
- Exit gate: zero display interrupt, guest thread and audio microcode symbols in the ledger, and a replay yields identical state at any display rate, including an unlocked one.

## Phase 5: Move Assets, Storage and Input Off the Bus

- **Assets:** Replace cartridge or disc DMA with a layered pack virtual filesystem (base packs plus mod overrides), with no raw image offsets or runtime byte swapping.
- **Storage:** Save and memory card access goes through a native storage module that reads and writes the authentic formats named above, never through bus or card controller shims.
- **Input:** Controller polling packets and pad RPC wrappers give way to native action based input across gamepad, keyboard and mouse.
- Exit gate: zero bus, DMA, card controller and controller packet symbols in the ledger, and saves still round trip with real hardware images.

## Phase 6: Pure Native Engine

- Delete `shim/` completely, along with guest memory windows, address translation emulation, placeholder reservations and fault handler shims, replaced by typed native structs.
- The build has no console SDK header, no guest address type and no shim include path.
- Unlocks deterministic snapshots for rollback netcode, zero shim browser builds and sandboxed modding.
- Exit gate: the ledger is empty, `shim/` is gone, and only the permanent invariants remain.

## Mapping Phases to Roadmaps

- **Phases 0 and 1 to Port Gate 1:** Recompilation and installers.
- **Phases 2 and 3 to Port Gate 2:** The 1.0 native port, byte exact across regional releases.
- **Phases 3 through 6:** Shim removal, high frame rate overhaul, rollback netcode, browser builds and sandboxed modding, with console saves kept.
- Faster builds through [Build Caching](Build-Caching) help every phase.
