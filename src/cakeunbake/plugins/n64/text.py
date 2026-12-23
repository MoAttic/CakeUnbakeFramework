"""Passes over the compiler's assembly text: HI/LO hazard nops, data alignment and per function sections."""

from __future__ import annotations

import re

HILO_READERS = ("mult", "multu", "dmult", "dmultu", "div", "divu", "ddiv", "ddivu", "mthi", "mtlo")
UNALIGNED = {"word": ".4byte", "half": ".2byte", "short": ".2byte"}
GROUP = r"(?:ro|r|s)?data"  # the data, read-only data and small data sections
LOOSE_DATA = re.compile(GROUP + r"\Z")
SPELLED = re.compile(r"^r(?=data\Z)")  # the one spelling of the read-only section the compare uses


def hilo_hazard(text: str) -> str:
    """Put two nops where the compiler placed an mfhi or mflo right before a mult, div, mthi or mtlo.

    The R4000 reads HI and LO late: an mfhi or mflo needs two instructions before the next mult, div, mthi or mtlo.
    The assembler that made the images wrote two nops where the compiler placed the two back to back (it lays the gap
    itself only when one instruction is already between), so here they stay adjacent. The nops go only into
    `.set reorder` text, where the assembler owns the slots.
    """
    out: list[str] = []
    last: int | None = None
    reorder = True
    for line in text.splitlines(keepends=True):
        code = line.split("#", 1)[0].strip()
        if code.startswith(".set"):
            if re.match(r"\.set\s+noreorder\b", code):
                reorder = False
            elif re.match(r"\.set\s+reorder\b", code):
                reorder = True
        elif code and not code.startswith(".") and not re.match(r"[\w.\x24]+:", code):
            word = code.split(None, 1)[0]
            if word in HILO_READERS and reorder and last == 0 and (len(code.split(",")) < 3 or word.startswith("m")):
                out.append("\tnop\n\tnop\n")
            last = 0 if word in ("mfhi", "mflo") else (None if last is None else last + 1)
        out.append(line)
    return "".join(out)


def _unalign(line: str) -> str:
    """A word or half directive spelled as unaligned data."""
    found = re.match(r"^(\s*)\.(word|half|short)\b", line)
    return line if not found else found.group(1) + UNALIGNED[found.group(2)] + line[found.end() :]


def strip_align(text: str, start: int, sections: list[str]) -> str:
    """Drop the alignment a start that is off an 8 byte boundary cannot meet from the data sections of the assembly.

    The assembler pads from the section start, so it would pad where the image, aligned by address, did not. Off a
    word boundary the image packs the data at the byte: all alignment goes and words and halves are spelled as
    unaligned data. `sections` limits that to the named sections: the others start on an 8 byte boundary and keep
    their alignment.
    """
    only = {SPELLED.sub("ro", n) for n in sections if n}
    out: list[str] = []
    section = "text"
    for line in text.splitlines(keepends=True):
        found = re.match(r"\s*\.section\s+\.?(\w+)", line) or re.match(r"\s*\.(text|" + GROUP + r"|bss)\b", line)
        if found:
            section = found.group(1)
        elif LOOSE_DATA.match(section) and (not only or SPELLED.sub("ro", section) in only):
            asked = re.match(r"\s*\.(p2)?align\b\s*(\d*)", line)
            if asked and (start % 4 or (asked.group(2) and start % (1 << int(asked.group(2))))):
                continue
            if start % 4:
                line = _unalign(line)
        out.append(line)
    return "".join(out)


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
PLAIN = {
    "globl",
    "global",
    "type",
    "size",
    "set",
    "weak",
    "local",
    "ent",
    "end",
    "frame",
    "mask",
    "fmask",
    "file",
    "ident",
}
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


def _split_globals(source: list[str]) -> list[str]:
    """Give source globals their own blocks, carrying their leading alignment with them."""
    result: list[str] = []
    i = 0
    while i < len(source):
        if not BLOCK_START.match(source[i]):
            result.append(source[i])
            i += 1
            continue
        end = _next_block(source, i)
        start = i + 1
        kind: str | None = None
        chunks: list[tuple[str | None, list[str]]] = []
        for j in range(start, end):
            if not LABEL_ANY.match(source[j]):
                continue
            source_label = LABEL.match(source[j])
            # Compiler labels stay together as a function pool. A source label always opens a new section, even when
            # the compiler emitted no section directive.
            new_kind = "global" if source_label else "pool"
            if kind is not None and (source_label or kind != new_kind):
                boundary = j
                while boundary > start and re.match(
                    r"^\s*(?:$|#|\.(?:align|p2align|balign|globl|global|type)\b)", source[boundary - 1]
                ):
                    boundary -= 1
                chunks.append((kind, source[start:boundary]))
                start = boundary
            kind = new_kind
        chunks.append((kind, source[start:end]))
        for chunk_kind, chunk in chunks:
            if re.match(r"^\s*(?:\.section\s+)?\.data\s*\Z", source[i]):
                result.append(".section .data")
            elif chunk_kind == "global":
                result.append(".section .rdata")
            else:
                result.append(source[i])
            result.extend(chunk)
        i = end
    return result


def _function_section(name: str) -> str:
    return ".section\t.text." + name + ',"ax",@progbits'


def fsplit(text: str, phase: dict[str, int]) -> str:
    """Give each function a section of its own and tag each read-only block with the function it belongs to.

    A compiler run with its function-sections flag gives each function a section, but its assembler front rewrites
    the assembly and puts every function back in `.text`, every string, jump table and float pool in one `.rdata`.
    This puts each function in its own text section again and tags each read-only block with the function it belongs
    to: a block inside the function (jump table, float pool) is that function's. Each source global opens its own
    section; compiler labels remain in their function's literal pool, so the link script lays every item at its
    image address.

    A block the image holds at 4 mod 8 (`phase`, from `key:phase` arguments) was laid in the original single `.rdata`
    by address, but the object's section starts on an 8: an `.align 3` inside it pads against the section start and
    would miss the pad word the image has. The pass spells that pad out against the block's address instead.
    """
    phase = dict(phase)
    lines = text.replace("\r", "").split("\n")
    names = [m.group(1) for m in map(CODE.match, lines) if m]
    funcs = set(names)
    owner = _owners(lines, funcs)
    lines = _split_globals(lines)
    out: list[str] = []
    current: str | None = None
    opened: set[str | None] = set()
    previous: dict[str, str | None] = {}  # last data block in each input section; unnamed pools continue its phase
    block: str | None = None  # the phased block being written
    used: dict[str | None, int | None] = {}  # the bytes of each written so far (None: not known)
    for i, line in enumerate(lines):
        if re.match(r"\s*\.(section|data|text)\b", line):
            block = None
        elif used.get(block) is not None:
            asked = re.match(r"\s*\.(p2align|align|balign)\s+(\d+)", line)
            if asked:
                width = int(asked.group(2)) if asked.group(1) == "balign" else 1 << int(asked.group(2))
                held = used[block] or 0
                if width > 4 and not held:
                    # the link script aligns the first item; later pools follow its end
                    phase[block or ""] = 0
                else:
                    pad = -(phase.get(block or "", 0) + held) % width
                    used[block] = held + pad
                    if width > 4:  # a word alignment holds on any section start; only a wider one can mispad
                        # the assembler moves a label written just before `.align` to the aligned place: so does this
                        before: list[str] = []
                        while out and re.fullmatch(r"\s*[.\w$]+:\s*", out[-1]):
                            before.insert(0, out.pop())
                        out += ([f"\t.space {pad}"] if pad else []) + before
                        continue
            else:
                size = _size_of(line)
                held_now = used[block]
                used[block] = None if size is None or held_now is None else held_now + size
        found = CODE.match(line)
        reopened = REOPEN.match(line)
        if found:
            current = found.group(1)
            anchor = "literals_" + current
            if anchor in phase and anchor not in used:
                used[anchor] = 0
                for prefix in ("r", "ro"):
                    previous[prefix + "data"] = anchor
            out.append(_function_section(current))
        elif reopened and reopened.group(1) in funcs:
            current = reopened.group(1)
            out.append(_function_section(current))
        elif line.strip() == ".text":
            out.append(_function_section(current) if current else line)
        elif BLOCK_START.match(line):
            spelled = BLOCK_BASE.search(line)
            base = spelled.group(1) if spelled else "data"
            end = _next_block(lines, i)
            label = next((m.group(1) for m in map(LABEL.match, lines[i + 1 : end]) if m), None)
            # a block is named as the image names it: its first source label, else the pool of the function it sits
            # in (strings before the first function: that one's)
            user = next(
                (owner[m.group(1)] for m in map(LABEL_ANY.match, lines[i + 1 : end]) if m and m.group(1) in owner), None
            )
            key = label or ("literals_" + (user or current or names[0]) if names else None)
            if key:
                flags = "aw" if base == "data" else "a"
                out.append(".section\t." + base + "." + key + ',"' + flags + '",@progbits')
            else:
                out.append(line)
            # `SUBALIGN(1)` drops the section's alignment: a block whose first item is aligned to 8 says so to the
            # link script. A `.align 3` further in (a double after a float) pads inside the block, never moves its
            # start, and the compiler writes a pool in several pieces: only the piece that opens the block holds
            # its first item
            if key and key not in opened and _first_align(lines[i + 1 : end]) >= 3:
                out.append(f"\t.weak __align8_{key}\n\t.set __align8_{key}, 0")
            opened.add(key)
            prior = previous.get(base)
            if key and key not in phase and prior in phase and used.get(prior) is not None:
                phase[key] = (phase[prior or ""] + (used[prior] or 0)) % 8
            previous[base] = key
            if key in phase:
                block = key
                used.setdefault(key, 0)
        else:
            out.append(line)
    return "\n".join(out)
