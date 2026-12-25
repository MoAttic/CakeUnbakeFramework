# Vertical Phases and Port Gates

CakeUnbakeFramework enforces seven vertical phases (0 through 6) from binary extraction to a pure native engine. A phase closes only after every earlier phase passes.

Documentation is a **continuous track from Phase 0 through every phase** under `docs/` (plain Markdown plus D2 diagrams mirrored one way to GitHub Wiki). Shim removal leans on that recorded quirk and subsystem documentation. Builds stay warm through [Build Caching](BuildCaching).

## Clean Code Milestones

Every port reaches all of these before Phase 3 shim removal. Phases 0 through 3 record the evidence (where each generator, timer, projection matrix, and level loader lives), and Phases 3 through 6 land the code.

- **Seedable random seam:** One deterministic, seedable module owns every draw of the game random generator, so automated tests pin a seed and replay a problem spot exactly.
- **One timing module:** One CakeUnbakeFramework module owns frame rate caps, pacing, sleeps, menu periods, and decoupled frame rate unlock for menus and gameplay, with a fake clock for tests.
- **Interpolation and Hor plus widescreen unlock:** Presentation interpolates camera and transform poses between fixed simulation ticks so display rate runs free of tick rate, while projection widens horizontally with output aspect (Hor plus) and custom FOV without stretching 4:3, keeping vertical view fixed and HUD/menus in a 4:3 safe area.
- **Stabilized FPS:** A rational tick clock, smooth audio pacing, and pose interpolation, with checked in frame time floors that fail on any hitch.
- **Stable first light (active priority in every port):** Comes strictly after Hor plus widescreen unlock and stabilized FPS. The checked in floors prove hitch free startup and steady gameplay.
- **In game console and deterministic dynamic loader (near 75% decomp):** Add a Source style in game console mode paired with a deterministic dynamic level and mode loader tied into standardized demo replay code, designed cleanly for eventual in game console plugin support.

## Phase 0: Dig and Evidence

- Extract headers, strings, symbols, debug records, and coding scheme proposals from every supported release binary.
- **Docs (started here):** Record binary layout, compiler and toolchain provenance, segment map, and initial D2 architecture overview under `docs/`.
- **100% blob mapping:** `versions/<v>/blobs.tsv` lists the image as contiguous named spans by file offset (`name`, `start`, `end`, `kind`). Every byte sits in exactly one span: no gap, no overlap, no unnamed span. Put back together, the spans hash to the hash of record. `cakeunbake blobs --write` starts the table from the regions of the dump, and `cakeunbake blobs` checks it.
- External media and asset blobs (kinds `asset` and `media`) stay Phase 0 spans until Phase 3 decodes them. They are never program data.
- Decoded blobs are measured: `build/<v>/blobs-decoded.json` lists `{start, end, name, kind, exact}` objects by file offset. The report clamps each span to the image past the header, cuts away code and data bytes, lets exact spans win overlaps, and counts what is left as exact or estimated blob bytes (together never more than the blob total). A missing file stops a declared tree ([rules](N64Build)), else none are decoded.
- A verify receipt must carry a match verdict. With a blob table it must say the rebuild matches.
- Exit gate: every declared version has dig tables 1 and 2 generated, and every version that keeps a blob table maps 100% of its bytes and hashes back.

## Phase 1: Map and 100% Compilable Baseline

- Map every code and data unit across every version with zero unmapped bytes.
- Track program data units (`data`, `rodata`, `sdata`, `bss`) next to the code units: none unmapped, every data symbol in a mapped unit, and with a blob table every data byte of the loaded regions covered by a data unit. Asset and media spans are cut out of that total.
- Compile C or C++ source (fuzzy or exact) for every function until **100% of functions and 100% of code bytes** build cleanly.
- Touched code ratchet (`cakeunbake lint --diff`) activates from the first commit: legacy repo budgets burn down gradually, while newly edited functions introduce zero new smells.
- **Docs (iterated):** Document module boundaries, memory map, call flows, and early console/ABI quirks uncovered while bringing Recomp online.
- **Port Gate 1 (Recomp Unlocked):** A static recompilation or native port repository may legally begin **only** after Phase 1 reaches 100% functions and 100% code bytes (fuzzy or exact). Earlier starts are refused.
- **First light:** Right after Port Gate 1, an authentic copy boots over the hardware shim, renders the initial visible picture, and takes basic input. It is not Stable first light.

## Phase 2: Source Recreation (Original Source Fidelity)

- Burn down legacy debt until the codebase reads like recreated original source code rather than decompiler output.
- Zero raw address filenames (`code_800*.c`, `data_800*.c`, `sub_*.c`) via `naming.raw-file`.
- Zero address placeholders (`func_`, `D_`, `unk`, `sub_`, `LAB_`, `code_`).
- Zero decompiler temporaries (`spXX`, `temp_*`, `var_*`, `arg0`, `phi_*`) via `style.decompiler-temp`.
- Zero raw pointer offset casts (`*(T*)((u8*)p + 0x...)`) via `cheat.pointer-offset`.
- Zero unit `extern` declarations, zero inline padded struct stubs in `.c` files, zero `->pad` or `.pad` accesses, and canonical 1 to 1 owning headers. See [Organic Headers](OrganicHeaders).
- Zero View structs and View type references via `structure.view-struct`, zero header pad structs via `structure.header-pad-struct`, and zero generic placeholder fields (`value0`, `field_0x10`) via `naming.placeholder-field`. These three take a budget so a legacy tree ratchets them down. See [Guardrails](Guardrails).
- **Docs (iterated):** Document canonical structs, state machines, and subsystem contracts as headers crystallize organically.
- Exit gate: zero pending recipe steps and zero lint findings with zero budget exemptions.

## Phase 3: 100% Byte Exact Proof and Zero Cheats

- Exact means byte exact and clean: a byte exact function whose body or named repo struct is dirty counts fuzzy in the report, with no extra progress bar.
- Achieve 100% byte exact functions (zero fuzzy, zero `INCLUDE_ASM`, zero `NON_MATCHING`, zero `FAKEMATCH`, zero per function assembly normalizers).
- Achieve 100% matched initialized data and 100% decoded asset blobs.
- Prove every version rebuilds byte for byte through a real linker script to its hash of record.
- **Docs (iterated):** Lock down asset and blob binary formats, data tables, fixed point math, frame timing, and subtle console hardware quirks proven by byte exact matching across regional editions.
- **Port Gate 2 (Exact Native Port Cutover):** Cut the port repository over from fuzzy or recomp code to the 100% recreated, exact verified C source.

## Phase 3 Shim Removal: Graphics

- Starts at Port Gate 2. Delete the console graphics shims through a native renderer, native UI, editable asset packs and restartable scene decoders.
- Exit gate: zero graphics shim symbols and matching golden frames.

## Phase 4: OS, Tick and Audio Off Display Interrupts

- Move the OS, scheduler, simulation tick and audio off display interrupt timing onto a deterministic native loop and mixer.

## Phase 5: Assets, Storage and Input Off the Bus

- Move assets, storage and input off the console bus and controller shims. Authentic console saves stay readable and writable.

## Phase 6: Pure Native Engine

- Delete `shim/` completely. Only the permanent invariants (console save interoperability, installer kit, replay harnesses) remain.

**Capture rule (every phase):** Keep screenshot and video capture machinery out of game code and port binaries. Visual capture runs externally from the host Wayland testbench, with zero X11 and zero in game capture code.

See [Phase 4 Shim Removal](Phase4ShimRemoval) for the full contract of Phases 3 through 6, [Native UI and GFX](NativeUiGfx) for the drawing, parity and RNG rules and [Phase Shim Removal Diagram](diagrams/phase4-waves.d2) for the roadmap.
