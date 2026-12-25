"""Segments of a version that the cartridge holds only inside an RNC block."""

from __future__ import annotations

from cakeunbake.codecs import rnc
from cakeunbake.plugin import PluginError
from cakeunbake.program import Packed, Region
from cakeunbake.project import PackedSegment, Version


def _block(data: bytes, segment: PackedSegment) -> tuple[bytes, int]:
    """The unpacked bytes of the block a segment names, and the bytes the block takes in the image."""
    try:
        stream = data[segment.rnc :]
        return rnc.unpack(stream), rnc.stream_size(stream)
    except rnc.RncError as error:
        raise PluginError(f"segment {segment.name}: RNC block at 0x{segment.rnc:x}: {error}") from error


def _place(segment: PackedSegment, block: bytes, taken: list[Region]) -> Packed:
    """The segment cut from its block, refused when it lies outside it or loads over another region."""
    if segment.at + segment.size > len(block):
        raise PluginError(f"segment {segment.name} lies outside the {len(block)} unpacked bytes of its block")
    region = Region(segment.name, segment.rnc, segment.vram, segment.size, code=segment.code, nobits=True)
    clash = next((r for r in taken if r.vaddr < region.end and region.vaddr < r.end), None)
    if clash is not None:
        raise PluginError(f"segment {segment.name} loads over segment {clash.name}")
    taken.append(region)
    return Packed(region, block[segment.at : segment.at + segment.size])


def unpack_packed(data: bytes, version: Version, regions: list[Region]) -> tuple[list[Packed], list[tuple[int, int]]]:
    """The packed segments of a version of the z64 image, and the image span of each block, read once."""
    blocks: dict[int, tuple[bytes, int]] = {}
    taken = list(regions)
    out: list[Packed] = []
    for segment in version.packed:
        if segment.rnc not in blocks:
            blocks[segment.rnc] = _block(data, segment)
        out.append(_place(segment, blocks[segment.rnc][0], taken))
    return out, sorted((at, at + size) for at, (_, size) in blocks.items())
