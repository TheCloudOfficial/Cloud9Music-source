"""The Mac side of the app window: closing, quitting, staying awake while work runs, and the menu bar.

- Closing the window hides it and the app keeps working; the Dock icon brings it back.
- Quit asks first when work is running, and waits while the app is writing to rekordbox, Serato or your files.
- The menus come from commands.py. The page runs every command (static/commands.js), so a menu item and its
  shortcut always do the same thing.

Everything here runs on the main thread unless it says otherwise. AppKit doesn't keep menu targets or delegates
alive by itself: _KEEP does.
"""
import json
import sys
import threading
import time

import AppKit
import objc
import Foundation
import WebKit
from PyObjCTools import AppHelper

import commands

_KEEP: dict = {}
AWAKE_EVERY = 2      # seconds between checks for running work


def web_view(window):
    """The page's own view inside pywebview's window."""
    def find(view):
        if view.isKindOfClass_(WebKit.WKWebView):
            return view
        for sub in view.subviews():
            if (hit := find(sub)) is not None:
                return hit
        return None
    w = window.native
    return find(w.contentView()) if w is not None else None


def run_js(window, script: str) -> None:
    """Run a script in the page without waiting for it. window.evaluate_js waits on the main thread, which a menu
    click is already using: it would hang the app."""
    if (web := web_view(window)) is not None:
        web.evaluateJavaScript_completionHandler_(script, None)


def ask(title: str, text: str, buttons: list[str]) -> int:
    """A Mac alert. Returns which button was pressed; the first is the default (Return)."""
    a = AppKit.NSAlert.alloc().init()
    a.setMessageText_(title)
    a.setInformativeText_(text)
    for b in buttons:
        a.addButtonWithTitle_(b)
    AppKit.NSApp.activateIgnoringOtherApps_(True)
    return a.runModal() - AppKit.NSAlertFirstButtonReturn


def in_words(work: dict) -> str:
    """{"download": 2, "stem split": 1} -> "2 downloads and 1 stem split"."""
    def many(name):
        return name[:-2] + "es" if name.endswith("sis") else name + "s"
    parts = [f"{n:,} {name if n == 1 else many(name)}" for name, n in work.items() if n]
    return " and ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)


def may_quit(server) -> bool:
    if server.writing():
        ask("Cloud9Music is saving", "It's writing to your music files or your rekordbox or Serato library right now. "
            "Try again when it's finished, so nothing is left half done.", ["OK"])
        return False
    work = in_words(server.running_work())
    return not work or ask("Quit while work is running?", f"Still going: {work}. Quitting stops that.",
                           ["Keep Working", "Quit Anyway"]) == 1


class C9AppDelegate(AppKit.NSObject):
    def applicationShouldTerminate_(self, _app):
        if not may_quit(_KEEP["server"]):
            return AppKit.NSTerminateCancel
        _KEEP["shutdown"]()          # ends the process: AppKit's own exit would leave the analysis workers behind
        return AppKit.NSTerminateNow

    def applicationShouldHandleReopen_hasVisibleWindows_(self, _app, visible):
        if not visible:
            show_window()
        return True

    def applicationDidBecomeActive_(self, _note):
        if _KEEP.pop("notified", False):              # you clicked the notification with the window closed
            show_window()

    def applicationSupportsSecureRestorableState_(self, _app):
        return True

    def applicationDockMenu_(self, _app):
        menu = AppKit.NSMenu.alloc().initWithTitle_("")
        for cid in ("newSet", "openFolder", "history"):
            _command_item(menu, commands.COMMANDS[cid], "")
        return menu

    def windowLeftFullScreen_(self, _note):
        if _KEEP.pop("hide_after_full_screen", False):
            _KEEP["window"].native.orderOut_(None)


# ------------------------------------------------------------ the menu bar
def _left_by_the_page(key_code: int, flags: int, item_key: str) -> bool:
    """A plain key the page chose not to use (Space on a button, say): not the menu's either. Return, Enter and Space
    also pick an item in a menu opened from the keyboard, and that has to work."""
    picks = key_code in (36, 76) or (key_code == 49 and item_key != " ")
    return not picks and not flags & (AppKit.NSEventModifierFlagCommand | AppKit.NSEventModifierFlagControl)


class C9MenuTarget(AppKit.NSObject):
    """Runs a command in the page, and says which items can be used right now (the page reports that: set_state)."""
    def run_(self, item):
        ev = AppKit.NSApp.currentEvent()
        if ev is not None and ev.type() == AppKit.NSEventTypeKeyDown and _left_by_the_page(
                ev.keyCode(), ev.modifierFlags(), str(item.keyEquivalent())):
            return
        cid, arg = item.representedObject()
        if not _KEEP["window"].native.isVisible():
            show_window()
        run_js(_KEEP["window"], f"window.C9Cmd && C9Cmd.run({json.dumps(str(cid))}, {json.dumps(arg and str(arg))})")

    def validateMenuItem_(self, item):
        cid = str(item.representedObject()[0])
        state = _KEEP.get("state") or {}
        item.setState_(AppKit.NSControlStateValueOn if cid in state.get("on", ()) else AppKit.NSControlStateValueOff)
        return cid in state.get("can", ())

    def menuNeedsUpdate_(self, menu):           # Open Recent
        menu.removeAllItems()
        for path in _KEEP["server"].load_settings().get("grid_folders", []):
            _item(menu, path.rstrip("/").rsplit("/", 1)[-1], "run:", "", self, ("openRecent", path)).setToolTip_(path)
        if not menu.numberOfItems():
            _item(menu, "No Folders Yet", None, "")


_KEYS = {"space": " ", "=": "+", "left": 0xF702, "right": 0xF703, "up": 0xF700, "down": 0xF701, "home": 0xF729, "end": 0xF72B,
         "pageup": 0xF72C, "pagedown": 0xF72D, "delete": 0x08} | {f"f{n}": 0xF703 + n for n in range(1, 13)}
_MODS = {"cmd": AppKit.NSEventModifierFlagCommand, "shift": AppKit.NSEventModifierFlagShift,
         "alt": AppKit.NSEventModifierFlagOption, "ctrl": AppKit.NSEventModifierFlagControl}


def _set_key(item, key: str) -> None:
    *mods, base = key.split("+")
    k = _KEYS.get(base, base)
    item.setKeyEquivalent_(chr(k) if isinstance(k, int) else k)
    item.setKeyEquivalentModifierMask_(sum(_MODS[m] for m in mods))


def _item(menu, title, action, key, target=None, what=None):
    item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, action, "")
    _set_key(item, key)
    item.setTarget_(target)
    item.setRepresentedObject_(what)
    menu.addItem_(item)
    return item


def _command_item(menu, c: dict, key: str):
    return _item(menu, c["title"], "run:", key, _KEEP["target"], (c["id"], None))


def build_menus() -> None:
    app, keys = AppKit.NSApp, commands.current(_KEEP["server"].load_settings().get("shortcuts"))
    target = _KEEP["target"] = C9MenuTarget.alloc().init()
    bar, sep, name = AppKit.NSMenu.alloc().initWithTitle_("Main"), AppKit.NSMenuItem.separatorItem, "Cloud9Music"
    menus, items = {}, {}

    def native(m, *rows):
        for row in rows:
            m.addItem_(sep()) if row is None else _item(m, *row)

    def add(m, rows):
        for row in rows:
            if row is commands.SEP:
                m.addItem_(sep())
            elif row[0] == "RECENT":
                sub = AppKit.NSMenu.alloc().initWithTitle_(row[1])
                sub.setDelegate_(target)
                _item(m, row[1], None, "").setSubmenu_(sub)
            else:
                items[row[0]] = _command_item(m, commands.COMMANDS[row[0]], keys[row[0]])

    table = dict(commands.MENUS)
    for title in ("Cloud9Music", "File", "Edit", "View", "Track", "Grid", "Library", "Window", "Help"):
        m = menus[title] = AppKit.NSMenu.alloc().initWithTitle_(title)
        rows = table.get(title, [])
        if title == "Cloud9Music":
            native(m, (f"About {name}", "orderFrontStandardAboutPanel:", ""), None)
            add(m, rows)
            services = AppKit.NSMenu.alloc().initWithTitle_("Services")
            native(m, None, ("Services", None, ""))
            m.itemArray().lastObject().setSubmenu_(services)
            app.setServicesMenu_(services)
            native(m, None, (f"Hide {name}", "hide:", "cmd+h"), ("Hide Others", "hideOtherApplications:", "alt+cmd+h"),
                   ("Show All", "unhideAllApplications:", ""), None, (f"Quit {name}", "terminate:", "cmd+q"))
        elif title == "Edit":
            add(m, [r for r in rows if r[0] != "find"])
            native(m, None, ("Cut", "cut:", "cmd+x"), ("Copy", "copy:", "cmd+c"), ("Paste", "paste:", "cmd+v"),
                   ("Select All", "selectAll:", "cmd+a"), None)
            add(m, [r for r in rows if r[0] == "find"])
        elif title == "Window":
            native(m, ("Minimize", "performMiniaturize:", "cmd+m"), ("Zoom", "performZoom:", ""), None,
                   ("Bring All to Front", "arrangeInFront:", ""))
            app.setWindowsMenu_(m)
        else:
            add(m, rows)
            if title == "File":
                native(m, None, ("Close Window", "performClose:", "cmd+w"))
            elif title == "View":
                native(m, None, ("Enter Full Screen", "toggleFullScreen:", "ctrl+cmd+f"))
            elif title == "Help":
                app.setHelpMenu_(m)
        top = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, None, "")
        top.setSubmenu_(m)
        bar.addItem_(top)
    _KEEP.update(items=items, menus=menus)
    app.setMainMenu_(bar)


def set_state(text: str) -> None:
    """From the page (any thread): {"can": [ids that can be used now], "on": [ids shown with a tick]}."""
    s = json.loads(text)
    _KEEP["state"] = {k: {str(i) for i in s.get(k, [])} for k in ("can", "on")}
    if opened := _KEEP.pop("opened", None):
        AppHelper.callAfter(open_paths, opened)


def refresh_keys() -> None:
    def apply():
        keys = commands.current(_KEEP["server"].load_settings().get("shortcuts"))
        for cid, item in _KEEP["items"].items():
            _set_key(item, keys[cid])
    AppHelper.callAfter(apply)


# ------------------------------------------------------------ closing, and staying awake
def show_window() -> None:
    AppKit.NSApp.activateIgnoringOtherApps_(True)
    _KEEP["window"].native.makeKeyAndOrderFront_(None)


def close_window() -> bool:
    """The red button and Close Window. False tells pywebview not to really close it: that would quit the app."""
    window, server = _KEEP["window"], _KEEP["server"]
    run_js(window, "window.dispatchEvent(new Event('c9:hide'))")      # playback stops with the window
    if server.running_work() and not server.load_settings().get("close_note_shown"):
        server.save_settings(server.load_settings() | {"close_note_shown": True})
        ask("Cloud9Music keeps working", "Closing the window doesn't stop your downloads or analysis. Click the Dock icon to "
            "bring the window back, or choose Quit to stop.", ["OK"])
    w = window.native
    if w.styleMask() & AppKit.NSWindowStyleMaskFullScreen:             # hiding it there would leave an empty black screen
        _KEEP["hide_after_full_screen"] = True
        w.toggleFullScreen_(None)
    else:
        w.orderOut_(None)
    return False


# ------------------------------------------------------------ done: a notification, and a bar on the Dock icon meanwhile
LONG = 30        # seconds: anything quicker isn't worth a notification
DONE = {"download": "Your downloads have finished", "song analysis": "Your song analysis has finished",
        "stem split": "Your stem split has finished", "set scan": "Your set scan has finished",
        "library sync": "The Sync tab has finished"}


class Watch:
    """What to show while work runs, from how much is left each time it's asked."""
    def __init__(self):
        self.since, self.total, self.left = {}, 0.0, 0.0

    def step(self, work: dict, left: float, now: float) -> tuple[list[str], float | None]:
        """(kinds of long work that just ended, how far along it all is from 0 to 1, or None when nothing runs)"""
        ended = [k for k, t in self.since.items() if k not in work and now - t >= LONG]
        self.since = {k: self.since.get(k, now) for k in work if k in DONE}
        if not self.since:
            self.total = self.left = 0.0
            return ended, None
        self.total += max(0.0, left - self.left)       # more was added meanwhile
        self.left = left
        return ended, (1 - left / self.total if self.total else 0.0)


class C9DockView(AppKit.NSView):
    def drawRect_(self, _rect):
        b = self.bounds()
        AppKit.NSApp.applicationIconImage().drawInRect_(b)
        w, h = b.size.width, b.size.height
        for frac, color in ((1.0, AppKit.NSColor.colorWithWhite_alpha_(0, .65)), (_KEEP.get("dock") or 0, AppKit.NSColor.whiteColor())):
            color.setFill()
            bar = ((w * .12, h * .1), (max(h * .08, w * .76 * frac), h * .08))
            AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(bar, h * .04, h * .04).fill()


def _show_dock(frac: float | None) -> None:
    if frac == _KEEP.get("dock"):
        return
    _KEEP["dock"] = frac
    tile = AppKit.NSApp.dockTile()
    if frac is None:
        tile.setContentView_(None)
    elif tile.contentView() is None:
        tile.setContentView_(C9DockView.alloc().initWithFrame_(((0, 0), tile.size())))
    tile.display()


def _notify(text: str) -> None:
    """A Mac notification. macOS asks once whether it may, the first time there's something to say."""
    if AppKit.NSApp.isActive() and _KEEP["window"].native.isVisible():
        return                                             # you're looking at it
    if not AppKit.NSBundle.mainBundle().bundleIdentifier() or not getattr(sys, "frozen", False):
        print(f"Notification: {text}")                     # run from the source folder: macOS only takes them from an app
        return
    objc.loadBundle("UserNotifications", {}, "/System/Library/Frameworks/UserNotifications.framework", scan_classes=False)
    for selector, args in ((b"requestAuthorizationWithOptions:completionHandler:", (b"Z", b"@")),
                           (b"addNotificationRequest:withCompletionHandler:", (b"@",))):
        objc.registerMetaDataForSelector(b"UNUserNotificationCenter", selector, {"arguments": {3: {"callable": {
            "retval": {"type": b"v"}, "arguments": dict(enumerate([{"type": b"^v"}] + [{"type": t} for t in args]))}}}})
    center = objc.lookUpClass("UNUserNotificationCenter").currentNotificationCenter()

    def problem(err):
        if err is not None:
            print(f"Couldn't show a notification: {err.localizedDescription()}")

    def allowed(yes, err):                                 # on a thread of macOS's own: an error here would end the app
        try:
            if not yes:
                return problem(err)
            note = objc.lookUpClass("UNMutableNotificationContent").alloc().init()
            note.setTitle_("Cloud9Music")
            note.setBody_(text)
            center.addNotificationRequest_withCompletionHandler_(
                objc.lookUpClass("UNNotificationRequest").requestWithIdentifier_content_trigger_(text, note, None), problem)
            _KEEP["notified"] = True
        except Exception as e:  # noqa: BLE001
            print(f"Couldn't show a notification: {e!r}")
    center.requestAuthorizationWithOptions_completionHandler_(4, allowed)       # 4: alerts, no sound or badge


# ------------------------------------------------------------ songs opened from Finder or dropped on the Dock icon
def open_paths(paths: list[str]) -> None:
    """Main thread. Kept until the page is ready when opening them is what started the app."""
    if not _KEEP.get("state"):
        _KEEP.setdefault("opened", []).extend(paths)
        return
    show_window()
    run_js(_KEEP["window"], f"window.c9Open({json.dumps(paths)})")


def _open_urls(self, _app, urls) -> None:
    open_paths([str(u.path()) for u in urls if u.isFileURL()])


def catch_opened(view_class) -> None:
    """Before the app starts: macOS hands over the songs it was opened with before our own delegate is in place."""
    for cls in (view_class.AppDelegate, C9AppDelegate):
        objc.classAddMethods(cls, [objc.selector(_open_urls, selector=b"application:openURLs:", signature=b"v@:@@")])


def _stay_awake(server) -> None:
    """While work runs, the Mac doesn't fall asleep by itself and macOS doesn't slow the app down because its window
    is closed. The screen can still turn off. Also keeps the Dock bar going and says when long work is done. Runs in
    its own thread."""
    info, held, watch = Foundation.NSProcessInfo.processInfo(), None, Watch()
    while True:
        try:
            busy = bool(server.running_work(background=True)) or server.writing()
            ended, frac = watch.step(server.running_work(), server.work_left(), time.monotonic())
        except Exception as e:  # noqa: BLE001 - a list that changed while it was counted: look again next time
            print(f"Couldn't check for running work: {type(e).__name__}")
            busy = held is not None
        else:
            AppHelper.callAfter(_show_dock, None if frac is None else round(frac, 2))
            for kind in ended:
                AppHelper.callAfter(_notify, DONE[kind])
        if busy and held is None:
            held = info.beginActivityWithOptions_reason_(Foundation.NSActivityUserInitiated, "Downloading or analyzing music")
        elif not busy and held is not None:
            info.endActivity_(held)
            held = None
        time.sleep(AWAKE_EVERY)


def install(window, server, shutdown) -> None:
    """Once, when the window is first shown (any thread)."""
    def apply():
        if "delegate" in _KEEP:
            return
        d = C9AppDelegate.alloc().init()
        _KEEP.update(window=window, server=server, shutdown=shutdown, delegate=d)
        AppKit.NSApp.setDelegate_(d)
        AppKit.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            d, "windowLeftFullScreen:", AppKit.NSWindowDidExitFullScreenNotification, window.native)
        window.events.closing += close_window
        AppKit.NSWindow.setAllowsAutomaticWindowTabbing_(False)       # one window: no Show Tab Bar in the View menu
        build_menus()
        window.native.setFrameAutosaveName_("Cloud9Music")            # size and place, as you left them
        threading.Thread(target=_stay_awake, args=(server,), daemon=True).start()
    AppHelper.callAfter(apply)
