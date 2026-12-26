"""Build and test quality for a C or C++ port or library repository.

Rules, each with a finding id:

- quality.warnings: the CMake files turn on `-Wall`, `-Wextra`, `-Wpedantic` and `-Werror`, or `/W4` and `/WX`.
- quality.clang-tidy: a `.clang-tidy` file names its checks and turns every warning into an error.
- quality.sanitizers: `CMakePresets.json` holds an address and an undefined behavior sanitizer preset, and a CI
  workflow runs sanitizer presets.
- quality.test-timeout: every unit test times out within 100 ms. CTest takes the limit in seconds, so `0.1`.
- quality.mocked-io: a unit test source calls no real file, socket, clock, process or window system function.
- quality.c23-header: when CMake declares C23, every `.h` file is pure ISO C23 with no C++ guard.

A tree with no CMake file has nothing to measure, and each rule that needs one reports it missing.
"""

from __future__ import annotations

import re
from pathlib import Path

from cakeunbake.guard.cache import Finding
from cakeunbake.guard.source import strip
from cakeunbake.language import dialect_of, is_c_family, is_header

TIMEOUT_SECONDS = 0.1
WORKFLOW_DIR = ".github/workflows"
UNIT_DIRS = ("tests", "test")

C23_DECLARED = re.compile(r"\b(?:CMAKE_C_STANDARD|C_STANDARD)\s+23\b|-std=(?:c|gnu)23\b")
CXX_GUARD = re.compile(r"__cplusplus|\bnamespace\b|\btemplate\s*<|\bclass\s+\w+\s*[:{]")
EXTERN_C = re.compile(r"extern\s*\"C\"")
CXX_INCLUDE = re.compile(r"^[ \t]*#[ \t]*include[ \t]*<([A-Za-z_]+)>", re.M)
"""A C header always ends in `.h`, so an include in angle brackets with no dot names a C++ header."""
REAL_IO = re.compile(
    r"(?<![\w.>])(?:fopen|freopen|fread|fwrite|open|creat|read|write|socket|connect|bind|listen|accept|send|recv|"
    r"sleep|usleep|nanosleep|clock_gettime|gettimeofday|system|popen|fork|execv?p?e?|getenv|remove|rename|"
    r"opendir|mkdir|stat|SDL_Init|SDL_CreateWindow|SDL_Delay|glfwInit|curl_easy_perform)\s*\("
    r"|\bstd::(?:ifstream|ofstream|fstream|filesystem|this_thread::sleep_for|chrono::(?:system|steady)_clock)\b"
    r"|#\s*include\s*<(?:fstream|filesystem|sys/socket\.h|netinet/in\.h|dirent\.h)>"
)
TIMEOUT_VALUE = re.compile(r"\b(?:TIMEOUT|CTEST_TEST_TIMEOUT|DART_TESTING_TIMEOUT)\s+\"?([0-9]*\.?[0-9]+)\"?")


def _walk(root: Path) -> list[Path]:
    found: list[Path] = []
    for path in sorted(root.rglob("*")):
        parts = path.relative_to(root).parts
        if any((p.startswith(".") and p != ".github") or p.startswith("build") for p in parts[:-1]):
            continue
        if path.is_file():
            found.append(path)
    return found


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def cmake_files(root: Path, files: list[Path]) -> list[Path]:
    return [p for p in files if p.name == "CMakeLists.txt" or p.suffix == ".cmake" or p.name == "CMakePresets.json"]


def warning_findings(cmake: str) -> list[Finding]:
    gcc = all(flag in cmake for flag in ("-Wall", "-Wextra", "-Wpedantic", "-Werror"))
    msvc = "/W4" in cmake and "/WX" in cmake
    if gcc or msvc:
        return []
    missing = [f for f in ("-Wall", "-Wextra", "-Wpedantic", "-Werror") if f not in cmake]
    return [Finding("quality.warnings", "CMakeLists.txt", f"strict warnings are not on, missing {', '.join(missing)}")]


def tidy_findings(root: Path) -> list[Finding]:
    path = root / ".clang-tidy"
    if not path.is_file():
        return [Finding("quality.clang-tidy", ".clang-tidy", "the clang-tidy config is missing")]
    text = _read(path)
    out: list[Finding] = []
    if not re.search(r"^Checks:\s*\S", text, re.M):
        out.append(Finding("quality.clang-tidy", ".clang-tidy", "no Checks are named"))
    if not re.search(r"^WarningsAsErrors:\s*['\"]?\*", text, re.M):
        out.append(Finding("quality.clang-tidy", ".clang-tidy", "WarningsAsErrors must be '*'"))
    return out


def sanitizer_findings(root: Path, files: list[Path]) -> list[Finding]:
    presets = root / "CMakePresets.json"
    out: list[Finding] = []
    text = _read(presets) if presets.is_file() else ""
    if not re.search(r"fsanitize=[^\"\s]*address", text):
        out.append(Finding("quality.sanitizers", "CMakePresets.json", "no address sanitizer preset"))
    if not re.search(r"fsanitize=[^\"\s]*undefined", text):
        out.append(Finding("quality.sanitizers", "CMakePresets.json", "no undefined behavior sanitizer preset"))
    flows = "\n".join(_read(p) for p in files if p.parent == root / WORKFLOW_DIR and p.suffix in (".yml", ".yaml"))
    if not re.search(r"--preset\s+\S*(?:asan|ubsan|sanitiz)\S*|sanitiz|asan", flows, re.I):
        out.append(Finding("quality.sanitizers", WORKFLOW_DIR, "no CI job runs a sanitizer preset"))
    return out


def unit_tests(root: Path, files: list[Path]) -> list[Path]:
    return [
        p
        for p in files
        if is_c_family(p.name) and not is_header(p.name) and p.relative_to(root).parts[0] in UNIT_DIRS
    ]


def timeout_findings(cmake: str, tests: list[Path]) -> list[Finding]:
    if not tests and "add_test" not in cmake:
        return []
    values = [float(v) for v in TIMEOUT_VALUE.findall(cmake)]
    if not values:
        return [Finding("quality.test-timeout", "CMakeLists.txt", "unit tests need a TIMEOUT of 0.1 seconds")]
    return [
        Finding("quality.test-timeout", "CMakeLists.txt", f"a timeout of {v} seconds is over 100 ms")
        for v in values
        if v > TIMEOUT_SECONDS
    ]


def io_findings(root: Path, tests: list[Path]) -> list[Finding]:
    out: list[Finding] = []
    for path in tests:
        code = strip(_read(path))
        for match in REAL_IO.finditer(code):
            line = code.count("\n", 0, match.start()) + 1
            what = match.group(0).strip("( \t")
            out.append(
                Finding(
                    "quality.mocked-io", f"{path.relative_to(root).as_posix()}:{line}", f"{what} is real I/O, mock it"
                )
            )
    return out


def header_findings(root: Path, files: list[Path]) -> list[Finding]:
    out: list[Finding] = []
    for path in files:
        if not is_header(path.name):
            continue
        rel = path.relative_to(root).as_posix()
        dialect = dialect_of(path.name)
        if dialect == "c++":
            out.append(Finding("quality.c23-header", rel, "a C++ header in a tree that declares C23"))
        elif dialect == "c":
            text = _read(path)
            code = strip(text)
            guard = CXX_GUARD.search(code) or EXTERN_C.search(text)
            if guard:
                line = text.count("\n", 0, guard.start()) + 1
                what = guard.group(0)
                out.append(Finding("quality.c23-header", f"{rel}:{line}", f"C++ construct {what!r} in a C23 header"))
            for inc in CXX_INCLUDE.finditer(text):
                line = text.count("\n", 0, inc.start()) + 1
                out.append(Finding("quality.c23-header", f"{rel}:{line}", f"<{inc.group(1)}> is a C++ header"))
    return out


def check(root: Path) -> list[Finding]:
    """Check a port or a library repository against the build and test quality rules.

    @param root the repository folder
    @return one finding per broken rule, empty when every rule holds
    """
    files = _walk(root)
    cmakes = cmake_files(root, files)
    cmake = "\n".join(_read(p) for p in cmakes)
    findings: list[Finding] = []
    if not cmakes:
        findings.append(Finding("quality.warnings", "CMakeLists.txt", "no CMake file to hold the strict warnings"))
    else:
        findings += warning_findings(cmake)
    findings += tidy_findings(root)
    findings += sanitizer_findings(root, files)
    tests = unit_tests(root, files)
    findings += timeout_findings(cmake, tests)
    findings += io_findings(root, tests)
    if C23_DECLARED.search(cmake):
        findings += header_findings(root, files)
    return findings
