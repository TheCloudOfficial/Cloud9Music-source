Checked against the code on 2026-12-27.

# Serato 4 library

Reads and changes Serato DJ 4's `root.sqlite`, always in a private copy.

## Why it works this way

This is Serato's own live database, so a half-finished change must never reach it. A change is made on a copy, in one
transaction, checked, and only then swapped in by the [sync engine](sync-engine.md). An unknown version is refused.

## How it works

In `libsync/serato_library.py`:

- `SCHEMA_VERSION` is 202, and `validate` refuses any other.
- `stage_library` adds songs, crates and their order to the copy.
- `finalize_sizes` corrects the sizes of songs whose beat grid was written.

In `libsync/serato_export.py`:

- `crate_tree`, `crate_catalog` and `read_crates` read crates. `make_export` turns them into rekordbox XML.

`stage_library` finds a song by its stored path, then by the file it leads to, then by accent form, then by a spelling
that differs only in case, if it is the same file. If Serato has one file twice, the oldest entry counts. Songs on
external drives are skipped (`outside_library_volume`). An empty field in the source leaves Serato's value as it is.

**Ownership:** the app saves what each crate it made looks like (`crate_identity`). If the DJ changed one, the sync
leaves it alone: `validate_ownership` stops a rekordbox sync, and `unchanged_crates` gives a playlist file or a set a
new crate.

## Connected to

- **Used by:** the [sync engine](sync-engine.md), which makes the copy and swaps it in.
- **Uses:** [Serato tags](serato-tags.md), through `libsync/engine.py, _review_audio`: it plans tags and finds the BPM
  of a locked grid while a song is staged.
- **Easy to confuse with:** `master.sqlite`, which `validate` refuses, and the
  [older Serato files](older-serato-files.md).

## If you change this

- **Affects:** every sync to Serato, "Send to Serato" with Serato DJ 4, the crate tree, and XML and M3U8 files made from
  Serato.
- **Affects:** saved ownership. With another number of columns in `crate_identity`, `complete_ownership` calls every
  older record damaged. With other columns but the same number, older crates look changed by the DJ.
- **Affects:** beat grids. The lock `is_beatgrid_locked` is in this database, and it decides whether a sync may replace
  a song's grid and BPM.
- **Does not affect:** the cues, which Serato keeps in the music files.

## Where it is used

| Place | What it does |
|---|---|
| Sync tab, "Send to Serato" | read and write through the engine |
| Serato DJ | must be closed for a write |

## See

- Source: [libsync/serato_library.py](../../../../libsync/serato_library.py),
  [libsync/serato_export.py](../../../../libsync/serato_export.py)
- Tests: [writing](../../../../tests/test_libsync_serato.py), [reading](../../../../tests/test_libsync_export.py)
