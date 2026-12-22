# Meta

This page is normative. The key words MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119.
`docs/Meta.md` is the sole documentation rules file. A repository MUST track it.
Every rule about how documentation is written, named, generated or kept MUST live on this page and on no other.
`cakeunbake check` MUST fail rule `wiki.no-meta-leak` on a page outside `Meta.md` that holds such a rule.

## Folder

- All documentation MUST live in `docs/`. It is the single canonical folder.
- A tracked `wiki/` folder MUST NOT exist.
- The wiki sync workflow MUST publish `docs/` to the wiki. It MUST NOT publish another folder.
- `docs/` MUST track `Home.md`, `_Sidebar.md` and `Meta.md`.
- A repository with code under include or src MUST track `docs/Header/`, `docs/Blobs/`, and mirrored code folders under `docs/` matching the exact folder structure, casing, and nesting (`src/`, `Source/`, `include/`, `Include/`).
- `docs/Artifacts/` holds every svg and json file. A loose svg or json file in the docs root MUST fail `wiki.artifacts`.
- Every mirrored code page under `docs/src/`, `docs/Source/`, `docs/include/`, or `docs/Include/` MUST match a real code file with exact folder nesting and casing. Any mismatch MUST fail `wiki.source-mirror`.
- `docs/Findings/` MAY exist. It is the only folder of human authored discoveries.
- Other subfolders of `docs/` MAY nest to any depth.

## File names

- Every non-mirrored Markdown file in `docs/` MUST have a strict PascalCase name, such as `BuildCaching.md`.
- A non-mirrored name MUST NOT hold a hyphen, an underscore, a space or a run of capitals.
- A digit MUST follow a word, as in `Phase4ShimRemoval.md`.
- `_Sidebar.md` is the only exception among non-mirrored pages.
- A non-mirrored basename MUST be unique across `docs/`.
- Mirrored code pages MUST keep the exact folder nesting and stem casing of their source or header file.
- A renamed page MUST update every link that points to it.

## Generated pages

- `cakeunbake spec` MUST read every unit under the include and src folders, headers and sources alike.
- It MUST skip every folder named `lib`, `sdk` or `Sdk`.
- It MUST pair a header and a source of one stem and subpath onto the mirrored source page.
- Header-only units MUST stay under their own mirrored include folder with exact casing.
- A mirrored code page MUST hold a Data section and a Functions section.
- It MUST write `docs/Header/Header.md` and `docs/Blobs/Blobs.md`.
- A mirrored code page MUST open with a navbar of Prev, Up and Next relative links.
- A mirrored code page MUST close with a Related footer of Uses, Used By and Related Blobs.
- Uses and Used By MUST come from the real include lines. Related Blobs MUST come from the `@blob` tags.
- `@bug` and `@hazard` notes MUST print on the struct or function they mark. No separate index page exists.
- A generated page starts with the generated marker. A person MUST NOT edit it.
- The block between the module markers of `Home.md` and `_Sidebar.md` is generated. The rest is hand written.
- `cakeunbake spec --check` MUST fail with a nonzero exit when a generated file is stale, missing or left over.
- `cakeunbake check` MUST run the same parity test.
- Every public function and struct MUST carry a `@behavior` docblock.

## Findings

- A finding records a notable reverse engineering discovery or a recurring engine defect.
- A finding MUST be written by a person, in a mechanical tone, with facts and no opinion.
- A finding MUST pass the wiki prose rules and the PascalCase name rule.
- A finding MUST NOT hold a documentation rule.
- `cakeunbake spec` MUST keep the hand text and add a navbar block on top and a Related footer block at the bottom.
- The Related footer MUST list the source pages the finding links, the findings that link it, and the Blobs link.

## Home page

- `Home.md` MUST be a crisp guide breakdown. It MUST list each page with one short line.
- `Home.md` MUST NOT have a heading named Scope, Rules or ROM Map.
- When `map_link` is set in `cakeunbake.toml`, `Home.md` MUST show the overview SVG as an inline link to it.
- The link MUST read `[![Overview](Artifacts/overview-<version>.svg)](<map_link>)`. The `<a><img></a>` form is also valid.
- `_Sidebar.md` MUST link every page.

## Wording

- A normative page MUST use MUST, MUST NOT, SHOULD and MAY in capitals.
- A sentence MUST NOT pass 25 words. A paragraph MUST NOT pass 120 words.
- A sentence SHOULD be imperative and technical.
- A page MUST NOT use filler words, marketing hype, shouting or rhetorical questions.
- A page MUST NOT hedge. Write the rule, not a guess.
- A page and a commit message MUST NOT write an internal ruling number.

## Maintenance

- A change to a rule MUST change its page in the same commit.
- An author SHOULD run `cakeunbake check` before each push.
- An author MAY add diagrams under `docs/diagrams/`.
