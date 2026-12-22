# Code Sourced Handbook

This page is normative. The key words MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119.
The binary anatomy of a repository is generated from the docblocks of its real C and C++ code.
Where the generated files sit and how they are kept is set by [Meta](Meta).

## Tags

- `@behavior text` MUST sit on every public function and every public struct. It states what the symbol does.
- `@invariant text` MAY state what always holds around a symbol.
- `@bug text` MUST mark a bug of the original game on the struct or function it affects.
- `@hazard text` MUST mark a pointer or memory hazard on the struct or function it affects.
- `@blob text` MAY name the span of the binary that a symbol owns.
- A function, struct, union or enum MAY carry any of the tags above beside `@param`, `@return` and `@note`.
- The `@module` tag is removed. A unit that still carries it MUST fail the run.

A public function is any non static function. A public struct is a struct or union defined in a header.
A prototype with a docblock in a header is a function of its page. A definition of the same signature replaces it.

## Anatomy

The generator reads every unit under the include and src folders, so the docblocks of a public header feed it.
It skips any folder named `lib`, `sdk` or `Sdk`.

- `Header` lists each header with its page and the symbols it declares.
- `Blobs` lists every `@blob` tag with a link to its symbol.
- `Artifacts` holds the overview SVG of a decomp.
- Mirrored code folders match the code tree with exact folder structure, casing and nesting. Paired headers join their source page.
- Each source page has a Data section for structs, unions and enums, and a Functions section.
- A `@bug` or `@hazard` prints right under the signature of the symbol it marks. No separate index lists them.
- `Findings` holds hand written pages. The generator adds their navbar and footer.

## Navigation

- A source page starts with a navbar of Prev, Up and Next links. Up links Home.
- A source page ends with a Related footer of Uses, Used By and Related Blobs.
- Uses and Used By come from the real `#include` lines. Related Blobs come from the `@blob` tags.

## Gates

- `cakeunbake spec --check` MUST fail with a nonzero exit when a generated file is stale, missing or left over.
- `cakeunbake check` MUST run the same parity test, in the spec guard of every decomp and port.
- `cakeunbake check` MUST fail on a public function or struct with no `@behavior` text.
- A generated file MUST NOT be edited by hand. Run `cakeunbake spec` and commit the result.
