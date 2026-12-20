from __future__ import annotations

from pathlib import Path

from cakeunbake.cli import main
from cakeunbake.guard.cache import CI_FILE, CMAKE_FILE, ObjectCache, check, object_key, write_template


def test_template_passes_its_own_check(tmp_path: Path) -> None:
    written = write_template(tmp_path)
    assert {p.relative_to(tmp_path).as_posix() for p in written} == {CMAKE_FILE, CI_FILE}
    assert check(tmp_path) == []
    assert write_template(tmp_path) == []


def test_empty_tree_breaks_every_rule(tmp_path: Path) -> None:
    (tmp_path / "CMakeLists.txt").write_text("project(x)\n")
    rules = {f.rule for f in check(tmp_path)}
    assert rules == {"cache.thinlto", "cache.third-party-lto", "cache.offline", "cache.objects", "cache.ci"}


def test_fetch_without_pch_off_is_flagged(tmp_path: Path) -> None:
    write_template(tmp_path)
    (tmp_path / "CMakeLists.txt").write_text("FetchContent_MakeAvailable(SDL3)\n")
    assert [f.rule for f in check(tmp_path)] == ["cache.pch"]
    (tmp_path / "CMakeLists.txt").write_text(
        "set(CMAKE_DISABLE_PRECOMPILE_HEADERS ON)\n"
        "FetchContent_MakeAvailable(SDL3)\n"
        "unset(CMAKE_DISABLE_PRECOMPILE_HEADERS)\n"
    )
    assert check(tmp_path) == []


def test_git_describe_revision_is_flagged(tmp_path: Path) -> None:
    write_template(tmp_path)
    (tmp_path / "CMakeLists.txt").write_text("execute_process(COMMAND git describe --tags)\n")
    assert [f.rule for f in check(tmp_path)] == ["cache.revision"]


def test_dropped_policy_and_serial_ctest(tmp_path: Path) -> None:
    write_template(tmp_path)
    cmake = tmp_path / CMAKE_FILE
    cmake.write_text(cmake.read_text().replace("cache_size_bytes=2g", "cache_size_bytes=1g"))
    ci = tmp_path / CI_FILE
    ci.write_text(ci.read_text().replace("--parallel", "-j1"))
    assert sorted(f.rule for f in check(tmp_path)) == ["cache.ci", "cache.thinlto"]


def test_object_key_follows_compiler_flags_and_source() -> None:
    base = object_key("clang 18", ["-O2"], b"int a;")
    assert base == object_key("clang 18", ["-O2"], b"int a;")
    assert (
        len(
            {
                base,
                object_key("clang 19", ["-O2"], b"int a;"),
                object_key("clang 18", ["-O3"], b"int a;"),
                object_key("clang 18", ["-O2"], b"int b;"),
            }
        )
        == 4
    )


def test_object_cache_round_trip(tmp_path: Path) -> None:
    cache = ObjectCache(tmp_path / "shared")
    built = tmp_path / "a.o"
    built.write_bytes(b"obj")
    key = object_key("cc", [], b"src")
    assert not cache.get(key, tmp_path / "out" / "a.o")
    cache.put(key, built)
    assert cache.get(key, tmp_path / "out" / "a.o")
    assert (tmp_path / "out" / "a.o").read_bytes() == b"obj"


def test_cli_template_then_check(tmp_path: Path, capsys: object) -> None:
    assert main(["--project", str(tmp_path), "cache", "check"]) == 1
    assert main(["--project", str(tmp_path), "cache", "template"]) == 0
    assert main(["--project", str(tmp_path), "cache", "check"]) == 0
