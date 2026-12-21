# Documentation Meta

This page is normative. The key words MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119.

## Folder

- All documentation MUST live in `docs/`. It is the single canonical folder.
- A tracked `wiki/` folder MUST NOT exist.
- The wiki sync workflow MUST publish `docs/` to the wiki. It MUST NOT publish another folder.

## File names

- Every Markdown file in `docs/` MUST have a strict PascalCase name, such as `BuildCaching.md`.
- A name MUST NOT hold a hyphen, an underscore, a space or a run of capitals.
- A digit MUST follow a word, as in `Phase4ShimRemoval.md`.
- `_Sidebar.md` is the only exception.
- A renamed page MUST update every link that points to it.

## Home page

- `Home.md` MUST be a crisp guide breakdown. It MUST list each page with one short line.
- `Home.md` MUST NOT have a heading named Scope or Rules.
- When `map_link` is set in `cakeunbake.toml`, `Home.md` MUST link to it with the text `ROM Map`.
- `_Sidebar.md` MUST link every page.

## Wording

- A normative page MUST use MUST, MUST NOT, SHOULD and MAY in capitals.
- A sentence MUST NOT pass 25 words. A paragraph MUST NOT pass 120 words.
- A sentence SHOULD be imperative and technical.
- A page MUST NOT use filler words, marketing hype, shouting or rhetorical questions.
- A page MUST NOT hedge. Write the rule, not a guess.

## Maintenance

- A change to a rule MUST change its page in the same commit.
- An author SHOULD run `cakeunbake check` before each push.
- An author MAY add diagrams under `docs/diagrams/`.
