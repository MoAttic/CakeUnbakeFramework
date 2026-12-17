# Zero Rejiggle Organic Headers

Naive decompilations fail at opposite extremes: pasting private padded structs and `extern` declarations into every `.c` file destroys shared types, while building one monolithic `game.h` up front triggers merge conflicts and cascading rejiggling across hundreds of files whenever a field is discovered.

CakeUnbakeFramework grows clean headers organically from commit 1 with zero rejiggling using four mechanical invariants.

## 1. One Canonical Home per Binary Struct

- Rule `style.local-pad-struct` bans inline `struct` definitions containing `pad`, `gap`, or `unk` byte arrays inside `.c` and `.cpp` files. Genuinely complete small file private helper structs with zero padding arrays stay allowed.
- Rule `header.duplicate-type` bans defining the same `struct`, `union`, `enum`, or `typedef` name in more than one header under `include/`.
- Every partial binary layout therefore crystallizes in exactly one shared header under `include/`.

## 2. Forbidden Padding Access (The Zero Rejiggle Guarantee)

- Rule `style.pad-access` bans reading, writing, or taking the address of `.pad*`, `->pad*`, `.gap*`, or `->gap*` fields in `.c` and `.cpp` files.
- Because zero source files ever reference a padding field by name, splitting `u8 pad_001C[0x144];` into `u8 pad_001C[0x24]; f32 speed; u8 pad_0044[0x11C];` keeps every existing field at its exact byte offset and breaks **zero** previously matched callers.

## 3. One to One Owning Headers and Forward Declarations

- Rule `header.owner-include` requires every `.c` or `.cpp` file defining non static functions to `#include` its owning header, letting the C compiler enforce prototype and definition parity automatically.
- Rule `header.unit-extern` bans `extern` declarations inside `.c` files so callers include the defining unit's header instead of duplicating prototypes.
- Headers forward declare pointer types (`struct Enemy;`) instead of including full struct definitions, preventing circular include cascades and isolating unrelated units from struct growth.

## 4. Touched Code Ratchet

- Running `cakeunbake lint --diff <base>` enforces all four invariants unconditionally on every new or edited file while legacy budgets burn down gradually, requiring zero big bang rewrites.
