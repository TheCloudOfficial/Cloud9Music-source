"""Read and encode Serato beat grids as absolute beat anchors."""

import base64
import binascii
import math
import struct

from .safety import SyncError

MAX_SEGMENTS = 4096
MAX_SOURCE_BEATS = 100_000


def _number(value, low, high):
    return (type(value) in (int, float) and low <= value <= high
            and (type(value) is int or math.isfinite(value)))


def _fixed_grid(data):
    """Recognize only a fixed 4/4 grid that this editor can represent."""
    if (data.get('grid_state') == 'unsupported' or not isinstance(data.get('grid', ''), str)
            or not isinstance(data.get('beats', []), list) or len(data.get('beats', [])) > MAX_SOURCE_BEATS):
        return None
    fixed = []
    raw = data.get('grid')
    if raw:
        try:
            payload = base64.b64decode(raw, validate=True)
        except (ValueError, TypeError, binascii.Error):
            return None
        if len(payload) != 15 or payload[:6] != b'\x01\x00\x00\x00\x00\x01' or payload[-1] != 0:
            return None
        fixed.append(struct.unpack_from('>ff', payload, 6))
    beats = data.get('beats')
    if beats:
        if not isinstance(beats, list) or any(not isinstance(beat, (list, tuple)) or len(beat) != 3 for beat in beats):
            return None
        first, meter, bpm = beats[0]
        if not _number(first, 0, 86400) or not _number(bpm, 1, 1000) or type(meter) is not int or not 1 <= meter <= 4:
            return None
        downbeat = None
        for index, (time, bar_beat, tempo) in enumerate(beats):
            if (not _number(time, 0, 86400) or not _number(tempo, 1, 1000)
                    or type(bar_beat) is not int or bar_beat != (meter + index - 1) % 4 + 1
                    or abs(tempo - bpm) > .005 or abs(time - first - index * 60 / bpm) > .002):
                return None
            if bar_beat == 1 and downbeat is None:
                downbeat = time
        if downbeat is None:
            return None
        fixed.append((downbeat, bpm))
    if not fixed:
        return (None, data.get('bpm', 0))
    anchor, bpm = fixed[0]
    if not _number(anchor, 0, 86400) or not _number(bpm, 1, 1000):
        return None
    if any(abs(other_anchor - anchor) > .002 or abs(other_bpm - bpm) > .005
           for other_anchor, other_bpm in fixed[1:]):
        return None
    return anchor, bpm


def _decode_segments(payload, *, max_segments=MAX_SEGMENTS):
    """Read native Serato anchors without treating sparse anchors as adjacent beats."""
    count = struct.unpack_from('>I', payload, 2)[0] if len(payload) >= 6 else 0
    if (payload[:2] != b'\x01\x00' or not 1 <= count <= max_segments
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


def grid_segments(data):
    """Return losslessly editable anchors, [] for no grid, or None for unknown grids."""
    if (data.get('grid_state') == 'unsupported' or not isinstance(data.get('grid', ''), str)
            or not isinstance(data.get('beats', []), list) or len(data.get('beats', [])) > MAX_SOURCE_BEATS):
        return None
    raw, beats = data.get('grid'), data.get('beats')
    if raw:
        try:
            segments = _decode_segments(base64.b64decode(raw, validate=True))
        except (ValueError, TypeError, binascii.Error):
            return None
        if segments is None:
            return None
        # A native grid is authoritative, but conflicting imported beat data is not discarded.
        if beats:
            if not isinstance(beats, list):
                return None
            index = 0
            previous = -1
            for item in beats:
                if not isinstance(item, (list, tuple)) or len(item) != 3:
                    return None
                time, meter, bpm = item
                if (not _number(time, 0, 86400) or time <= previous or not _number(bpm, 1, 1000)
                        or type(meter) is not int or not 1 <= meter <= 4):
                    return None
                previous = time
                while index + 1 < len(segments) and time >= segments[index + 1]['time'] - .002:
                    index += 1
                segment = segments[index]
                steps = round((time - segment['time']) * segment['bpm'] / 60)
                if (abs(time - segment['time'] - steps * 60 / segment['bpm']) > .002
                        or meter != (segment['beat'] + steps) % 4 + 1
                        or abs(bpm - segment['bpm']) > .005):
                    return None
        return segments
    fixed = _fixed_grid(data)
    if fixed is not None:
        return [] if fixed[0] is None else [{'time': fixed[0], 'beat': 0, 'bpm': fixed[1]}]
    # Only dense beat sequences have an unambiguous absolute beat count without a native grid.
    if not isinstance(beats, list) or not beats:
        return None
    for index, item in enumerate(beats):
        if not isinstance(item, (list, tuple)) or len(item) != 3:
            return None
        time, meter, bpm = item
        if (not _number(time, 0, 86400) or not _number(bpm, 1, 1000)
                or type(meter) is not int or meter != index % 4 + 1):
            return None
        if index and (time <= beats[index - 1][0]
                      or abs(time - beats[index - 1][0] - 60 / beats[index - 1][2]) > .002):
            return None
    from .tags import beatgrid
    return _decode_segments(beatgrid(beats))


def encode_grid_segments(segments):
    """Validate and round-trip sparse absolute beat anchors to native grid bytes."""
    if not isinstance(segments, list) or not 1 <= len(segments) <= MAX_SEGMENTS:
        raise SyncError(f'Enter between 1 and {MAX_SEGMENTS} beatgrid anchors.')
    for index, segment in enumerate(segments):
        if (not isinstance(segment, dict) or set(segment) != {'time', 'beat', 'bpm'}
                or not _number(segment['time'], 0, 86400) or not _number(segment['bpm'], 1, 1000)
                or type(segment['beat']) is not int or not 0 <= segment['beat'] <= 1440000):
            raise SyncError('Each beatgrid anchor needs a time from 0 to 86400, an integer beat, '
                            'and BPM from 1 to 1000.')
        if not index and segment['beat'] != 0:
            raise SyncError('The first beatgrid anchor must be beat zero (the downbeat).')
        if index:
            previous = segments[index - 1]
            span, beats = segment['time'] - previous['time'], segment['beat'] - previous['beat']
            if span <= 0 or beats <= 0:
                raise SyncError('Beatgrid anchor times and beat numbers must be strictly increasing.')
            if abs(60 * beats / span - previous['bpm']) > .005:
                raise SyncError('Each segment BPM must match the time and beat count to its next anchor.')
    payload = b'\x01\x00' + struct.pack('>I', len(segments))
    for index, segment in enumerate(segments):
        payload += struct.pack('>f', segment['time'])
        payload += (struct.pack('>I', segments[index + 1]['beat'] - segment['beat'])
                    if index + 1 < len(segments) else struct.pack('>f', segment['bpm']))
    payload += b'\x00'
    normalized = _decode_segments(payload)
    if normalized is None or any(abs(a['bpm'] - b['bpm']) > .005 for a, b in zip(segments, normalized)):
        raise SyncError('These anchors cannot be represented precisely in the native beatgrid. Increase their spacing.')
    return payload, normalized
