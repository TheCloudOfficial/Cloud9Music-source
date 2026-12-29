"""Every command in the menus, with its shortcut: one list for the menu bar (macapp.py), the page's keys and hints
(static/commands.js) and the Keyboard Shortcuts window.

A shortcut is written as modifiers, then the key: "cmd+shift+o", "shift+left", "s", ",". Only what someone changes is
saved, in the settings under "shortcuts": {command id: shortcut, or "" for none}.
"""
SEP = None

# menu -> its commands, in order: (id, title, default shortcut). A shortcut that ends in "!" can't be changed.
MENUS = [
    ("Cloud9Music", [("checkUpdates", "Check for Updates…", ""), SEP, ("settings", "Settings…", "cmd+,!")]),
    ("File", [("newSet", "New Set", "cmd+n"), ("openSongs", "Open Songs…", "cmd+o"),
              ("openFolder", "Open Folder…", "cmd+shift+o"), ("RECENT", "Open Recent", ""),
              ("buildFolder", "Build Set from a Folder…", ""), SEP,
              ("exportSet", "Export rekordbox Playlist", "cmd+e"), ("showFolder", "Show in Finder", "cmd+shift+r"), SEP,
              ("backUp", "Back Up…", ""), ("restore", "Restore from Backup…", "")]),
    ("Edit", [("undo", "Undo", "cmd+z!"), ("redo", "Redo", "cmd+shift+z!"), ("find", "Find…", "cmd+f")]),
    ("View", [("tabDownload", "Download", "cmd+1"), ("tabPlaylists", "Playlists", "cmd+2"),
              ("tabAnalyze", "Analyze & Prep", "cmd+3"), ("tabStems", "Stems", "cmd+4"),
              ("tabCatch", "Cloud Catch", "cmd+5"), ("tabSync", "Sync", "cmd+6"), SEP,
              ("history", "History", "cmd+y"), SEP,
              ("textBigger", "Bigger Text", "cmd+="), ("textSmaller", "Smaller Text", "cmd+-"),
              ("textNormal", "Normal Text", "cmd+0"), SEP,
              ("themeLight", "Light", ""), ("themeDark", "Dark", ""), ("themeAuto", "Match System", "")]),
    ("Track", [("play", "Play or Pause", "space"), SEP, ("prevTrack", "Previous Track", "up"),
               ("nextTrack", "Next Track", "down"), ("prevBar", "Back One Bar", "left"),
               ("nextBar", "Forward One Bar", "right"), ("prevPhrase", "Previous Phrase", "shift+left"),
               ("nextPhrase", "Next Phrase", "shift+right"), SEP, ("zoomIn", "Zoom In", "="), ("zoomOut", "Zoom Out", "-"),
               ("metronome", "Metronome", "c"), SEP, ("wave3band", "3-Band Waveform", ""),
               ("waveRgb", "RGB Waveform", ""), ("waveBlue", "Blue Waveform", "")]),
    ("Grid", [("snap", "Snap to Kick", "s"), ("beatHere", "Beat Here", "g"), ("bar1Here", "Bar 1 Here", "b"), SEP,
              ("earlier1", "1 ms Earlier", ","), ("later1", "1 ms Later", "."),
              ("earlier10", "10 ms Earlier", "shift+,"), ("later10", "10 ms Later", "shift+."), SEP,
              ("bar1Earlier", "Bar 1 One Beat Earlier", ""), ("bar1Later", "Bar 1 One Beat Later", ""),
              ("halfBeat", "Half a Beat Later", ""), ("bpmHalf", "Halve BPM", ""), ("bpmDouble", "Double BPM", ""), SEP,
              ("gridReset", "Reset Grid", ""), SEP,
              *[(f"cue{p}", f"Play Hot Cue {p}", str(i + 1)) for i, p in enumerate("ABCDEFGH")]]),
    ("Library", [("libRefresh", "Refresh rekordbox Library", ""), ("libChoose", "Choose a rekordbox Export…", ""), SEP,
                 ("sendRekordbox", "Send to rekordbox…", ""), ("undoRekordbox", "Undo Last rekordbox Send…", ""), SEP,
                 ("sendSerato", "Send to Serato…", ""), ("undoSerato", "Undo Last Serato Send…", ""), SEP,
                 ("syncCheck", "Check Changes", "")]),
    ("Help", [("help", "Cloud9Music Help", ""), ("shortcuts", "Keyboard Shortcuts…", ""), SEP, ("reportBug", "Report a Bug…", ""),
              ("sendFeedback", "Send Feedback…", ""), SEP, ("welcome", "Welcome to Cloud9Music", ""), ("news", "What's New", ""), SEP,
              ("privacy", "Privacy Policy", ""), ("credits", "Acknowledgements", "")]),
]
COMMANDS = {c[0]: {"id": c[0], "menu": menu, "title": c[1], "default": c[2].rstrip("!"), "fixed": c[2].endswith("!")}
            for menu, items in MENUS for c in items if c is not SEP and c[0] != "RECENT"}

MODS = ("ctrl", "alt", "shift", "cmd")
NAMED = ("space", "left", "right", "up", "down", "home", "end", "pageup", "pagedown", "delete",
         *[f"f{n}" for n in range(1, 13)])
# macOS's own, and the ones every Mac app shares
RESERVED = {"cmd+q": "Quit", "cmd+h": "Hide", "alt+cmd+h": "Hide Others", "cmd+w": "Close Window", "cmd+m": "Minimize",
            "cmd+x": "Cut", "cmd+c": "Copy", "cmd+v": "Paste", "cmd+a": "Select All", "ctrl+cmd+f": "Full Screen",
            "cmd+space": "Spotlight", "ctrl+cmd+space": "Emoji & Symbols", "cmd+`": "the next window",
            "shift+cmd+/": "the Help menu", "shift+cmd+3": "a screenshot", "shift+cmd+4": "a screenshot", "shift+cmd+5": "a screenshot"}


def clean(key) -> str | None:
    """The shortcut in its one spelling ("cmd+shift+o" -> "shift+cmd+o"), "" for none, None if it isn't one."""
    if key == "":
        return ""
    if not isinstance(key, str) or len(key) > 40:
        return None
    *mods, base = key.lower().split("+")
    if len(set(mods)) != len(mods) or any(m not in MODS for m in mods):
        return None
    if base not in NAMED and not (len(base) == 1 and base.isascii() and base.isprintable() and base != " "):
        return None
    return "+".join([m for m in MODS if m in mods] + [base])


for _c in COMMANDS.values():
    _c["default"] = clean(_c["default"])


def current(saved) -> dict:
    """{command id: shortcut} with the person's own choices in place. A saved line that isn't valid (or clashes) is
    left out, so a damaged settings file can't take the keys away."""
    keys = {i: c["default"] for i, c in COMMANDS.items()}
    mine = {i: clean(k) for i, k in (saved if isinstance(saved, dict) else {}).items()
            if i in COMMANDS and not COMMANDS[i]["fixed"] and clean(k) is not None and clean(k) not in RESERVED}
    keys |= mine
    seen: dict = {}
    for i in sorted(keys, key=lambda i: (not COMMANDS[i]["fixed"], i not in mine)):   # fixed first, then your own
        if keys[i] and keys[i] in seen:
            keys[i] = ""
        seen[keys[i]] = i
    return keys


def change(saved, cid: str, key, replace: bool = False) -> tuple[dict, str | None]:
    """Give a command a new shortcut. Returns (what to save, the id of the command already using it, or None).
    Raises ValueError with words for the person when the shortcut can't be used."""
    key = clean(key)
    c = COMMANDS.get(cid)
    if c is None or c["fixed"]:
        raise ValueError("That shortcut can't be changed.")
    if key is None:
        raise ValueError("Those keys can't be used. Try a letter, a number or an arrow, with or without ⌘, ⌥, ⌃ or ⇧.")
    if key in RESERVED:
        raise ValueError(f"The Mac uses those keys for {RESERVED[key]}. Try different ones.")
    keys = current(saved)
    other = next((i for i, k in keys.items() if key and k == key and i != cid), None)
    if other and COMMANDS[other]["fixed"]:
        raise ValueError(f"Those keys always mean {COMMANDS[other]['title']}. Try different ones.")
    if other and not replace:
        return {}, other
    keys[cid] = key
    if other:
        keys[other] = ""
    return {i: k for i, k in keys.items() if k != COMMANDS[i]["default"]}, None


def view(saved) -> list[dict]:
    keys = current(saved)
    return [c | {"key": keys[i]} for i, c in COMMANDS.items()]
