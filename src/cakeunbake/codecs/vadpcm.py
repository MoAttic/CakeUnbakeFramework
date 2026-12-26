"""N64 libultra VADPCM of order 2: decode frames to PCM, and encode PCM and its codebook back to frames.

A frame is 9 bytes: a byte of shift and predictor, then 16 signed nibbles, high one first. It decodes to 16 samples in
two halves of 8. A book holds, for each predictor, 8 weights of the second last sample and then 8 of the last one.

The encoder is given no frame headers. For every predictor it searches the nibbles that rebuild the samples, at each
shift. A clamped sample leaves its residual open, so there the search tries each nibble that reaches the limit. More
than one choice can rebuild the same samples, so it then chooses as the game banks do: the widest shift for each
predictor, then the predictor with the least residual energy in steps of its shift, and shift 0 for a frame of zero
nibbles.
"""

from __future__ import annotations

from collections.abc import Sequence

FRAME, SAMPLES, HALF, SHIFTS = 9, 16, 8, 13
LOW, HIGH = -32768, 32767
TRIES = 4096  # the nibbles one half may try before its shift is given up

Book = Sequence[Sequence[int]]


class VadpcmError(ValueError):
    """Frames, samples or a book that the format cannot hold."""


def check_book(book: Book) -> None:
    if not 1 <= len(book) <= 16 or any(len(weights) != 2 * HALF for weights in book):
        raise VadpcmError("a book holds 1 to 16 predictors of 16 weights each")


def clamp(value: int) -> int:
    return max(LOW, min(HIGH, value))


def predict(weights: Sequence[int], older: int, newer: int, residuals: Sequence[int]) -> int:
    """The prediction of the next sample of a half, after the residuals its earlier samples took."""
    step = len(residuals)
    total = weights[step] * older + weights[HALF + step] * newer
    for back in range(step):
        total += weights[HALF + step - 1 - back] * residuals[back]
    return total >> 11


def nibbles_of(frame: bytes) -> list[int]:
    return [nibble - (nibble >> 3 << 4) for byte in frame[1:] for nibble in (byte >> 4, byte & 15)]


def pack_frame(shift: int, predictor: int, nibbles: Sequence[int]) -> bytes:
    pairs = zip(nibbles[::2], nibbles[1::2], strict=True)
    return bytes([shift << 4 | predictor, *((high & 15) << 4 | low & 15 for high, low in pairs)])


def decode_frame(frame: bytes, book: Book, older: int, newer: int) -> list[int]:
    """The 16 samples of a frame that follows `older` and `newer`."""
    shift, predictor = frame[0] >> 4, frame[0] & 15
    if shift >= SHIFTS or predictor >= len(book):
        raise VadpcmError(f"a frame has head {frame[0]:#x}")
    nibbles = nibbles_of(frame)
    out: list[int] = []
    for half in (0, HALF):
        residuals: list[int] = []
        for nibble in nibbles[half : half + HALF]:
            value = predict(book[predictor], older, newer, residuals)
            residuals.append(nibble << shift)
            out.append(clamp(value + residuals[-1]))
        older, newer = out[-2:]
    return out


def decode(data: bytes, book: Book) -> list[int]:
    """16 samples for each frame, clamped to 16 bits as the console clamps them."""
    check_book(book)
    if len(data) % FRAME:
        raise VadpcmError("the data is not whole frames")
    out = [0, 0]
    for at in range(0, len(data), FRAME):
        out += decode_frame(data[at : at + FRAME], book, out[-2], out[-1])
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
        need = sample - predict(weights, older, newer, residuals)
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
    return [residual // scale for residual in residuals], energy


def fit_frame(samples: Sequence[int], book: Book, older: int, newer: int) -> bytes | None:
    """The frame that rebuilds 16 samples exactly, or None when this book has none."""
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
            # The energy in steps of the shift, scaled to steps of the widest shift so predictors compare.
            rank = ((first[1] + second[1]) << 2 * (SHIFTS - 1 - shift), predictor)
            if best is None or rank < best:
                nibbles = first[0] + second[0]
                best, out = rank, pack_frame(shift if any(nibbles) else 0, predictor, nibbles)
            break  # the widest shift of a predictor is the one it is ranked by
    return out


def encode(samples: Sequence[int], book: Book) -> bytes:
    """The frames of `samples`. Only samples that a decoder can produce with this book encode."""
    check_book(book)
    if len(samples) % SAMPLES:
        raise VadpcmError("the samples are not whole frames")
    out = bytearray()
    older = newer = 0
    for at in range(0, len(samples), SAMPLES):
        frame = fit_frame(samples[at : at + SAMPLES], book, older, newer)
        if frame is None:
            raise VadpcmError(f"no frame of this book rebuilds the samples at {at}")
        out += frame
        older, newer = samples[at + SAMPLES - 2], samples[at + SAMPLES - 1]
    return bytes(out)
