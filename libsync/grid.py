"""Read Serato beat grids as absolute beat anchors."""

import math
import struct

MAX_SOURCE_BEATS = 100_000


def _number(value, low, high):
    return (type(value) in (int, float) and low <= value <= high
            and (type(value) is int or math.isfinite(value)))


def decode_grid(payload):
    """Read native Serato anchors without treating sparse anchors as adjacent beats."""
    count = struct.unpack_from('>I', payload, 2)[0] if len(payload) >= 6 else 0
    if (payload[:2] != b'\x01\x00' or not 1 <= count <= MAX_SOURCE_BEATS
            or len(payload) != 7 + count * 8 or payload[-1] != 0):
        return None
    segments, beat = [], 0
    for index in range(count):
        offset = 6 + index * 8
        time = struct.unpack_from('>f', payload, offset)[0]
        if index + 1 < count:
            distance, end = struct.unpack_from('>If', payload, offset + 4)
            if not distance or not _number(end, 0, 86400) or end <= time:
                return None
            bpm = 60 * distance / (end - time)
        else:
            distance = 0
            bpm = struct.unpack_from('>f', payload, offset + 4)[0]
        if not _number(time, 0, 86400) or not _number(bpm, 1, 1000) or beat > 1440000:
            return None
        segments.append({'time': time, 'beat': beat, 'bpm': bpm})
        beat += distance
    return segments
