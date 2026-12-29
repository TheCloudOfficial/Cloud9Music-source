Checked against the code on 2026-12-27.

# Older Serato files

`serato.py` reads and writes the `_Serato_` folders that Serato DJ used before version 4. It also has the two "send to
Serato" buttons outside the Sync tab: one for a crate, one for Analyze & Prep's results.

## Why it works this way

Older versions keep one library per drive: `database V2` and one `.crate` file per crate. Serato DJ 4 doesn't look at
them. So `serato.py, send_crate` checks for `root.sqlite` and uses the sync engine when it is there.

## How it works

All of these are in `serato.py`.

- `library_for` picks the drive's folder and the path form Serato stores. `_walk` and `_rec` read and write its records.
- `send_crate` writes one crate, after copying the files it changes.
- `_send_serato4` and `_undo_serato4` do the same through the engine. The send never writes tags and leaves the details
  of songs Serato already has, except a missing BPM on a song with a locked grid.
- `crates`, `all_songs` and `crate_files` read crates and songs for other tabs, from the older files only.
- `send_analysis` writes Analyze & Prep's cues, grids, BPM and key into songs. It notes what each song holds afterwards.
- `undo` takes back the newest send of either kind.

**What Undo checks:**

- An older crate: nothing. `_undo_files` copies the saved files back over any later change.
- An Analyze & Prep send: `_undo_analysis` compares each song with that note. A changed song stays, is named, and can be
  undone later. A send made by an older version has no note, so only its cues are compared.
- A Serato DJ 4 send: the engine's own checks.

## Connected to

- **Keeps:** `serato-backups` and `sent-serato.json` in the app's data folder.
- **Uses:** the [sync engine](sync-engine.md) for Serato DJ 4, and `seratotags.py`, described in
  [Serato tags](serato-tags.md).
- **Easy to confuse with:** the [Serato 4 library](serato-4-library.md).

## If you change this

- **Affects:** the crate routes (`app.py, api_serato_crate, api_serato_undo`), Analyze & Prep's Serato send and its Undo
  (`analyze_tab.py, send_serato, serato_undo`), and the crates it offers as a source (`analyze_tab.py, _items_for`).
- **Affects:** the energy rating test. It picks songs from `all_songs` (`ratetest.py, init`).
- **Affects:** the Sync tab's history, for `_send_serato4`: both use the same engine folder (`serato.py, _engine`). The
  Sync tab also waits while a send runs (`app.py, sending_to_serato`).
- **Does not affect:** what a sync started in the Sync tab writes. It never reads or writes the older files.

## Where it is used

| Place | What it does |
|---|---|
| Playlists and Download | send a crate, undo |
| Analyze & Prep | reads crates, sends cues, undoes |
| Energy rating test | reads the list of songs |

## See

- Source: [serato.py](../../../../serato.py)
- Tests: [older files](../../../../tests/test_serato.py), [Serato DJ 4](../../../../tests/test_serato4_crate.py),
  [sends and syncs together](../../../../tests/test_library_journeys.py)
