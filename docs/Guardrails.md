# Guardrails

This page is normative. The key words MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119.

## Exact and fuzzy grading

Grading has no extra progress bar. A function is exact only when its bytes match and its source is clean. The same detectors that `cakeunbake lint` runs also judge each function in `cakeunbake report` and `cakeunbake phase`, so both count the same exact functions.

- A function that the build calls exact MUST count fuzzy while its body is not clean source.
- A function that the build calls exact MUST count fuzzy while a repo struct it names is not clean source.
- A demoted function MUST keep its fuzzy score, so a byte exact dirty function reads about 100 percent fuzzy.
- Cleaning the source MUST restore the exact count with no other change.

## What makes a function dirty

- A cheat: `cheat.*` rules such as inline assembly, `FAKEMATCH`, raw pointer offsets and byte indexing.
- A variable pinned to a register, such as `register int x asm("$3")`, in any spelling of the keyword. It counts as `cheat.inline-asm`.
- A use of a macro that expands to inline assembly, by itself or through another macro, in the file or in a header it includes. It counts as `cheat.inline-asm` in the function that uses it.
- A cheat in an `inline` helper of the same file. The compiler puts the helper inside each function that calls it, so each of those is dirty too.
- A machine name such as `uVar1`, `local_20` or `param_1`, and a decompiler temporary such as `temp_*` or `var_*`.
- A `.pad` or `.gap` access, and an inline struct with a `pad`, `gap` or `unk` array.
- A View type: rule `structure.view-struct`.
- A header struct that hides a pad: rule `structure.header-pad-struct`. See [Header pads](#header-pads).
- A generic numbered field such as `value0`, `field_0x10` or `unk4`, and a raw scalar `__builtin_memcpy` type pun: rule `naming.placeholder-field`.

## Header pads

A pad is a field not found yet, whatever name it takes. The rule `structure.header-pad-struct` reads each field of a header struct outside `lib/`.

- An array or scalar MUST NOT be named `pad`, `padding`, `gap`, `unk`, `unknown`, `unused`, `unread`, `reserved`, `dummy`, `spacer` or `filler`. Letter case, a prefix such as `m_`, an offset (`unused_1C`) and a storage word (`reservedWord`) change nothing.
- An array MUST NOT end in a pad word (`slotPadding`) or take a `sizeof` arithmetic size.
- A name that says what the field holds is clean: `reservedCount`, `unreadMessages`, `padIndex`. So is a struct or a typed pointer named `pad`, `gap`, `dummy`, `spacer` or `filler`, such as a controller pad.
- A byte array that no code reads MUST list the functions that touch its bytes, such as a whole struct copy. Write `@readers Player_Save, Player_Load` in the comment on its line or right above it.
- Each listed reader MUST be a function of the tree, and its body MUST name the field or its struct.
- The reader check starts when no unit is unmapped and no `INCLUDE_ASM` is left, since a reader may be assembly until then. It skips a union, a struct no code uses and a struct whose values the source writes out.
- `@readers` MUST NOT excuse a pad name. Rename the field.

## Budgets

- A cheat rule, `style.machine-name` and `structure.stub-file` MUST NOT take a budget above zero.
- The rules `structure.view-struct`, `structure.header-pad-struct` and `naming.placeholder-field` MAY take a budget in `[guard.budget]`, so a legacy tree ratchets them down.
- A finding under budget MUST still hold phase 2 open. Phase 2 reports each of these rules by name.
- Phase 3 MUST count only the `cheat.` rules as cheats.
