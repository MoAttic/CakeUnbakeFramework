# Guardrails

This page is normative. The key words MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119.

## Exact and fuzzy grading

Grading has no extra progress bar. A function is exact only when its bytes match and its source is clean. The same detectors that `cakeunbake lint` runs also judge each function in `cakeunbake report`.

- A function that the build calls exact MUST count fuzzy while its body is not clean source.
- A function that the build calls exact MUST count fuzzy while a repo struct it names is not clean source.
- A demoted function MUST keep its fuzzy score, so a byte exact dirty function reads about 100 percent fuzzy.
- Cleaning the source MUST restore the exact count with no other change.

## What makes a function dirty

- A cheat: `cheat.*` rules such as inline assembly, `FAKEMATCH`, raw pointer offsets and byte indexing.
- A machine name such as `uVar1`, `local_20` or `param_1`, and a decompiler temporary such as `temp_*` or `var_*`.
- A `.pad` or `.gap` access, and an inline struct with a `pad`, `gap` or `unk` array.
- A View type: rule `structure.view-struct`.
- A header struct with a `pad`, `gap`, `unk` or `padding` array, or a `sizeof` arithmetic size: rule `structure.header-pad-struct`.
- A generic numbered field such as `value0`, `field_0x10` or `unk4`, and a raw scalar `__builtin_memcpy` type pun: rule `naming.placeholder-field`.

## Budgets

- A cheat rule, `style.machine-name` and `structure.stub-file` MUST NOT take a budget above zero.
- The rules `structure.view-struct`, `structure.header-pad-struct` and `naming.placeholder-field` MAY take a budget in `[guard.budget]`, so a legacy tree ratchets them down.
- A finding under budget MUST still hold phase 2 open. Phase 2 reports each of these rules by name.
- Phase 3 MUST count only the `cheat.` rules as cheats.
