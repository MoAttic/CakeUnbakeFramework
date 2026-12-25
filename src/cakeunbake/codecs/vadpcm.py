"""N64 libultra VADPCM of order 2: decode frames to PCM, and encode PCM and its codebook back to frames.

A frame is 9 bytes: a byte of shift and predictor, then 16 signed nibbles, high one first. It decodes to 16 samples in
two halves of 8. A book holds, for each predictor, 8 weights of the second last sample and then 8 of the last one.

The encoder is given no frame headers. For every predictor it searches the nibbles that rebuild the samples, at each
shift. A clamped sample leaves its residual open, so there the search tries each nibble that reaches the limit. More
than one choice can rebuild the same samples, so it then chooses as the game banks do: the predictor with the least
residual energy, the widest shift for it, and shift 0 for a frame of zero nibbles.
"""

from __future__ import annotations

from collections.abc import Sequence

FRAME, SAMPLES, HALF, SHIFTS = 9, 16, 8, 13
LOW, HIGH = -32768, 32767
TRIES = 4096  # the nibbles one half may try before its shift is given up

Book = Sequence[Sequence[int]]


class VadpcmError(ValueError):
    """Frames, samples or a book that the format cannot hold."""


def _check(book: Book) -> None:
    if not 1 <= len(book) <= 16 or any(len(weights) != 2 * HALF for weights in book):
        raise VadpcmError("a book holds 1 to 16 predictors of 16 weights each")


def _predict(weights: Sequence[int], older: int, newer: int, residuals: list[int]) -> int:
    step = len(residuals)
    total = weights[step] * older + weights[HALF + step] * newer
    for back in range(step):
        total += weights[HALF + step - 1 - back] * residuals[back]
    return total >> 11


def decode(data: bytes, book: Book) -> list[int]:
    """16 samples for each frame, clamped to 16 bits as the console clamps them."""
    _check(book)
    if len(data) % FRAME:
        raise VadpcmError("the data is not whole frames")
    out = [0, 0]
    for at in range(0, len(data), FRAME):
        shift, predictor = data[at] >> 4, data[at] & 15
        if shift >= SHIFTS or predictor >= len(book):
            raise VadpcmError(f"frame {at // FRAME} has head {data[at]:#x}")
        for half in (1, 5):
            older, newer = out[-2:]
            residuals: list[int] = []
            for byte in data[at + half : at + half + 4]:
                for nibble in (byte >> 4, byte & 15):
                    value = _predict(book[predictor], older, newer, residuals)
                    residuals.append((nibble - (nibble >> 3 << 4)) << shift)
                    out.append(max(LOW, min(HIGH, value + residuals[-1])))
    return out[2:]


def _half(
    samples: Sequence[int], weights: Sequence[int], shift: int, older: int, newer: int
) -> tuple[list[int], int] | None:
    """The nibbles that rebuild 8 samples at this shift and the energy of their residuals, or None."""
    scale = 1 << shift
    residuals: list[int] = []
    tries = TRIES

    def search() -> int | None:
        nonlocal tries
        if len(residuals) == HALF:
            return 0
        sample = samples[len(residuals)]
        need = sample - _predict(weights, older, newer, residuals)
        # A clamped sample is rebuilt by any residual that reaches the limit. The nearest one is tried first.
        if sample == HIGH:
            choices = range(max(-8, -(-need // scale)), 8)
        elif sample == LOW:
            choices = range(min(7, need // scale), -9, -1)
        elif need % scale or not -8 <= need // scale <= 7:
            return None
        else:
            choices = range(need // scale, need // scale + 1)
        for nibble in choices:
            if not tries:
                return None
            tries -= 1
            residuals.append(nibble * scale)
            rest = search()
            if rest is not None:
                return rest + need * need
            residuals.pop()
        return None

    energy = search()
    if energy is None:
        return None
    return [residual // scale & 15 for residual in residuals], energy


def _frame(samples: Sequence[int], book: Book, older: int, newer: int) -> bytes | None:
    best: tuple[int, int] | None = None
    out = None
    for predictor, weights in enumerate(book):
        for shift in range(SHIFTS - 1, -1, -1):
            first = _half(samples[:HALF], weights, shift, older, newer)
            if first is None:
                continue
            second = _half(samples[HALF:], weights, shift, samples[HALF - 2], samples[HALF - 1])
            if second is None:
                continue
            rank = (first[1] + second[1], predictor)
            if best is None or rank < best:
                nibbles = first[0] + second[0]
                pairs = zip(nibbles[::2], nibbles[1::2], strict=True)
                head = (shift if any(nibbles) else 0) << 4 | predictor
                best, out = rank, bytes([head, *(high << 4 | low for high, low in pairs)])
            break  # the widest shift of a predictor is the one it is ranked by
    return out


def encode(samples: Sequence[int], book: Book) -> bytes:
    """The frames of `samples`. Only samples that a decoder can produce with this book encode."""
    _check(book)
    if len(samples) % SAMPLES:
        raise VadpcmError("the samples are not whole frames")
    out = bytearray()
    older = newer = 0
    for at in range(0, len(samples), SAMPLES):
        frame = _frame(samples[at : at + SAMPLES], book, older, newer)
        if frame is None:
            raise VadpcmError(f"no frame of this book rebuilds the samples at {at}")
        out += frame
        older, newer = samples[at + SAMPLES - 2], samples[at + SAMPLES - 1]
    return bytes(out)
