# Vertical Phases and Port Gates

CakeUnbakeFramework enforces five vertical phases from binary extraction to zero shim modern overhaul. A phase closes only after every earlier phase passes.

## Phase 0: Dig and Evidence

- Extract headers, strings, symbols, debug records, and coding scheme proposals from every supported release binary.
- Exit gate: every declared version has dig tables 1 and 2 generated.

## Phase 1: Map and 100% Compilable Baseline

- Map every code and data unit across every version with zero unmapped bytes.
- Compile C or C++ source (fuzzy or exact) for every function until **100% of functions and 100% of code bytes** build cleanly.
- Touched code ratchet (`cakeunbake lint --diff`) activates from the first commit: legacy repo budgets burn down gradually, while newly edited functions introduce zero new smells.
- **Port Gate 1 (Recomp Unlocked):** A static recompilation or native port repository may legally begin **only** after Phase 1 reaches 100% functions and 100% code bytes (fuzzy or exact). Earlier starts are refused.

## Phase 2: Source Recreation (Original Source Fidelity)

- Burn down legacy debt until the codebase reads like recreated original source code rather than decompiler output.
- Zero raw address filenames (`code_800*.c`, `data_800*.c`, `sub_*.c`) via `naming.raw-file`.
- Zero address placeholders (`func_`, `D_`, `unk`, `sub_`, `LAB_`, `code_`).
- Zero decompiler temporaries (`spXX`, `temp_*`, `var_*`, `arg0`, `phi_*`) via `style.decompiler-temp`.
- Zero raw pointer offset casts (`*(T*)((u8*)p + 0x...)`) via `cheat.pointer-offset`.
- Zero unit `extern` declarations, zero inline padded struct stubs in `.c` files, zero `->pad` or `.pad` accesses, and canonical 1 to 1 owning headers. See [Organic Headers](Organic-Headers).
- Exit gate: zero pending recipe steps and zero lint findings with zero budget exemptions.

## Phase 3: 100% Byte Exact Proof and Zero Cheats

- Achieve 100% byte exact functions (zero fuzzy, zero `INCLUDE_ASM`, zero `NON_MATCHING`, zero `FAKEMATCH`, zero per function assembly normalizers).
- Achieve 100% matched initialized data and 100% decoded asset blobs.
- Prove every version rebuilds byte for byte through a real linker script to its hash of record.
- **Port Gate 2 (Exact Native Port Cutover):** Cut the port repository over from fuzzy or recomp code to the 100% recreated, exact verified C source.

## Phase 4: Shim Removal and Full Modern Overhaul

- Delete the console hardware shim completely once the exact native port is proven.
- Replace console era rendering, audio, memory, and asset pipelines with clean native cross platform architecture across desktop, mobile, and WebAssembly.
- Document engine subsystems, file formats, and overhaul architecture as plain Markdown and D2 diagrams under `docs/` in git (mirrored one way to GitHub Wiki on `main` pushes).
