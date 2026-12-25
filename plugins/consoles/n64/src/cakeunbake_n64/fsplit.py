"""The function split pass: a section for each function and each read-only block of the compiler's assembly.

A compiler run with its function-sections flag gives each function a section, but its assembler front rewrites the
assembly and puts every function back in `.text`, every string, jump table and float pool in one `.rdata`. This puts
each function in its own text section again and tags each read-only block with the function it belongs to: a block
inside the function (jump table, float pool) is that function's. Each source global opens its own section; compiler
labels remain in their function's literal pool, so the link script lays every item at its image address.

A block the image holds at 4 mod 8 (its phase, from `key:phase` arguments) was laid in the original single `.rdata`
by address, but the object's section starts on an 8: an `.align 3` inside it pads against the section start and would
miss the pad word the image has. The pass spells that pad out against the block's address instead.
"""

from __future__ import annotations

import re

GROUP = r"(?:ro|r|s)?data"  # the data, read-only data and small data sections
CODE = re.compile(r"^\.section\s+\.([^\s,\"]+),\"ax\"")
REOPEN = re.compile(r"^\.section\s+\.([^\s,\"]+)\Z")
LABEL = re.compile(r"^((?!RODATA_SYM_)[A-Za-z_][A-Za-z_0-9]*):")  # not the compiler front's own pool labels
LABEL_ANY = re.compile(r"^([.A-Za-z_][\w.]*):")
TOKEN = re.compile(r"[.A-Za-z_][\w.]*")
DATA_DIRECTIVE = re.compile(
    r"\s*\.(word|half|short|byte|float|double|dword|quad|ascii|asciz|asciiz|string|space|skip)\b"
)
BLOCK_START = re.compile(r"^\s*(?:\.section\s+\." + GROUP + r"|\.data)\s*\Z")
BLOCK_BASE = re.compile(r"\.((?:ro|r)?data)\s*\Z")
WIDTHS = {
    4: ("word", "4byte", "long", "int", "float"),
    2: ("half", "short", "2byte"),
    1: ("byte",),
    8: ("double", "dword", "quad", "8byte"),
}
SIZED = {name: width for width, names in WIDTHS.items() for name in names}
PLAIN = frozenset(
    ["globl", "global", "type", "size", "set", "weak", "local", "ent", "end", "frame", "mask", "fmask", "file", "ident"]
)
QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')
ESCAPE = re.compile(r"\\(?:[0-7]{1,3}|x[0-9A-Fa-f]+|.)")


def _size_of(line: str) -> int | None:
    """The bytes a line of data takes (0 for none), None when the pass cannot tell."""
    m = re.match(r"\s*\.(\w+)\s*(.*)", line)
    if not m or re.match(r"\s*[.\w$]+:", line):
        return 0
    op, rest = m.groups()
    if op in SIZED:
        return SIZED[op] * len([x for x in rest.split("#")[0].split(",") if x.strip()])
    if op in ("ascii", "asciz", "asciiz", "string"):
        return sum(len(ESCAPE.sub("x", t)) + (op != "ascii") for t in QUOTED.findall(rest))
    if op in ("space", "skip"):
        n = rest.split(",")[0].strip()
        return int(n, 0) if re.fullmatch(r"0[xX][0-9A-Fa-f]+|\d+", n) else None
    return 0 if op in PLAIN else None


def _first_align(block: list[str]) -> int:
    """The `.align` a block's first item is placed by (0 when an item comes before any)."""
    for x in block:
        m = re.match(r"\s*\.(align|p2align|balign)\s+(\d+)", x)
        if m:
            return (int(m.group(2)).bit_length() - 1) if m.group(1) == "balign" else int(m.group(2))
        if DATA_DIRECTIVE.match(x):
            return 0
    return 0


def _next_block(lines: list[str], i: int) -> int:
    for j in range(i + 1, len(lines)):
        if lines[j].startswith(".section") or lines[j].strip() in (".text", ".data"):
            return j
    return len(lines)


def _owners(lines: list[str], funcs: set[str]) -> dict[str, str]:
    """The function a pool belongs to: the first one whose code names a label of it.

    The compiler writes a pool where the previous function ends or where its own code is.
    """
    owner: dict[str, str] = {}
    at: str | None = None
    in_code = False
    for line in lines:
        found = CODE.match(line)
        if not found:
            again = REOPEN.match(line)
            found = again if again and again.group(1) in funcs else None
        if found:
            at, in_code = found.group(1), True
        elif line.strip() == ".text":
            in_code = True
        elif re.match(r"\s*\.(section|data)\b", line):
            in_code = False
        elif in_code and at and not LABEL_ANY.match(line):
            for word in TOKEN.findall(line):
                owner.setdefault(word, at)
    return owner


def _chunks(body: list[str]) -> list[tuple[str | None, list[str]]]:
    """The body of one data block cut before each source global, each piece with its kind.

    Compiler labels stay together as a function pool. A source label always opens a new section, even when the
    compiler emitted no section directive, and carries its leading alignment with it.
    """
    start = 0
    kind: str | None = None
    chunks: list[tuple[str | None, list[str]]] = []
    for j, line in enumerate(body):
        if not LABEL_ANY.match(line):
            continue
        source_label = LABEL.match(line)
        new_kind = "global" if source_label else "pool"
        if kind is not None and (source_label or kind != new_kind):
            boundary = j
            while boundary > start and re.match(
                r"^\s*(?:$|#|\.(?:align|p2align|balign|globl|global|type)\b)", body[boundary - 1]
            ):
                boundary -= 1
            chunks.append((kind, body[start:boundary]))
            start = boundary
        kind = new_kind
    return [*chunks, (kind, body[start:])]


def _split_globals(source: list[str]) -> list[str]:
    """Give source globals their own blocks."""
    result: list[str] = []
    i = 0
    while i < len(source):
        if not BLOCK_START.match(source[i]):
            result.append(source[i])
            i += 1
            continue
        end = _next_block(source, i)
        in_data = re.match(r"^\s*(?:\.section\s+)?\.data\s*\Z", source[i])
        for kind, chunk in _chunks(source[i + 1 : end]):
            if in_data:
                result.append(".section .data")
            else:
                result.append(".section .rdata" if kind == "global" else source[i])
            result.extend(chunk)
        i = end
    return result


def _function_section(name: str) -> str:
    return ".section\t.text." + name + ',"ax",@progbits'


class _Splitter:
    """The state of one split: the current function and the bytes written into each phased block."""

    def __init__(self, text: str, phase: dict[str, int]) -> None:
        lines = text.replace("\r", "").split("\n")
        self.names = [m.group(1) for m in map(CODE.match, lines) if m]
        self.funcs = set(self.names)
        self.owner = _owners(lines, self.funcs)
        self.lines = _split_globals(lines)
        self.phase = dict(phase)
        self.out: list[str] = []
        self.current: str | None = None
        self.block: str | None = None  # the phased block being written
        self.used: dict[str, int | None] = {}  # the bytes of each written so far (None: not known)
        self.opened: set[str | None] = set()
        self.previous: dict[str, str | None] = {}  # last data block of each input section; unnamed pools continue it

    def run(self) -> str:
        for i, line in enumerate(self.lines):
            if re.match(r"\s*\.(section|data|text)\b", line):
                self.block = None
            elif self.block is not None and self._count(self.block, line):
                continue
            self._write(i, line)
        return "\n".join(self.out)

    def _count(self, block: str, line: str) -> bool:
        """Count the bytes of a line of a phased block. True when the line was replaced by its spelled out pad."""
        held = self.used.get(block)
        if held is None:
            return False
        asked = re.match(r"\s*\.(p2align|align|balign)\s+(\d+)", line)
        if not asked:
            size = _size_of(line)
            self.used[block] = None if size is None else held + size
            return False
        width = int(asked.group(2)) if asked.group(1) == "balign" else 1 << int(asked.group(2))
        if width > 4 and not held:
            # the link script aligns the first item; later pools follow its end
            self.phase[block] = 0
            return False
        pad = -(self.phase.get(block, 0) + held) % width
        self.used[block] = held + pad
        if width <= 4:  # a word alignment holds on any section start; only a wider one can mispad
            return False
        # the assembler moves a label written just before `.align` to the aligned place: so does this
        before: list[str] = []
        while self.out and re.fullmatch(r"\s*[.\w$]+:\s*", self.out[-1]):
            before.insert(0, self.out.pop())
        self.out += ([f"\t.space {pad}"] if pad else []) + before
        return True

    def _write(self, i: int, line: str) -> None:
        found = CODE.match(line)
        reopened = REOPEN.match(line)
        if found:
            self._open_function(found.group(1))
        elif reopened and reopened.group(1) in self.funcs:
            self.current = reopened.group(1)
            self.out.append(_function_section(self.current))
        elif line.strip() == ".text":
            self.out.append(_function_section(self.current) if self.current else line)
        elif BLOCK_START.match(line):
            self._open_block(i, line)
        else:
            self.out.append(line)

    def _open_function(self, name: str) -> None:
        self.current = name
        anchor = "literals_" + name
        if anchor in self.phase and anchor not in self.used:
            self.used[anchor] = 0
            self.previous.update(rdata=anchor, rodata=anchor)
        self.out.append(_function_section(name))

    def _block_key(self, body: list[str]) -> str | None:
        """A block is named as the image names it: its first source label, else the pool of the function it sits in
        (strings before the first function: that one's)."""
        label = next((m.group(1) for m in map(LABEL.match, body) if m), None)
        if label or not self.names:
            return label
        user = next(
            (self.owner[m.group(1)] for m in map(LABEL_ANY.match, body) if m and m.group(1) in self.owner), None
        )
        return "literals_" + (user or self.current or self.names[0])

    def _open_block(self, i: int, line: str) -> None:
        spelled = BLOCK_BASE.search(line)
        base = spelled.group(1) if spelled else "data"
        body = self.lines[i + 1 : _next_block(self.lines, i)]
        key = self._block_key(body)
        if key:
            flags = "aw" if base == "data" else "a"
            self.out.append(f'.section\t.{base}.{key},"{flags}",@progbits')
        else:
            self.out.append(line)
        # `SUBALIGN(1)` drops the section's alignment: a block whose first item is aligned to 8 says so to the link
        # script. A `.align 3` further in (a double after a float) pads inside the block, never moves its start, and
        # the compiler writes a pool in several pieces: only the piece that opens the block holds its first item
        if key and key not in self.opened and _first_align(body) >= 3:
            self.out.append(f"\t.weak __align8_{key}\n\t.set __align8_{key}, 0")
        self.opened.add(key)
        self._follow(base, key)

    def _follow(self, base: str, key: str | None) -> None:
        """A block after a phased one continues its phase."""
        prior = self.previous.get(base)
        self.previous[base] = key
        if key is None:
            return
        if key not in self.phase and prior is not None and prior in self.phase:
            written = self.used.get(prior)
            if written is not None:
                self.phase[key] = (self.phase[prior] + written) % 8
        if key in self.phase:
            self.block = key
            self.used.setdefault(key, 0)


def fsplit(text: str, phase: dict[str, int]) -> str:
    """Give each function a section of its own and tag each read-only block with the function it belongs to."""
    return _Splitter(text, phase).run()
