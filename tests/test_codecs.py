import random

import pytest

from cakeunbake.codecs import rnc, vadpcm, vadpcm_kit

ZERO_BOOK = ((0,) * 16,)
BOOK = (
    (-1000, -900, -800, -700, -600, -500, -400, -300, 2800, 2500, 2200, 1900, 1600, 1300, 1000, 700),
    (0, 0, 0, 0, 0, 0, 0, 0, 1024, 512, 256, 128, 64, 32, 16, 8),
)


def _mixed(size: int, seed: int) -> bytes:
    """Bytes with literals, repeats near and far, and long runs."""
    rng = random.Random(seed)
    out = bytearray()
    while len(out) < size:
        kind = rng.randrange(4)
        if kind == 0:
            out += bytes(rng.randrange(256) for _ in range(rng.randrange(1, 90)))
        elif kind == 1:
            out += bytes([rng.randrange(4)]) * rng.randrange(2, 600)
        elif kind == 2 and out:
            start = rng.randrange(len(out))
            out += out[start : start + rng.randrange(2, 300)]
        else:
            out += bytes(rng.randrange(3) for _ in range(rng.randrange(1, 60)))
    return bytes(out[:size])


def test_method_2_writes_the_expected_stream_for_a_run() -> None:
    block = rnc.pack(b"A" * 32, method=2, window=0x1000)
    assert block[rnc.HEADER.size :] == bytes.fromhex("1e411700f000")
    assert rnc.unpack(block) == b"A" * 32


@pytest.mark.parametrize("method", [1, 2])
@pytest.mark.parametrize("size", [19, 300, 0x3000, 0x3001, 40000])
def test_packed_bytes_unpack_to_the_input(method: int, size: int) -> None:
    data = _mixed(size, size)
    block = rnc.pack(data, method=method, window=rnc.WINDOW[method])
    assert rnc.unpack(block) == data
    assert block[17] >= (size + 0x2FFF) // 0x3000


@pytest.mark.parametrize("method", [1, 2])
@pytest.mark.parametrize("size", [1, 2, 3, 8, 17, 18])
def test_blocks_no_longer_than_the_header_pack_and_unpack(method: int, size: int) -> None:
    for data in (bytes(size), bytes(range(size))):
        assert rnc.unpack(rnc.pack(data, method=method, window=rnc.WINDOW[method])) == data


def test_an_8_byte_block_writes_the_expected_stream() -> None:
    block = rnc.pack(bytes(8), method=1, window=0x8000)
    assert block[:12] == b"RNC\x01" + bytes([0, 0, 0, 8]) + len(block[rnc.HEADER.size :]).to_bytes(4, "big")
    assert rnc.unpack(block) == bytes(8)


@pytest.mark.parametrize("method", [1, 2])
def test_packer_refuses_no_bytes(method: int) -> None:
    with pytest.raises(rnc.RncError, match="no bytes"):
        rnc.pack(b"", method=method, window=rnc.WINDOW[method])


@pytest.mark.parametrize("method", [1, 2])
def test_a_narrow_window_still_unpacks(method: int) -> None:
    data = _mixed(5000, 7)
    assert rnc.unpack(rnc.pack(data, method=method, window=0x400)) == data


@pytest.mark.parametrize(("method", "window"), [(3, 0x1000), (1, 0x9000), (2, 0x2000), (2, 0x200)])
def test_packer_refuses_a_method_or_window_it_does_not_have(method: int, window: int) -> None:
    with pytest.raises(rnc.RncError):
        rnc.pack(bytes(64), method=method, window=window)


def test_unpack_refuses_a_damaged_stream() -> None:
    block = bytearray(rnc.pack(_mixed(500, 1), method=1, window=0x8000))
    block[-1] ^= 1
    with pytest.raises(rnc.RncError):
        rnc.unpack(bytes(block))


def _frame(shift: int, predictor: int, nibbles: list[int]) -> bytes:
    pairs = zip(nibbles[::2], nibbles[1::2], strict=True)
    return bytes([shift << 4 | predictor, *((high & 15) << 4 | low & 15 for high, low in pairs)])


def test_vadpcm_writes_the_frames_it_decoded() -> None:
    # A nibble of 7 or -7 keeps each frame from fitting a smaller shift, and an odd one a larger shift.
    frames = b"".join(
        _frame(shift, predictor, [7, -7, 3, -1, 0, 5, -3, 1] * 2)
        for shift, predictor in [(4, 0), (6, 1), (0, 0), (2, 0)]
    )
    assert vadpcm.encode(vadpcm.decode(frames, BOOK), BOOK) == frames


def test_vadpcm_writes_silence_with_no_shift_and_the_first_predictor() -> None:
    assert vadpcm.encode([0] * 32, BOOK) == bytes(18)


def test_vadpcm_rebuilds_clamped_samples() -> None:
    frames = _frame(12, 1, [7] * 16) + _frame(12, 1, [-8] * 16)
    pcm = vadpcm.decode(frames, BOOK)
    assert max(pcm) == 32767 and min(pcm) == -32768
    assert vadpcm.decode(vadpcm.encode(pcm, BOOK), BOOK) == pcm


def test_vadpcm_weighs_the_energy_of_a_predictor_in_steps_of_its_widest_shift() -> None:
    # The second predictor rebuilds these samples with less energy at shift 0. The first needs 2 steps of shift 2.
    book = ((0,) * 16, (0,) * 8 + (1024,) + (0,) * 7)
    assert vadpcm.encode([4, 4, *[0] * 14], book) == _frame(2, 0, [1, 1, *[0] * 14])


def test_vadpcm_decodes_a_frame_that_follows_two_samples() -> None:
    book = ((0,) * 8 + (2048,) + (0,) * 7,)  # feeds the newest sample back into the first output of a half
    assert vadpcm.decode_frame(_frame(0, 0, [3, *[0] * 15]), book, 0, 100)[0] == 103
    with pytest.raises(vadpcm.VadpcmError):
        vadpcm.decode(_frame(0, 3, [0] * 16), book)
    with pytest.raises(vadpcm.VadpcmError):
        vadpcm.decode(bytes(10), book)


def test_kit_writes_the_frames_it_decoded() -> None:
    frames = b"".join(
        _frame(shift, predictor, [7, -7, 3, -1, 0, 5, -3, 1] * 2)
        for shift, predictor in [(4, 0), (6, 1), (0, 0), (2, 0)]
    )
    assert vadpcm_kit.encode(vadpcm.decode(frames, BOOK), BOOK) == frames


def test_kit_quantises_samples_no_frame_rebuilds() -> None:
    # The largest error 100 takes shift 4, and half a step rounds toward zero.
    written = vadpcm_kit.encode([100, 24, -24, 25, *[0] * 12], ZERO_BOOK)
    assert written == _frame(4, 0, [6, 1, -1, 2, *[0] * 12])


def test_kit_refuses_a_partial_frame_of_samples() -> None:
    with pytest.raises(vadpcm.VadpcmError):
        vadpcm_kit.encode([0] * 15, BOOK)


def test_kit_finds_a_recording_for_a_frame_its_decoded_samples_do_not_give() -> None:
    raw = _frame(6, 0, [6, -4, 2, 0] * 4)  # shift 7 rebuilds the same samples
    decoded = vadpcm.decode(raw, ZERO_BOOK)
    assert vadpcm_kit.encode(decoded, ZERO_BOOK)[0] >> 4 == 7
    samples = vadpcm_kit.recording(raw, ZERO_BOOK)
    assert vadpcm_kit.encode(samples, ZERO_BOOK) == raw
    assert max(abs(a - b) for a, b in zip(samples, decoded, strict=True)) <= 32


def test_kit_keeps_the_decoded_samples_that_give_their_frame() -> None:
    raw = _frame(4, 0, [7, -7, 3, -1, 0, 5, -3, 1] * 2)
    assert vadpcm_kit.recording(raw, BOOK) == vadpcm.decode(raw, BOOK)


def test_kit_keeps_the_decoded_samples_of_a_frame_with_no_recording() -> None:
    raw = _frame(4, 1, [7, -7] * 8)
    book = (ZERO_BOOK[0], ZERO_BOOK[0])  # two equal predictors never let the encoder take the second
    assert vadpcm_kit.recording(raw, book) == vadpcm.decode(raw, book)


def test_vadpcm_refuses_samples_no_frame_rebuilds() -> None:
    with pytest.raises(vadpcm.VadpcmError):
        vadpcm.encode([20001, *[0] * 15], BOOK)
    with pytest.raises(vadpcm.VadpcmError):
        vadpcm.encode([0] * 15, BOOK)
    with pytest.raises(vadpcm.VadpcmError):
        vadpcm.decode(bytes(9), ())
