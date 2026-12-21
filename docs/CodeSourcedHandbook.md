# Code Sourced Handbook

This page is normative. The key words MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119.
The handbook of a repository is generated from the docblocks of its real C and C++ code.

## Tags

- `@module text` MAY sit in any `/** */` block of a unit. It names what the unit is for. That block documents no symbol.
- `@behavior text` MUST sit on every public function and every public struct. It states what the symbol does.
- `@invariant text` MAY state what always holds around a symbol.
- `@bug text` MUST mark a bug of the original game.
- `@hazard text` MUST mark a pointer or memory hazard.
- A function, struct, union or enum MAY carry any of the tags above beside `@param`, `@return` and `@note`.

A public function is any non static function definition. A public struct is a struct or union defined in a header.

## Generated files

- `cakeunbake spec` MUST write one page per module under `docs/Modules/`.
- A module is every unit that shares a folder and a stem, so `actor.h` and `actor.c` give one page.
- Each source folder MUST become one nested layer folder. The leading `src` or `include` folder is dropped.
- A page basename MUST be the PascalCase of the whole path, as in `GameActorAi.md` for `src/game/actor_ai.c`.
- Two units that give one basename MUST fail the run. A path with no PascalCase form MUST fail it too.
- `OriginalBugs.md` MUST list every `@bug` and `PointerHazards.md` MUST list every `@hazard`.
- Each entry MUST link to the module page and the anchor of the symbol.
- The block between the module markers in `Home.md` and `_Sidebar.md` MUST be generated as a nested list.
- A layer MUST list its own modules first and its sub layers after, sorted by name.

## Gates

- `cakeunbake spec --check` MUST fail with a nonzero exit when a generated file is stale, missing or left over.
- `cakeunbake check` MUST run the same parity test, in the spec guard of every decomp and port.
- `cakeunbake check` MUST fail on a public function or struct with no `@behavior` text.
- `cakeunbake check` MUST fail on a repeated basename and on a missing `docs/Meta.md`.
- A generated page MUST NOT be edited by hand. Run `cakeunbake spec` and commit the result.
