# How to use and keep this map

Start at [effects](effects/CONTEXT.md) for a change, or at one card to understand a part. Then open the code it names.
A reference such as `libsync/engine.py, _restore` is a file, from the top of the repository, and a name to search for
in it. In an HTML file the name is an element's `id` or an input's `name`.

## Names that are easy to mix up

| Name | Meaning |
|---|---|
| Sync | The Sync tab. It runs on `libsync/`, which knows nothing about Flask or the rest of the app. |
| Send | An older button elsewhere in the app. "Send" to rekordbox is `rbsend.py`, to Serato is `serato.py`. |
| `Library` | In `libsync/model.py, Library`, a plain set of tracks and playlists. The rekordbox and file readers make one, and so does `read_crates` for Serato. `stage_library`, `write_playlists` and `make_library_export` take one. `make_export` (Serato to XML) and `rbsend.py` don't use it. `rekordbox.py, Library` is another class, for XML exports. |
| Serato library | `root.sqlite` for Serato DJ 4. `database V2` and `Subcrates/` for older versions. |
| review | What `libsync/engine.py, preview` makes: private copies and a report. Nothing real is written. |
| job | In `synctab.py`, one task for the worker. In the engine, a folder with one review and its Undo. |
| cloud-only | macOS lists the file, but its data isn't on this Mac. Opening it would download it. |
| stamp, fingerprint | A file's size, dates, inode and drive (`libsync/safety.py, stat_stamp`). A fingerprint adds SQLite's side files (`libsync/safety.py, fingerprint`). |

## Two sets of rules

`libsync/` keeps all the rules in [effects](effects/CONTEXT.md). The Analyze & Prep sends and the older Serato files
came first and keep fewer. Each card says which.

## Keeping it right

- The date at the top of a card is when it was last checked against the code. If you change code that a card names,
  update the card in the same commit. If the code and a card disagree, the code is right.
- Name functions, classes and constants, never line numbers. When you rename one, search this folder for the old name.
- When you add or rename a card, change the [card list](objects/library/_index.md) and the table in
  [AGENTS.md](AGENTS.md) too.
