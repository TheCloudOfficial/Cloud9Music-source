# Code map of the library parts

What reads and writes rekordbox and Serato DJ libraries, Serato tags in music files, and playlist files.
Each part has a card: one page on how it works and what a change to it affects. The code is the source of truth.

| If you want to | Go to |
|---|---|
| change something, and see what else moves | [effects](effects/CONTEXT.md), which also has the rules to keep |
| know what the names mean, or how to keep this map right | [CONTEXT.md](CONTEXT.md) |
| see every card in one list | [the card list](objects/library/_index.md) |

| Part | Card | Code |
|---|---|---|
| reading a rekordbox library | [rekordbox reading](objects/library/rekordbox-reading.md) | `libsync/rekordbox_library.py`, `rekordbox.py` |
| writing analysis into rekordbox | [rekordbox send](objects/library/rekordbox-send.md) | `rbsend.py` |
| Serato DJ 4's `root.sqlite` | [Serato 4 library](objects/library/serato-4-library.md) | `libsync/serato_library.py`, `libsync/serato_export.py` |
| `database V2` and `.crate` files | [older Serato files](objects/library/older-serato-files.md) | `serato.py` |
| cues and beat grids inside music files | [Serato tags](objects/library/serato-tags.md) | `libsync/tags.py`, `seratotags.py` |
| review, write, undo, recover | [sync engine](objects/library/sync-engine.md) | `libsync/engine.py`, `libsync/safety.py` |
| M3U and XML, in and out | [playlist files](objects/library/playlist-files.md) | `libsync/playlist_files.py`, `libsync/m3u_export.py`, `libsync/xml_export.py` |
| routes, the worker and the page | [Sync tab](objects/library/sync-tab.md) | `synctab.py`, `static/sync.js` |
