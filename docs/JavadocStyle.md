# Javadoc Style

CakeUnbakeFramework documentation is a C docblock standard that supports spec generation for code. Every function definition carries a `/** ... */` docblock with `@param` and `@return` tags, plus `@note` for quirks. Rule `style.javadoc` enforces it.

## What the rule checks

- Every C or C++ function definition outside `lib/` has a `/** ... */` block immediately above it. A plain `/* ... */` or `//` comment does not count, and nothing may sit between the block and the function.
- The block opens with a non empty summary before the first tag. The summary states the intent of the function concisely and never narrates the body line by line. It is one paragraph of at most 4 lines and 400 characters. A longer or multi paragraph summary is flagged.
- `@note` is the standard tag for quirks, retail bugs and behavioral caveats, such as a notorious frag tag bug or a hardware quirk. Write one concise `@note` of at most 600 characters per caveat, and keep that context out of the summary.
- Every named parameter has a matching `@param <name> description`. The forms `@param[in]`, `@param[out]` and `@param[in,out]` are accepted. A `@param` that names no parameter is flagged.
- A function with a non void return type has a non empty `@return` description. `@returns` also counts. A pointer return such as `void *` is a value.
- A parameter list of `(void)` or `()` needs no `@param`, and a `void` function needs no `@return`. Unnamed parameters and `...` need none.
- Prototypes are not definitions and are left alone. Units under `lib/` hold SDK code and are skipped.

## Example

```c
/**
 * Moves the actor toward its goal.
 * @param actor the actor to move
 * @param[in] speed units per frame
 * @return the distance still left
 */
s32 ActorMove(Actor *actor, f32 speed) {
```

## Automated spec generation

`cakeunbake spec [--out DIR] [--source DIR] [--check]` reuses the docblock parser of the rule. With `cakeunbake.toml` it scans the project units. Without one, on a standalone decomp, it scans every `include/` and `src/` folder, or takes `--source DIR`, and skips `lib/`, `sdk/`, `Sdk/` and `src/sdk/`. It pairs each header and source of one stem into one page of the mirrored `Source/` tree, with a Data and a Functions section for each function and struct, its summary, its `@behavior`, `@invariant`, `@bug`, `@hazard`, `@blob`, `@param`, `@return` and `@note` lines. It also writes `Header/Header.md`, `Blobs/Blobs.md` and the marked blocks of `Home.md` and `_Sidebar.md`. `--check` writes nothing and fails when a file is stale. See the Code Sourced Handbook page.

## Budget and ratchet

- `style.javadoc` is a normal lint rule. List it in `[guard.budget]` as `"style.javadoc" = N` to hold legacy debt. Findings within the budget are listed and do not fail, and above it every one is an error. Lower the number toward `0` as functions gain docblocks.
- `cakeunbake lint --diff <ref>` is stricter than the budget. A function that a diff touches, and every new function or file, must have canonical Javadoc now. The count it had before does not excuse it.
