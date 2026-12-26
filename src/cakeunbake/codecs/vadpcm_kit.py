"""VADPCM as the encoder of the console kit writes it, for samples that no frame need rebuild exactly.

The kit quantises: the predictor whose errors have the least energy, the shift that brings the largest error into a
nibble, and one more shift when a nibble still overflows. `encode` takes a frame that needs no shift as it is. For any
other it prefers the frame `vadpcm.fit_frame` finds, which rebuilds the samples exactly.

A game encoded a recording, and a few frames of it decode to samples that another frame also rebuilds. `recording`
gives samples that encode to exactly the frames at hand: the decoded ones, and for such a frame the nearest ones that
quantise to its nibbles and make the encoder choose its predictor and shift.
"""

from __future__ import annotations

from collections.abc import Sequence

from cakeunbake.codecs.vadpcm import (
    FRAME,
    HALF,
    HIGH,
    LOW,
    SAMPLES,
    SHIFTS,
    Book,
    VadpcmError,
    check_book,
    clamp,
    decode_frame,
    fit_frame,
    nibbles_of,
    pack_frame,
    predict,
)

STARTS = 200  # the starting points a search for a recording may take
CHOICES = 16  # the values of one sample that search looks at


def _errors(samples: Sequence[int], weights: Sequence[int], older: int, newer: int) -> list[int]:
    """What each sample differs from its prediction when the earlier errors are kept whole."""
    out: list[int] = []
    for half in (0, HALF):
        errors: list[int] = []
        for sample in samples[half : half + HALF]:
            errors.append(sample - predict(weights, older, newer, errors))
        out += errors
        older, newer = samples[half + HALF - 2], samples[half + HALF - 1]
    return out


def _round(error: int, shift: int) -> int:
    """An error in steps of the shift. Half a step rounds toward zero."""
    if not shift:
        return error
    steps = (2 * abs(error) + (1 << shift) - 1) >> (shift + 1)
    return steps if error > 0 else -steps


def _steps(
    samples: Sequence[int], weights: Sequence[int], shift: int, older: int, newer: int
) -> tuple[list[int], bool]:
    """The nibbles of 16 samples at a shift, and whether one lies more than a step outside a nibble."""
    out: list[int] = []
    overflow = False
    for half in (0, HALF):
        residuals: list[int] = []
        rebuilt: list[int] = []
        for sample in samples[half : half + HALF]:
            value = predict(weights, older, newer, residuals)
            steps = _round(sample - value, shift)
            nibble = max(-8, min(7, steps))
            overflow |= abs(nibble - steps) > 1
            out.append(nibble)
            residuals.append(nibble << shift)
            rebuilt.append(value + residuals[-1])
        older, newer = rebuilt[-2:]
    return out, overflow


def _quantise(samples: Sequence[int], book: Book, older: int, newer: int) -> bytes:
    """The frame the encoder of the console kit writes for 16 samples."""
    errors = [_errors(samples, weights, older, newer) for weights in book]
    predictor = min(range(len(book)), key=lambda k: sum(error * error for error in errors[k]))
    peak = max((clamp(error) for error in errors[predictor]), key=abs)
    shift = 0
    while shift < SHIFTS - 1 and not -8 <= peak <= 7:
        peak = -(-peak >> 1) if peak < 0 else peak >> 1
        shift += 1
    nibbles, overflow = _steps(samples, book[predictor], shift, older, newer)
    if overflow:
        shift = min(shift + 1, SHIFTS - 1)
        nibbles, _ = _steps(samples, book[predictor], shift, older, newer)
    return pack_frame(shift, predictor, nibbles)


def encode_frame(samples: Sequence[int], book: Book, older: int, newer: int) -> bytes:
    """The frame of 16 samples that follow the decoded samples `older` and `newer`."""
    kit = _quantise(samples, book, older, newer)
    return kit if not kit[0] >> 4 else fit_frame(samples, book, older, newer) or kit


def encode(samples: Sequence[int], book: Book) -> bytes:
    """The frames of `samples`. Samples that a decoder can produce with this book come back from them unchanged."""
    check_book(book)
    if len(samples) % SAMPLES:
        raise VadpcmError("the samples are not whole frames")
    out = bytearray()
    older = newer = 0
    for at in range(0, len(samples), SAMPLES):
        frame = encode_frame(samples[at : at + SAMPLES], book, older, newer)
        out += frame
        older, newer = decode_frame(frame, book, older, newer)[-2:]
    return bytes(out)


def _values(frame: bytes, book: Book, older: int, newer: int) -> list[list[int]]:
    """For each sample of a frame the values that quantise to its nibble, the decoded value first."""
    shift, weights = frame[0] >> 4, book[frame[0] & 15]
    nibbles = nibbles_of(frame)
    out = []
    for half in (0, HALF):
        residuals: list[int] = []
        rebuilt: list[int] = []
        for nibble in nibbles[half : half + HALF]:
            value = predict(weights, older, newer, residuals)
            residuals.append(nibble << shift)
            rebuilt.append(value + residuals[-1])
            center = clamp(rebuilt[-1])
            steps = {nibble, nibble - 1} if nibble == -8 else {nibble, nibble + 1} if nibble == 7 else {nibble}
            reach = (1 << shift >> 1) + (1 << shift) * (len(steps) - 1)
            near = range(max(LOW, center - reach), min(HIGH, center + reach) + 1)
            found = [sample for sample in near if _round(sample - value, shift) in steps]
            found = found[:: max(1, len(found) // CHOICES)] + found[-1:]
            out.append(sorted({center, *found}, key=lambda sample: (abs(sample - center), sample)))
        older, newer = rebuilt[-2:]
    return out


def _recorded(frame: bytes, book: Book, older: int, newer: int) -> list[int] | None:
    """Samples near the decoded ones that the encoder turns into `frame`, or None when the search finds none."""
    values = _values(frame, book, older, newer)
    shift, predictor = frame[0] >> 4, frame[0] & 15

    def distance(samples: list[int], start: int) -> tuple[int, int, int]:
        found = _quantise(samples, book, older, newer)
        if found == frame:
            return 0, 0, int(encode_frame(samples, book, older, newer) != frame)
        excess = 0
        if found[0] & 15 != predictor:
            energies = [sum(error * error for error in _errors(samples, w, older, newer)) for w in book]
            excess = 1 + energies[predictor] - min(energies)
        # A shift is taken only when the largest error does not fit the shift below it.
        peak = max(abs(error) for error in _errors(samples, book[predictor], older, newer))
        short = max(0, (8 << shift >> 1) - peak)
        # Every other starting point closes the gap to the shift before the gap to the predictor.
        return (1 + short, excess, 1) if start % 2 else (excess, 1 + short, 1)

    seed = 1
    samples = [choices[0] for choices in values]
    for start in range(STARTS):
        best = distance(samples, start)
        moved = True
        while moved and best != (0, 0, 0):
            moved = False
            for at, choices in enumerate(values):
                for choice in choices:
                    trial = [*samples[:at], choice, *samples[at + 1 :]]
                    found = distance(trial, start)
                    if found < best:
                        best, samples, moved = found, trial, True
        if best == (0, 0, 0):
            return samples
        samples = []
        for choices in values:
            seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
            samples.append(choices[(seed >> 12) % len(choices)])
    return None


def recording(data: bytes, book: Book) -> list[int]:
    """The samples of `data` that `encode` turns back into `data`. A frame with none found keeps its decoded samples,
    and those encode to another frame that sounds the same."""
    check_book(book)
    if len(data) % FRAME:
        raise VadpcmError("the data is not whole frames")
    out: list[int] = []
    older = newer = 0
    for at in range(0, len(data), FRAME):
        frame = data[at : at + FRAME]
        samples = decoded = decode_frame(frame, book, older, newer)
        if encode_frame(decoded, book, older, newer) != frame:
            samples = _recorded(frame, book, older, newer) or decoded
        out += samples
        older, newer = decoded[-2:]
    return out
