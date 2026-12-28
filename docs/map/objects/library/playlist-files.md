Checked against the code on 2026-12-27.

# Playlist files

Reads M3U, M3U8, rekordbox XML and Apple Music XML files, and writes M3U8 and rekordbox XML.

## Why it works this way

Every file reader returns the same `libsync/model.py, Library`, so the engine handles a file like a DJ library. Files
come from anywhere, so their size and depth are limited, and a web address in one is never opened.

## How it works

- `libsync/playlist_files.py, read_any` picks the reader by file ending, then by the XML's first element.
- `libsync/playlist_files.py, read_playlist_file` reads M3U and rekordbox XML. `libsync/music_xml.py, read_music_xml`
  reads Apple Music XML.
- `libsync/sources.py, FileSource` gives a file's playlists stable ids. `libsync/sources.py, ListSource` does it for a
  set made in the app, which "Send to Serato" uses with Serato DJ 4.
- `libsync/m3u_export.py, write_playlists` writes M3U8, and never over a file.
- `libsync/xml_export.py, make_library_export` writes rekordbox XML from a file. From Serato it is
  `libsync/serato_export.py, make_export`.

`has_details` in `FileSource` is false for M3U, because its labels aren't real titles.

An M3U8 file lists cloud-only songs too, without opening them: `libsync/m3u_export.py, entry` only asks if the file is
there.

## Connected to

- **Used by:** the [sync engine](sync-engine.md).
- **Uses:** `beatgrid` from [Serato tags](serato-tags.md) for the grids in rekordbox XML.
- **Easy to confuse with:** `rekordbox.py, export_set`, which writes a set's XML and M3U8 for other tabs;
  `gridjobs.py, export_grids`, which writes Analyze & Prep's rekordbox XML; and `rekordbox.py, Library`, which reads
  rekordbox XML for other tabs.

## If you change this

- **Affects:** syncs from a file, and every XML or M3U8 file the Sync tab saves.
- **Affects:** crates from earlier syncs of a file and earlier sends of a set. Their ids come from
  `libsync/sources.py, _scoped` and the `key` of `FileSource` or `ListSource`. If those change, the next sync or "Send
  to Serato" makes new crates beside the old ones.
- **Does not affect:** a sync from rekordbox to Serato, or the exports of other tabs.

## Where it is used

| Place | What it does |
|---|---|
| Sync tab | picks the file to read, saves the new ones |
| "Send to Serato" with Serato DJ 4 | sends a set through `ListSource` |
| rekordbox | imports the XML when the DJ asks it to |

## See

- Source: [reading](../../../../libsync/playlist_files.py), [sources](../../../../libsync/sources.py),
  [M3U8](../../../../libsync/m3u_export.py), [XML](../../../../libsync/xml_export.py)
- Tests: [reading](../../../../tests/test_libsync_playlist_files.py),
  [writing](../../../../tests/test_libsync_export.py)
