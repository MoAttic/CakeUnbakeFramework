"""Phase 2: declarative recipes that give the tree its original names, files, modules and types.

A recipe is a TOML file of ordered steps under `recipes/`. Each step is one of:

- name: a symbol takes its original name in every version's map and in every source token;
- type: a type name changes in every source token;
- move: a unit takes its original path (folder, file name and case) in every map, with its source and header;
- split: a unit ends at an address and a new unit takes the rest (a module boundary);
- struct: a header holds a struct definition with the recovered fields.

A step is applied once. `status` reads each one as applied or pending from the tree itself, so a recipe stays
true when the tree moves on. `renameproof` applies the pending steps only when every version rebuilds to the same
bytes and the same exact functions after them, and puts every touched file back otherwise.
"""
