# Build Caching

Every worktree and CI run should be warm. `cakeunbake cache template` writes `cmake/BuildCache.cmake` and `tools/ci/cache.sh`. `cakeunbake cache check` fails when a tree breaks any of the five rules below (rule ids start with `cache.`). The code lives in `src/cakeunbake/guard/cache.py`.

## 1. ThinLTO cache, capped jobs, no LTO on heavy deps

- **cache.thinlto:** ld.lld gets `--thinlto-cache-dir` and `--thinlto-cache-policy=cache_size_bytes=2g`. `CUF_THINLTO_CACHE_DIR` overrides the directory so worktrees can share one cache.
- ThinLTO backend jobs are capped with `--thinlto-jobs=JOBS`, so a link never outruns the CI job count.
- **cache.third-party-lto:** Heavy third party static deps such as SDL3 build with `-fno-lto`. ccache then shares their native objects with non LTO builds, and a unit test binary never runs codegen over roughly 275 third party bitcode units.

## 2. No precompiled headers or git describe for deps

- **cache.pch:** Wrap every `FetchContent_MakeAvailable` in `set(CMAKE_DISABLE_PRECOMPILE_HEADERS ON)` and `unset(CMAKE_DISABLE_PRECOMPILE_HEADERS)`. A precompiled header cannot be cached by ccache, so each fresh tree would rebuild the dep. The template macro `cuf_fetch_third_party` does this.
- **cache.revision:** Set the dep version revision from its release tag with `cuf_revision_from_tag`. A `git describe` answer differs between worktrees and changes the hash of every unit that reads the revision header.

## 3. Shared offline pinned deps

- **cache.offline:** `FETCHCONTENT_FULLY_DISCONNECTED` is ON. Dependency sources come from one pinned directory (`CUF_DEPS_DIR`) shared by every worktree, so a configure never touches the network.

## 4. Shared content hashed object cache

- **cache.objects:** Compiled decomp objects live in one shared directory (`CUF_OBJECT_CACHE`). `object_key` hashes the compiler identity, the flags and the source hash, and `ObjectCache` stores one object per key with an atomic rename. A key never holds a path, so every worktree hits the same entry.

## 5. Incremental ABI scan and parallel tests

- **cache.ci:** The ABI scan runs only on units that changed since a base commit, and runs in full for a release or nightly run. `ctest --parallel $JOBS` runs the unit tests across all jobs.

See [Phases](Phases) for where caching fits the phase gates.
