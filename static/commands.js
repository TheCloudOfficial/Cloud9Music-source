// Every command in the menus and every shortcut. commands.py holds the list (names, keys); this file says what each one
// does and when it can be used. The Mac menus call C9Cmd.run, so a menu item, its shortcut and its button do the same.
// The page gets each key first: one it uses never reaches the menu, so nothing runs twice.
window.C9Cmd = (() => {
  const seen = (e) => e && !e.disabled && !e.closest("[inert]") && e.checkVisibility();
  const vis = (s) => { const e = $(s); return seen(e) ? e : null; };
  const tab = () => $(".apphead .tabs button.on").dataset.tab;
  const go = (name) => { if (tab() !== name) $(`[data-tab="${name}"]`).click(); };
  const blocked = () => document.body.classList.contains("hist-open") || !!$("dialog[open]");
  const typing = (e) => !!e && (e.isContentEditable || /INPUT|SELECT|TEXTAREA/.test(e.tagName) && !["checkbox", "radio"].includes(e.type));
  const player = () => !$("#gp").hidden;
  const inText = () => typing(document.activeElement) && !document.activeElement.closest("#gp");   // in the player, ⌘Z is always the grid's
  // One analysis on screen has that button: with two open, press it on the one you mean.
  const only = (act) => { const b = [...document.querySelectorAll(`#an-batches [data-act="${act}"]`)].filter(seen); return b.length === 1 ? b[0] : null; };

  const button = (find) => ({ can: () => !!find(), run: () => find()?.click() });
  const gp = (act) => ({ can: () => GridPlayer.can(act), run: () => GridPlayer.act(act) });
  const show = (name) => ({ run: () => go(name), on: () => tab() === name });
  const wave = (mode) => ({ can: player, on: () => $("#gp-mode").value === mode,
    run: () => { $("#gp-mode").value = mode; $("#gp-mode").dispatchEvent(new Event("change")); } });
  const theme = (t) => ({ run: () => setTheme(t), on: () => themeChoice === t });

  const sizes = () => [...document.querySelectorAll("input[name=text-size]")];
  const sizeAt = () => sizes().findIndex((r) => r.checked);
  const text = (to) => ({ can: () => { const n = to(sizeAt()); return n !== sizeAt() && n >= 0 && n < sizes().length; },
                          run: () => sizes()[to(sizeAt())].click() });
  const findBox = () => vis("#s-addq") || vis("#m-q") || vis("#an-pl-q") || vis("#sy-q")
    || [...document.querySelectorAll(".in-search input")].find(seen);
  const chooser = () => [...document.querySelectorAll("[data-choose]")].find(seen);
  const edits = () => player() ? GridPlayer : !$("#tab-playlists").hidden ? C9Sets : null;
  const history = { download: "downloads", playlists: "sets", analyze: "downloads", stems: "stems", setid: "catch" };
  const openSettings = () => { go("download"); $("#settings").classList.add("open"); $("#settings").scrollIntoView({ block: "start" }); };
  const report = (id) => ({ can: () => !$("#help-us").hidden, run: () => { openSettings(); $(id).click(); $("#fb-form").scrollIntoView({ block: "center" }); } });

  const DO = {
    settings: { run: () => { openSettings(); $("#browser").focus({ preventScroll: true }); } },
    newSet: { run: () => { go("playlists"); $("#b-type").focus(); $("#tab-playlists").scrollIntoView(); } },
    openSongs: button(chooser),
    openFolder: { run: () => { go("analyze"); C9Analyze.pickFolder(); } },
    openRecent: { run: (path) => { go("analyze"); C9Analyze.pickFolder(path); } },
    buildFolder: { run: () => { go("analyze"); $("#an-build").click(); } },
    exportSet: button(() => vis("#s-export")),
    showFolder: { run: () => $({ analyze: "#an-open-exports", stems: "#st-open" }[tab()] || "#open").click() },
    backUp: { can: () => !C9Backup.busy, run: () => C9Backup.make() }, restore: { run: () => C9Backup.open() },
    undo: { can: () => inText() || !!edits()?.canUndo, run: () => inText() ? document.execCommand("undo") : edits().undo() },
    redo: { can: () => inText() || !!edits()?.canRedo, run: () => inText() ? document.execCommand("redo") : edits().redo() },
    find: { can: () => !!findBox(), run: () => { const b = findBox(); b.focus(); b.select(); } },
    tabDownload: show("download"), tabPlaylists: show("playlists"), tabAnalyze: show("analyze"),
    tabStems: show("stems"), tabCatch: show("setid"), tabSync: show("sync"),
    history: { run: () => C9History.open(history[tab()]) },
    textBigger: text((n) => n + 1), textSmaller: text((n) => n - 1), textNormal: text(() => 0),
    themeLight: theme("light"), themeDark: theme("dark"), themeAuto: theme("auto"),
    play: gp("play"), prevTrack: gp("prev"), nextTrack: gp("next"), prevBar: gp("pbar"), nextBar: gp("nbar"),
    prevPhrase: gp("pphrase"), nextPhrase: gp("nphrase"), zoomIn: gp("zin"), zoomOut: gp("zout"),
    metronome: { can: player, on: () => $("#gp-clickbox").checked, run: () => $("#gp-clickbox").click() },
    wave3band: wave("3band"), waveRgb: wave("rgb"), waveBlue: wave("blue"),
    snap: gp("snap"), beatHere: gp("beathere"), bar1Here: gp("bar1"), earlier1: gp("n-1"), later1: gp("n1"),
    earlier10: gp("n-10"), later10: gp("n10"), bar1Earlier: gp("bar1-"), bar1Later: gp("bar1+"), halfBeat: gp("shift"),
    bpmHalf: gp("half"), bpmDouble: gp("double"), gridReset: gp("reset"),
    ...Object.fromEntries([..."ABCDEFGH"].map((p) => [`cue${p}`, gp(`cue${p}`)])),
    libRefresh: { run: () => { go("playlists"); C9Sets.library("refresh"); } },
    libChoose: { run: () => { go("playlists"); C9Sets.library("choose"); } },
    sendRekordbox: button(() => only("send")), undoRekordbox: button(() => only("undo")),
    sendSerato: { can: () => !!(only("send-serato") || vis("#s-serato")), run: () => {
      if (only("send-serato")) return only("send-serato").click();
      if (confirm("Send this set to Serato DJ as a crate?\n\nSerato DJ must be closed while this runs. To undo it, do that before you open Serato DJ again.")) vis("#s-serato")?.click();
    } },
    undoSerato: button(() => only("undo-serato")),
    syncCheck: button(() => vis("#sy-go")),
    shortcuts: { run: () => openShortcuts() },
    help: { run: () => C9Help.open("help") }, news: { run: () => C9Help.open("news") },
    privacy: { run: () => C9Help.open("privacy") }, credits: { run: () => C9Help.open("credits") }, welcome: { run: () => C9Help.welcome() },
    checkUpdates: { can: () => C9Help.updates, run: () => C9Help.checkUpdates() },
    reportBug: report("#fb-bug"), sendFeedback: report("#fb-idea"),
  };
  const can = (id) => !blocked() && !!DO[id] && (!DO[id].can || !!DO[id].can());
  const run = (id, arg) => { if (can(id)) DO[id].run(arg); };

  // ------------------------------------------------------------ keys
  let list = [], byKey = {}, recording = null;
  const HOLD = /^(undo|redo|zoom|earlier|later|(prev|next)(Track|Bar|Phrase)|text(Big|Small))/;   // held down, these keep going; the rest run once
  const CODES = { Space: "space", ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down", Home: "home", End: "end",
    PageUp: "pageup", PageDown: "pagedown", Backspace: "delete", Delete: "delete", Equal: "=", NumpadAdd: "=", Minus: "-",
    NumpadSubtract: "-", Comma: ",", Period: ".", Slash: "/", Semicolon: ";", Quote: "'", BracketLeft: "[", BracketRight: "]",
    Backslash: "\\", Backquote: "`" };
  function keyOf(e) {
    let k = CODES[e.code] || /^Digit(\d)$/.exec(e.code)?.[1] || /^Numpad(\d)$/.exec(e.code)?.[1] || (/^F\d+$/.test(e.code) ? e.code.toLowerCase() : "");
    if (!k) k = e.altKey ? /^Key([A-Z])$/.exec(e.code)?.[1].toLowerCase() || "" : e.key.length === 1 ? e.key.toLowerCase() : "";
    if (!k) return "";
    const plus = k === "=" && e.shiftKey;                    // + needs Shift on most keyboards: the same key as =
    return [e.ctrlKey && "ctrl", e.altKey && "alt", e.shiftKey && !plus && "shift", e.metaKey && "cmd", k].filter(Boolean).join("+");
  }
  const LOOK = { ctrl: "⌃", alt: "⌥", shift: "⇧", cmd: "⌘", space: "Space", left: "←", right: "→", up: "↑", down: "↓", home: "Home",
    end: "End", pageup: "Page Up", pagedown: "Page Down", delete: "⌫", "=": "+", "-": "−" };
  const pretty = (key) => key.split("+").map((k) => LOOK[k] || k.toUpperCase()).join("");
  const keyFor = (id) => list.find((c) => c.id === id)?.key || "";

  document.addEventListener("keydown", (e) => {
    if (e.defaultPrevented || recording) return;
    const key = keyOf(e), id = byKey[key];
    if (!id || ((typing(e.target) || e.target.type === "radio") && !/cmd|ctrl/.test(key))) return;   // arrows move between radio choices
    if (key === "space" && e.target.closest?.("button:not(.an-play), a, summary, input:not(#gp-clickbox)")) return;   // Space presses what has the focus
    if (e.repeat && !HOLD.test(id)) { e.preventDefault(); return; }
    if (!can(id)) return;
    e.preventDefault(); run(id);
  });

  // Hints on buttons: data-tip="Play / pause {play}" becomes "Play / pause (Space)", with the key you chose.
  function hint(template) { return template.replace(/ ?\{(\w+)\}/g, (_, id) => (keyFor(id) ? ` (${pretty(keyFor(id))})` : "")); }
  const hints = () => document.querySelectorAll("[data-tip]").forEach((e) => { e.title = hint(e.dataset.tip); });

  function take(commands) {
    list = commands;
    byKey = Object.fromEntries(list.filter((c) => c.key).map((c) => [c.key, c.id]));
    hints();
  }

  // ------------------------------------------------------------ the Mac menus: which items can be used, which are ticked
  let told = "";
  function tell(again) {
    const f = window.pywebview?.api?.menu_state;
    if (!f || !list.length) return;
    const now = JSON.stringify({ can: Object.keys(DO).filter(can), on: Object.keys(DO).filter((id) => DO[id].on?.()) });
    if (now !== told || again === true) { told = now; f(now); }
  }
  setInterval(tell, 500);
  for (const ev of ["click", "keyup", "focusin"]) document.addEventListener(ev, () => setTimeout(tell, 30));
  window.addEventListener("pywebviewready", () => tell(true));

  // ------------------------------------------------------------ the Keyboard Shortcuts window
  const dlg = $("#keys"), rows = $("#keys-list"), msg = $("#keys-msg");
  function draw() {
    let menu = "";
    rows.innerHTML = list.map((c) => `${c.menu !== menu ? `<h3>${esc(menu = c.menu)}</h3>` : ""}
      <div class="key-row"><span>${esc(c.title.replace("…", ""))}</span>
        ${c.fixed ? `<kbd title="The same in every Mac app">${esc(pretty(c.key))}</kbd>`
          : `<button class="link" data-reset="${c.id}" ${c.key === c.default ? "hidden" : ""} aria-label="Reset ${esc(c.title)}">Reset</button>
             <button data-key="${c.id}" aria-label="${esc(c.title)}: ${c.key ? esc(pretty(c.key)) : "no shortcut"}. Change">${c.key ? esc(pretty(c.key)) : "None"}</button>`}</div>`).join("");
  }
  function openShortcuts() { msg.textContent = ""; draw(); dlg.showModal(); }
  function stopRecording() { if (!recording) return; recording = null; draw(); }
  async function save(body, focus) {
    const r = await fetch("/api/shortcuts", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    recording = null;
    if (j.commands) { take(j.commands); window.pywebview?.api?.menu_keys?.(); }
    draw();
    if (j.taken) {
      msg.innerHTML = `${esc(pretty(body.key ?? list.find((c) => c.id === body.reset).default))} is already used for <b>${esc(j.taken.replace("…", ""))}</b>.
        <button data-take>Use it here instead</button> <button class="link" data-leave>Keep it there</button>`;
      msg.querySelector("[data-take]").onclick = () => save({ ...body, replace: true }, focus);
      msg.querySelector("[data-leave]").onclick = () => { msg.textContent = ""; rows.querySelector(`[data-key="${focus}"]`)?.focus(); };
      msg.querySelector("[data-take]").focus();
      return;
    }
    msg.textContent = r.ok ? "" : j.error || "Couldn't save that. Try again.";
    if (focus) rows.querySelector(`[data-key="${focus}"]`)?.focus();
  }
  rows.onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.reset) return save({ reset: b.dataset.reset }, b.dataset.reset);
    stopRecording();
    recording = b.dataset.key;
    const now = rows.querySelector(`[data-key="${recording}"]`);
    now.textContent = "Press the new keys…"; now.classList.add("on"); now.focus();
    msg.textContent = "Esc keeps the old ones. Delete leaves it with no shortcut.";
  };
  $("#keys-reset").onclick = () => { if (confirm("Put every shortcut back to how it came?")) save({ reset: "all" }); };
  $("#keys-close").onclick = () => dlg.close();
  $("#keys-open").onclick = openShortcuts;
  dlg.addEventListener("close", () => { recording = null; });
  window.addEventListener("keydown", (e) => {              // while recording, nothing else sees the keys
    if (!recording) return;
    if (/^(Meta|Shift|Alt|Control|CapsLock)/.test(e.key)) return;
    e.preventDefault(); e.stopImmediatePropagation();
    if (e.key === "Escape" || e.key === "Tab") { const id = recording; msg.textContent = ""; stopRecording(); rows.querySelector(`[data-key="${id}"]`)?.focus(); return; }
    const id = recording, key = keyOf(e);
    save({ id, key: key === "delete" ? "" : key || "?" + e.key }, id);
  }, true);

  api("/api/shortcuts").then((r) => { take(r.commands); tell(); }).catch(() => hints());
  return { run, can, hint, ids: Object.keys(DO) };
})();
