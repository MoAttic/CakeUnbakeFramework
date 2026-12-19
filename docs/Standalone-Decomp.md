# Standalone Decomp Boundary

A decomp repository stands completely on its own. It has zero hard dependency on CakeUnbakeFramework.

## What this means

- Someone can pull only the decomp repository and its compiler toolchain, then build and work. Nothing else is needed to compile, test or run it.
- No decomp build step, script, header or source file imports, calls or requires CakeUnbakeFramework.
- The docblocks, the generated spec pages and the lint budgets are plain files in the decomp. They read the same with or without the framework installed.

## What CakeUnbakeFramework is for

- Producing the decomp: dig, map, recreate and prove, as the [Phases](Phases) describe.
- Providing CI for the decomp.
- Enforcing the guardrails, such as `cakeunbake lint` and the touched function ratchet.
- Generating code specs and Wiki pages with `cakeunbake spec`, see [Javadoc Style](Javadoc-Style).

It is never a build time requirement of the decomp itself. Remove the framework and the decomp still builds.
