"""Rob Northen ProPack, methods 1 and 2: pack raw bytes into the stream the original packer writes, and unpack it.

The header is 18 bytes, big endian: `RNC`, the method, the unpacked size, the packed size, the CRC16 of the unpacked
bytes, the CRC16 of the packed bytes, the leeway byte and the chunk count.

The packer chooses as ProPack does. Both methods parse the same way: at each position take the longest match in the
window, the nearest on a tie and the farthest at the longest length a method allows, and give way to one literal when
the next position has a longer match. A match of two bytes reaches 256 back at most. Inside a run of one byte only the
positions where a token starts, and the last byte of the run, are remembered. A chunk covers at most 0x3000 bytes.
Method 1 codes each chunk with three prefix code tables built from it. Method 2 uses fixed codes.

Flag bits and whole bytes share one stream. A word or byte of bits takes its place where its first bit is written.
"""

from __future__ import annotations

import struct
from collections import deque
from collections.abc import Sequence

HEADER = struct.Struct(">3sBIIHHBB")
CHUNK = 0x3000
WINDOW = {1: 0x8000, 2: 0x1000}  # the widest window of each method, which ProPack uses unless told otherwise
LONGEST = {1: 0x1000, 2: 0xFF}
SHORT_REACH = 0x100  # the farthest a match of two bytes reaches
BUFFER = 0xFFFF  # ProPack holds the window and the bytes ahead of a chunk in one buffer of this size
RAW_LEAST, RAW_MOST = 12, 72  # the sizes of a raw block of method 2, in steps of 4
PAIR_LIMIT = 0xFFFE

# The bits of a method 2 match length from 2 to 8, and of the high part of its distance.
LENGTH_CODES = {2: "110", 3: "1110", 4: "1000", 5: "1010", 6: "10010", 7: "10011", 8: "10110"}
RAW_CODE, LONG_CODE = "10111", "1111"
HIGH_CODES = (
    "0", "110", "1000", "1001", "10101", "10111", "11101", "11111",
    "101000", "101001", "101100", "101101", "111000", "111001", "111100", "111101",
)  # fmt: skip


class RncError(ValueError):
    """Bytes that do not form a stream, or a request the format cannot hold."""


def _crc_table() -> tuple[int, ...]:
    out = []
    for value in range(256):
        for _ in range(8):
            value = value >> 1 ^ (0xA001 if value & 1 else 0)
        out.append(value)
    return tuple(out)


CRC = _crc_table()


def crc16(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc = crc >> 8 ^ CRC[(crc ^ byte) & 0xFF]
    return crc


Token = tuple[int, int, int]  # the literals before a match, then its length and distance
Chunk = tuple[list[Token], int]  # the tokens and the literals after the last of them


class _Parser:
    def __init__(self, data: bytes, method: int, window: int) -> None:
        self.data, self.window, self.longest = data, window, LONGEST[method]
        self.chains: dict[int, deque[int]] = {}
        self.runs: dict[int, int] = {}
        self.end = len(data)  # the end of the buffered bytes

    def _key(self, at: int) -> int:
        return (self.data[at] << 8 | self.data[at + 1] if at + 1 < len(self.data) else self.data[at] << 8) & 0x7FFF

    def _run(self, at: int) -> int:
        data, stop = self.data, at + 1
        while stop < self.end and data[stop] == data[at]:
            stop += 1
        return stop - at

    def find(self, at: int, now: int) -> tuple[int, int]:
        """The length and distance of the match at `at`, seen while the parser stands at `now`. A length of 1 is
        none."""
        data = self.data
        best, far = 1, 0
        chain = self.chains.get(self._key(at))
        if not chain:
            return best, far
        while chain and chain[0] < now - self.window:
            chain.popleft()
        run = self._run(at)
        limit = self.end - at
        first, second = data[at], data[at + 1]
        for source in chain:
            distance = at - source
            if distance > self.window:
                # Looking one byte ahead, the oldest place of the window reads as the byte just before.
                distance -= self.window
            if data[at - distance] != first or data[at - distance + 1] != second:
                continue
            length = self.runs[source]
            if length > distance:
                distance, length = 1, run
            else:
                if length > run:
                    distance, length = distance - length + run, run
                if length == run:
                    while length < limit and data[at + length] == data[at + length - distance]:
                        length += 1
            length = min(length, self.longest)
            if length > best or (length == best and length < self.longest):
                best, far = length, distance
        if best == 2 and far > SHORT_REACH:
            return 1, 0
        return best, far

    def _remember(self, at: int) -> int:
        run = self._run(at)
        if at + 1 < len(self.data):
            self.chains.setdefault(self._key(at), deque()).append(at)
            self.runs[at] = run
        return run

    def take(self, at: int, count: int) -> int:
        """Pass `count` bytes and remember the places a later match may start from."""
        stop = at + count
        while at < stop:
            run = self._remember(at)
            at += 1
            while at < stop and run > 2:
                run -= 1
                at += 1
        return stop

    def chunks(self) -> list[Chunk]:
        size = len(self.data)
        out: list[Chunk] = []
        at = 0
        while at < size:
            self.end = min(size, at + BUFFER - self.window)
            stop = min(self.end, at + CHUNK)
            tokens: list[Token] = []
            literals = 0
            while at < stop - 1 and len(tokens) < PAIR_LIMIT:
                length, distance = self.find(at, at)
                if length >= 2 and stop - at >= 3 and self.find(at + 1, at)[0] > length:
                    length = 1
                if length < 2:
                    self.take(at, 1)
                    at += 1
                    literals += 1
                    continue
                if at + length > stop:
                    if tokens:
                        break
                    length = stop - at
                tokens.append((literals, length, distance))
                at = self.take(at, length)
                literals = 0
            if stop == size and len(tokens) < PAIR_LIMIT:
                literals += size - at
                at = size
            out.append((tokens, literals))
        return out


class _Writer:
    """Bits gathered in words of `width` bits, and whole bytes after the word that is open."""

    def __init__(self, width: int) -> None:
        self.out = bytearray()
        self.width, self.slot, self.used = width, 0, width
        self.read = 0  # the unpacked bytes coded so far
        self.lead = 0  # the most they were ever ahead of the packed bytes

    def bit(self, value: int) -> None:
        if self.used == self.width:
            self.slot, self.used = len(self.out), 0
            self.out += bytes(self.width // 8)
        if value:
            if self.width == 8:
                self.out[self.slot] |= 0x80 >> self.used  # high bit first
            else:
                self.out[self.slot + self.used // 8] |= 1 << (self.used % 8)  # a little endian word, low bit first
        self.used += 1
        if self.used == self.width:
            self.lead = max(self.lead, self.read - len(self.out))

    def code(self, bits: str) -> None:
        for bit in bits:
            self.bit(bit == "1")

    def value(self, value: int, width: int) -> None:
        for shift in range(width):
            self.bit(value >> shift & 1)

    def raw(self, data: bytes) -> None:
        self.out += data
        self.read += len(data)

    def finish(self) -> bytes:
        # The last word of method 1 is cut to one byte when its high byte holds nothing.
        if self.width == 16 and self.used <= 8 and len(self.out) == self.slot + 2:
            del self.out[-1]
        return bytes(self.out)


def _code_lengths(values: Sequence[int]) -> list[int]:
    """The width of the code of each symbol, from how often each is used. A symbol is a value's bit length."""
    counts = [0] * 17
    for value in values:
        counts[value.bit_length()] += 1
    widths = [0] * 17
    members = [[symbol] for symbol in range(17)]
    used = [symbol for symbol, count in enumerate(counts) if count]
    if len(used) == 1:
        widths[used[0]] = 1
    while len(used) > 1:
        low = next_low = 1 << 32
        first = second = -1
        for symbol in used:
            if counts[symbol] < low:
                next_low, second, low, first = low, first, counts[symbol], symbol
            elif counts[symbol] < next_low:
                next_low, second = counts[symbol], symbol
        counts[first] += counts[second]
        members[first] += members[second]
        for symbol in members[first]:
            widths[symbol] += 1
        used.remove(second)
    while widths and not widths[-1]:
        widths.pop()
    if any(width > 15 for width in widths):
        raise RncError("a prefix code is wider than the table can hold")
    return widths


def _codes(widths: Sequence[int]) -> dict[int, str]:
    """The canonical code of each symbol, as the bits in the order they are written."""
    out, code = {}, 0
    for width in range(1, 16):
        for symbol, size in enumerate(widths):
            if size == width:
                if code >= 1 << width:
                    raise RncError("the code widths oversubscribe the table")
                out[symbol] = f"{code:0{width}b}"
                code += 1
        code <<= 1
    return out


def _write1(writer: _Writer, data: bytes, chunks: list[Chunk]) -> None:
    at = 0
    for tokens, tail in chunks:
        runs = [literals for literals, _, _ in tokens] + [tail]
        tables = []
        for values in (runs, [d - 1 for _, _, d in tokens], [n - 2 for _, n, _ in tokens]):
            widths = _code_lengths(values)
            writer.value(len(widths), 5)
            for width in widths:
                writer.value(width, 4)
            tables.append(_codes(widths))
        writer.value(len(runs), 16)

        def number(table: dict[int, str], value: int) -> None:
            symbol = value.bit_length()
            writer.code(table[symbol])
            if symbol > 1:
                writer.value(value - (1 << (symbol - 1)), symbol - 1)

        for index, literals in enumerate(runs):
            number(tables[0], literals)
            writer.raw(data[at : at + literals])
            at += literals
            if index < len(tokens):
                _, length, distance = tokens[index]
                number(tables[1], distance - 1)
                number(tables[2], length - 2)
                at += length
                writer.read += length


def _write2(writer: _Writer, data: bytes, chunks: list[Chunk]) -> None:
    at = 0

    def literals(count: int) -> None:
        nonlocal at
        while count:
            if count >= RAW_LEAST and not count % 4:
                size = min(count, RAW_MOST)
                writer.code(RAW_CODE)
                writer.code(f"{(size - RAW_LEAST) // 4:04b}")
            else:
                size = 1
                writer.bit(0)
            writer.raw(data[at : at + size])
            at += size
            count -= size

    for index, (tokens, tail) in enumerate(chunks):
        for before, length, distance in tokens:
            literals(before)
            high, low = divmod(distance - 1, 0x100)
            if length in LENGTH_CODES:
                writer.code(LENGTH_CODES[length])
            else:
                writer.code(LONG_CODE)
                writer.out.append(length - 8)
            if length > 2:
                writer.code(HIGH_CODES[high])
            writer.out.append(low)
            at += length
            writer.read += length
        literals(tail)
        writer.code(LONG_CODE)
        writer.out.append(0)
        writer.bit(index + 1 < len(chunks))


def pack(data: bytes, *, method: int, window: int) -> bytes:
    """One whole stream of `data`, header included. `window` is how far back a match may reach."""
    if method not in WINDOW:
        raise RncError(f"there is no method {method}")
    if not 0x400 <= window <= WINDOW[method]:
        raise RncError(f"method {method} takes a window of 0x400 to {WINDOW[method]:#x}, not {window:#x}")
    if not data:
        raise RncError("there are no bytes to pack")
    chunks = _Parser(data, method, window).chunks()
    writer = _Writer(16 if method == 1 else 8)
    writer.bit(0)  # not locked
    writer.bit(0)  # no key
    (_write1 if method == 1 else _write2)(writer, data, chunks)
    stream = writer.finish()
    spare = len(data) - len(stream)
    leeway = writer.lead - spare if 0 <= spare < writer.lead else 0
    if method == 2:
        leeway += 2
    head = HEADER.pack(
        b"RNC", method, len(data), len(stream), crc16(data), crc16(stream), leeway & 0xFF, len(chunks) & 0xFF
    )
    return head + stream


class _Reader:
    def __init__(self, data: bytes, width: int) -> None:
        self.data, self.width, self.at, self.word, self.left = data, width, 0, 0, 0

    def raw(self, size: int) -> bytes:
        if self.at + size > len(self.data):
            raise RncError("the stream ends inside a token")
        self.at += size
        return self.data[self.at - size : self.at]

    def bit(self) -> int:
        if not self.left:
            if self.at >= len(self.data):
                raise RncError("the stream ends inside a token")
            size = self.width // 8
            self.word = int.from_bytes(self.data[self.at : self.at + size], "little")
            self.at += size
            self.left = self.width
        self.left -= 1
        if self.width == 8:
            return self.word >> self.left & 1
        return self.word >> (15 - self.left) & 1

    def value(self, width: int) -> int:
        return sum(self.bit() << shift for shift in range(width))

    def symbol(self, table: dict[str, int]) -> int:
        bits = ""
        while bits not in table:
            if len(bits) >= 15:
                raise RncError("no code matches the bits")
            bits += "1" if self.bit() else "0"
        return table[bits]


def _extend(out: bytearray, distance: int, length: int) -> None:
    if not 1 <= distance <= len(out):
        raise RncError(f"a match reaches {distance} bytes back of {len(out)}")
    for _ in range(length):
        out.append(out[-distance])


def _read1(reader: _Reader, size: int) -> bytearray:
    out = bytearray()
    while len(out) < size:
        tables = []
        for _ in range(3):
            widths = [reader.value(4) for _ in range(reader.value(5))]
            tables.append({code: symbol for symbol, code in _codes(widths).items()})

        def number(table: dict[str, int]) -> int:
            symbol = reader.symbol(table)
            return symbol if symbol < 2 else 1 << (symbol - 1) | reader.value(symbol - 1)

        count = reader.value(16)
        if not count:
            raise RncError("a chunk holds no pair")
        for left in range(count - 1, -1, -1):
            if literals := number(tables[0]):
                out += reader.raw(literals)
            if left:
                distance = number(tables[1]) + 1
                _extend(out, distance, number(tables[2]) + 2)
    return out


def _read2(reader: _Reader, size: int) -> bytearray:
    out = bytearray()
    openings = {code: length for length, code in LENGTH_CODES.items()} | {"0": 0, RAW_CODE: 1, LONG_CODE: -1}
    highs = {code: high for high, code in enumerate(HIGH_CODES)}
    while True:
        length = reader.symbol(openings)
        if length == 0:
            out += reader.raw(1)
        elif length == 1:
            out += reader.raw(RAW_LEAST + 4 * int("".join(str(reader.bit()) for _ in range(4)), 2))
        else:
            if length < 0:
                length = reader.raw(1)[0] + 8
                if length == 8:
                    if not reader.bit():
                        return out
                    continue
            high = reader.symbol(highs) if length > 2 else 0
            _extend(out, (high << 8 | reader.raw(1)[0]) + 1, length)
        if len(out) > size:
            raise RncError("a token writes past the unpacked size")


def stream_size(block: bytes) -> int:
    """The bytes the stream at the start of `block` takes, header included."""
    if len(block) < HEADER.size:
        raise RncError("there is no room for a header")
    magic, method, _, packed, _, _, _, _ = HEADER.unpack_from(block)
    if magic != b"RNC" or method not in WINDOW:
        raise RncError("there is no stream header")
    if HEADER.size + packed > len(block):
        raise RncError("the packed bytes are cut short")
    return int(HEADER.size + packed)


def unpack(block: bytes) -> bytes:
    """The bytes of the stream at the start of `block`, with both CRCs checked."""
    end = stream_size(block)
    _, method, size, _, unpacked_crc, packed_crc, _, _ = HEADER.unpack_from(block)
    stream = block[HEADER.size : end]
    if crc16(stream) != packed_crc:
        raise RncError("the CRC of the packed bytes differs")
    reader = _Reader(stream, 16 if method == 1 else 8)
    if reader.bit() or reader.bit():
        raise RncError("the stream is locked with a key")
    out = bytes((_read1 if method == 1 else _read2)(reader, size))
    if len(out) != size or crc16(out) != unpacked_crc:
        raise RncError("the unpacked size or CRC differs")
    return out
