Checked against the code on 2026-12-27.

# Serato tags

Serato keeps cues, loops, colour and beat grid in tags inside each music file. `libsync/tags.py` does this for a sync.

## Why it works this way

The DJ's file is the only one there is. So tags are written to a temporary copy beside it, read back, and swapped in.
Audio is never rewritten in place, and a crash leaves either the old file or the new one.

## How it works

All of these are in `libsync/tags.py`.

- `NAMES` lists the four tags this code owns. In MP3, WAV and AIFF files a write replaces all four, and Undo saves all
  four. FLAC and MP4 have three: `FLAC_NAMES` and `MP4_NAMES` have no `Serato Tempo Map`, so it is never read or written
  there.
- `build_tags` turns a track's cues and grid into tags, and says what doesn't fit.
- `encode_markers` and `legacy_markers` write the newer and the older cue tag, `beatgrid` and `tempo_map` the grid.
- `read_tags` works for every format in `SUPPORTED`. `libsync/grid.py, decode_grid` reads a grid back.
- `write_tags` copies, writes, checks and swaps. `write_problem` says why a file can't be replaced.
- `kept_grid_bpm` gives the tempo of a locked grid, for a song that has no BPM in Serato.

`build_tags` replaces all cues and loops of a song that has cues in the source. With none there, Serato's stay. Serato
has 8 hot cues, so memory cues fill free pads. A locked grid stays.

## Connected to

- **Used by:** the [sync engine](sync-engine.md), which plans, writes and undoes tags.
- **Used by:** `libsync/serato_export.py, append_markers, append_grid`, which turn these tags into an XML file.
- **Easy to confuse with:** `seratotags.py`, the Analyze & Prep writer. It locks the grid, and `seratotags.py, write`
  saves straight into the song, with no copy or swap. `serato.py, _send_file` puts its cues on free pads only.

## If you change this

- **Affects:** every sync to Serato, its Undo, and the XML file made from Serato.
- **Affects:** syncs without cues, and "Send to Serato" with Serato DJ 4. They write no tags, but `build_tags` still
  runs and decides whether a song keeps the BPM it has in Serato.
- **Affects:** Undo of earlier syncs. `libsync/engine.py, _check_record` compares a song's tags exactly, so if
  `read_tags` returns something else for the same file, Undo calls that song changed.
- **Does not affect:** crates, titles or anything else in `root.sqlite`, except a song's file size and BPM.
- **Does not affect:** `seratotags.py`. A change that both need must be made in both.

## Where it is used

| Place | What it does |
|---|---|
| Sync tab | reads and writes through the engine |
| Serato DJ | reads the tags when it loads a song |

## See

- Source: [libsync/tags.py](../../../../libsync/tags.py), [seratotags.py](../../../../seratotags.py)
- Tests: [tests/test_libsync_tags.py](../../../../tests/test_libsync_tags.py)
