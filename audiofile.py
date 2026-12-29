"""Reading a whole song for analysis. Essentia's own (old) FFmpeg opens whatever a file really is, not what its name says:
a playlist or stream description saved as "song.mp3" would make it contact the addresses inside. So those are refused
before Essentia sees them. (mediain.decode and soundmatch.decode use the app's FFmpeg, which is limited to files.)
"""
import re

# The three formats in that FFmpeg (2.8) that lead anywhere else, by what it looks for: HLS and concat start with these,
# SDP has its line anywhere in the first megabyte.
LISTS = (b"#EXTM3U", b"ffconcat")
SDP = b"c=IN IP"
LOOK = 1 << 20


def is_audio(path: str) -> bool:
    """False for a playlist, a stream description or any other plain text, also behind ID3 tags."""
    with open(path, "rb") as f:
        head = f.read(LOOK)
        if SDP in head:
            return False
        at = 0
        while len(head) >= 10 and head[:3] == b"ID3" and max(head[6:10]) < 0x80:       # a tag: 7 bits a byte for its size
            at += 10 + (head[6] << 21 | head[7] << 14 | head[8] << 7 | head[9]) + (10 if head[5] & 0x10 else 0)
            f.seek(at)
            head = f.read(LOOK)
    if head.startswith(LISTS) or SDP in head:
        return False
    return re.search(rb"[^\t\n\r\x20-\x7e]", head) is not None


def load(path: str, sample_rate: int = 44100):
    """The song as mono samples, or RuntimeError."""
    if not is_audio(path):
        raise RuntimeError("Couldn't read the audio.")
    import essentia
    import essentia.standard as es
    essentia.log.infoActive = False
    essentia.log.warningActive = False
    return es.MonoLoader(filename=path, sampleRate=sample_rate)()
