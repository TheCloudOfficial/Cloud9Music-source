// Analyze tab player: listen to an analyzed track, see its beat grid, bars, phrases and vocals on a
// rekordbox-style colour waveform, and correct the grid. A dock at the bottom of the window, outside the batch
// list (which redraws while batches run), so playback carries on.
//
// Playback is Web Audio: the whole track is decoded into memory, so seeking is instant and the metronome
// click runs on the same clock as the music. The zoomed waveform is drawn once into tiles that are slid into
// place each frame. Everything is shown on the analysis's timeline; the browser's decoding of the file is
// lined up with it on load (decoders can start a file a few ms apart).
//
// Keys while it's open: Space play / pause · ← → one bar (Shift: one phrase) · ↑ ↓ previous / next track
// · + − zoom · C metronome · , . grid 1 ms earlier / later (Shift: 10 ms) · G nearest beat to the playhead
// · S snap to kick (again to keep it, Esc to drop it) · B bar 1 here · ⌘Z undo · Esc close. Phrases: drag the line between two colours in either phrase bar
// (snaps to bar 1s; hold Option for any beat).
// Drag the zoomed waveform to pull the track along (it plays on when you let go); click to jump there.
// Hot cues: pads A–H under the controls. Click a pad to play from its cue (an empty pad puts a cue on the bar
// nearest the playhead); drag a cue's flag on the waveform to move it (snaps to bars; Option: any beat); the
// editor under the pads renames, recolours or deletes the selected cue. Keys 1–8 play pads A–H.
// Hot cue loops: "Loop" in the editor turns a cue into a loop of any length (beat presets, a typed number of
// beats such as 3 or 1.5, or an end placed at the playhead / dragged anywhere). A loop pad plays the loop over
// and over; click the pad again (or seek outside it) to let the track run on.
window.GridPlayer = (() => {
  const P = { items: [], bid: null, i: -1, t: null, wave: null, buf: null, lag: 0, beats: [], grid: null,
              zoom: 8, click: false, ctx: null, gain: null, src: null, playing: false, pos: 0, startCtx: 0,
              startPos: 0, sched: 0, raf: 0, over: null, tiles: new Map(), tileKey: "", undo: [], redo: [], saveT: 0,
              infoHTML: "", load: 0, onEdited: null, drag: null, hover: null, phraseT: 0,
              cueT: 0, cueSel: null, cueDrag: null, palette: [], loop: null, scrub: null, mode: "3band", snap: null };
  const PADS = "ABCDEFGH";
  const ZOOMS = [1, 2, 4, 8, 16, 32, 64];
  const TW = 1024;                                     // tile width, device pixels
  const KIND = { Intro: "#305aff", Up: "#c98500", Chorus: "#d62a2a", Down: "#0090c4", Outro: "#7a52c4" };
  const BANDS = [["low", "#2053d9", 1], ["mid", "#f2aa3c", 0.85], ["high", "#ffffff", 0.6]];   // 3-Band: colour, height
  const fmt = (s) => { s = Math.max(0, s || 0); return `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`; };
  const bpmTxt = (b) => Number(b).toFixed(2).replace(/\.?0+$/, "");

  // ------------------------------------------------------------ dock
  const dock = document.createElement("div");
  dock.id = "gp";
  dock.hidden = true;
  dock.innerHTML = `
    <div class="gp-top">
      <div class="gp-title"><b id="gp-t"></b><span id="gp-a"></span></div>
      <div class="gp-info" id="gp-info"></div>
      <button class="link gp-x" id="gp-x" title="Close (Esc)" aria-label="Close the player">✕</button>
    </div>
    <canvas id="gp-zoom" data-h="150"></canvas>
    <canvas id="gp-over" data-h="58"></canvas>
    <div class="gp-ctl">
      <button data-gp="prev" data-tip="Previous track {prevTrack}" aria-label="Previous track">⏮</button>
      <button data-gp="pphrase" data-tip="Previous phrase {prevPhrase}" aria-label="Previous phrase">⇤</button>
      <button data-gp="pbar" data-tip="Back one bar {prevBar}">−1 bar</button>
      <button data-gp="play" class="primary gp-play" data-tip="Play / pause {play}" aria-label="Play or pause">▶</button>
      <button data-gp="nbar" data-tip="Forward one bar {nextBar}">+1 bar</button>
      <button data-gp="nphrase" data-tip="Next phrase {nextPhrase}" aria-label="Next phrase">⇥</button>
      <button data-gp="next" data-tip="Next track {nextTrack}" aria-label="Next track">⏭</button>
      <span class="gp-sep"></span>
      <button data-gp="zin" data-tip="Zoom in {zoomIn}" aria-label="Zoom in">＋</button><span id="gp-zoomtxt"></span><button data-gp="zout" data-tip="Zoom out {zoomOut}" aria-label="Zoom out">－</button>
      <span class="gp-sep"></span>
      <label class="gp-mode" title="How the waveform is colored">Waveform
        <select id="gp-mode"><option value="3band">3-Band</option><option value="rgb">RGB</option><option value="blue">Blue</option></select></label>
      <span class="gp-sep"></span>
      <label class="check gp-click" data-tip="A click on every beat (higher on bar 1), to hear whether the grid sits on the kicks {metronome}">
        <input type="checkbox" id="gp-clickbox"> Metronome</label>
      <span class="gp-status" id="gp-status" role="status"></span>
      <span class="spacer"></span>
      <button data-gp="tools" id="gp-tools" title="Show or hide the grid and hot cue controls"></button>
    </div>
    <div class="gp-ctl gp-edit">
      <span class="gp-lbl">Grid</span>
      <button data-gp="n-10" data-tip="Whole grid 10 ms earlier {earlier10}">−10 ms</button>
      <button data-gp="n-1" data-tip="Whole grid 1 ms earlier {earlier1}">−1</button>
      <button data-gp="n1" data-tip="Whole grid 1 ms later {later1}">+1</button>
      <button data-gp="n10" data-tip="Whole grid 10 ms later {later10}">+10 ms</button>
      <button data-gp="shift" title="Whole grid half a beat later, for a grid that sits between the kicks">+½ beat</button>
      <span class="gp-sep"></span>
      <span class="gp-lbl">BPM</span>
      <button data-gp="b-" title="BPM −0.01 (the beat at the playhead stays put)">−.01</button>
      <input id="gp-bpm" type="number" step="0.01" min="40" max="499" title="Type a BPM and press Enter" aria-label="BPM">
      <button data-gp="b+" title="BPM +0.01 (the beat at the playhead stays put)">+.01</button>
      <button data-gp="half" title="Half the BPM">÷2</button>
      <button data-gp="double" title="Double the BPM">×2</button>
      <span class="gp-sep"></span>
      <button data-gp="snap" id="gp-snap" data-tip="Find the kick nearest the playhead and show where the beat would land {snap}. Press again to keep it. Zoom in to see it up close.">Snap to kick</button>
      <button data-gp="beathere" data-tip="Move the grid so the nearest beat is exactly at the playhead {beatHere}. Pause on a kick first.">Beat here</button>
      <span class="gp-sep"></span>
      <span class="gp-group">
      <button data-gp="bar1-" title="Bar 1 one beat earlier (the beats stay where they are)" aria-label="Bar 1 one beat earlier">−1 beat</button>
      <button data-gp="bar1" data-tip="Make the beat nearest the playhead bar 1 {bar1Here}">Bar 1 here</button>
      <button data-gp="bar1+" title="Bar 1 one beat later (the beats stay where they are)" aria-label="Bar 1 one beat later">+1 beat</button>
      </span>
      <span class="gp-sep"></span>
      <span class="gp-group">
      <button data-gp="undo" data-tip="Undo {undo}">Undo</button>
      <button class="link" data-gp="reset" title="Back to the analyzed grid">Reset grid</button>
      <button class="link" data-gp="resetph" title="Back to the worked-out phrases">Reset phrases</button>
      </span>
    </div>
    <div class="gp-ctl gp-cues">
      <span class="gp-lbl">Hot cues</span>
      <div class="gp-pads" id="gp-pads" role="group" aria-label="Hot cues A to H"></div>
      <button class="link" data-gp="autocues" title="Put back the automatic hot cues for this track">Auto cues</button>
      <span class="hint gp-cuehint" id="gp-cuehint"></span>
    </div>
    <div class="gp-cue-ed" id="gp-cue-ed" hidden>
      <b id="gp-ce-pad"></b>
      <input id="gp-ce-name" maxlength="24" placeholder="Name (shows on the CDJ)" aria-label="Cue name">
      <div class="gp-swatches" id="gp-ce-colors" role="radiogroup" aria-label="Cue color"></div>
      <button data-gp="cuehere" title="Move this cue to the bar nearest the playhead (Option: the nearest beat)">Move to playhead</button>
      <button data-gp="cuedel" title="Delete this cue">Delete</button>
      <div class="gp-loop-row">
        <button data-gp="looptoggle" id="gp-ce-loop" aria-pressed="false" title="Make this cue a loop, or a plain cue again">↻ Loop</button>
        <span class="gp-loop-ctl" id="gp-ce-loopctl">
          <span class="gp-loop-presets" id="gp-ce-presets"></span>
          <label class="gp-loop-beats">Length <input id="gp-ce-beats" type="number" min="0.03" step="any" aria-label="Loop length in beats"> beats</label>
          <button data-gp="loopend" title="End the loop on the beat nearest the playhead (Option: exactly at the playhead)">End at playhead</button>
          <span class="hint" id="gp-ce-looplen"></span>
        </span>
      </div>
    </div>`;
  document.body.appendChild(dock);
  const zc = dock.querySelector("#gp-zoom"), oc = dock.querySelector("#gp-over");
  const status = (s) => { $("#gp-status").textContent = s || ""; };

  function size() {
    const dpr = window.devicePixelRatio || 1;
    for (const c of [zc, oc]) {                        // the big waveform gives way in a short window
      const w = c.clientWidth, h = c === zc ? Math.min(Number(c.dataset.h), Math.max(72, Math.round(innerHeight * 0.14))) : Number(c.dataset.h);
      c.width = Math.max(1, Math.round(w * dpr)); c.height = Math.round(h * dpr);
      c.style.height = h + "px";
    }
    P.over = null; P.tiles.clear();
  }
  window.addEventListener("resize", () => { if (!dock.hidden) size(); });
  // the page keeps this much room free under the list
  const makeRoom = () => document.body.style.setProperty("--gp-h", `${dock.offsetHeight}px`);
  new ResizeObserver(makeRoom).observe(dock);
  // The grid and hot cue rows can be folded away; a short window starts with them folded.
  let tools = innerHeight >= 700;
  function showTools(on) {
    tools = on;
    dock.classList.toggle("mini", !on);
    $("#gp-tools").textContent = on ? "Hide grid & cues" : "Edit grid & cues";
    $("#gp-tools").setAttribute("aria-expanded", on);
  }
  // the row of the track that's playing, scrolled clear of the player
  const rowPlay = () => {
    window.C9Analyze.drawSong(P.bid, P.i);
    return document.querySelector(`[data-batch="${CSS.escape(P.bid)}"] .an-play[data-i="${P.i}"]`);
  };
  function showRow() {
    const row = rowPlay()?.closest("tr");
    if (!row?.checkVisibility()) return;
    makeRoom();                                        // now, or there's nothing to scroll into yet
    const r = row.getBoundingClientRect(), room = innerHeight - dock.offsetHeight;
    if (r.top < 0 || r.bottom > room) window.scrollBy(0, r.top - Math.max(8, (room - r.height) / 2));
  }

  // ------------------------------------------------------------ grid
  const period = () => 60 / P.grid.bpm;
  function norm(g) {                                   // first beat at or after 0, and which beat of the bar it is
    const p = 60 / g.bpm, steps = Math.floor(g.start / p + 1e-9);
    return { start: g.start - steps * p, bpm: g.bpm, beat: ((((g.beat - 1 - steps) % 4) + 4) % 4) + 1 };
  }
  function gridOf(t) {
    const s = (t.sections || [])[0];
    return s ? norm({ start: s.start, bpm: s.bpm, beat: s.beat }) : null;
  }
  function rebuildBeats() {
    dropSnap();
    P.beats = [];
    if (!P.grid) return;
    const p = period(), end = P.t.duration || (P.buf && P.buf.duration) || 0;
    let b = P.grid.beat, bar = b === 1 ? 1 : 0;
    for (let x = P.grid.start; x < end; x += p) {
      P.beats.push({ t: x, b, bar });
      b = b % 4 + 1;
      if (b === 1) bar += 1;
    }
    $("#gp-bpm").value = bpmTxt(P.grid.bpm);
  }
  const beatIndex = (x) => {           // last beat at or before x
    const B = P.beats; let lo = 0, hi = B.length - 1, r = -1;
    while (lo <= hi) { const m = (lo + hi) >> 1; if (B[m].t <= x + 1e-4) { r = m; lo = m + 1; } else hi = m - 1; }
    return r;
  };
  function nearestBeat(x) {
    const k = beatIndex(x);
    if (k < 0) return P.beats.length ? 0 : -1;
    return k + 1 < P.beats.length && P.beats[k + 1].t - x < x - P.beats[k].t ? k + 1 : k;
  }
  const phraseAt = (x) => { let k = null; for (const p of P.t.phrases || []) if (p.start <= x + 1e-3) k = p; return k; };

  // edits: each makes a new grid; the beat nearest the playhead stays where it is unless the edit moves it
  function edit(fn) {
    if (!P.grid) return;
    pushUndo({ grid: { ...P.grid } });
    P.grid = norm(fn({ ...P.grid }));
    rebuildBeats();
    scheduleSave();
  }
  function anchor() {                                  // the beat nearest the playhead: its time and label
    const B = P.beats[Math.max(0, nearestBeat(now()))];
    return B ? { t: B.t, b: B.b } : { t: P.grid.start, b: P.grid.beat };
  }
  const setBpm = (bpm) => edit((g) => {
    if (!(bpm >= 40 && bpm <= 499)) return g;
    const a = anchor();
    return { start: a.t, bpm, beat: a.b };
  });
  const nudge = (ms) => edit((g) => ({ ...g, start: g.start + ms / 1000 }));
  const beatHere = () => edit((g) => ({ ...g, start: g.start + (now() - anchor().t) }));
  const bar1Here = () => edit((g) => ({ start: anchor().t, bpm: g.bpm, beat: 1 }));
  const moveBar1 = (beats) => edit((g) => ({ ...g, beat: g.beat - beats }));
  // Snap to kick: the first press shows where the nearest beat would land, the second keeps it. Moving the
  // playhead, playing or any other grid change drops it.
  function dropSnap() {
    if (!P.snap) return;
    if ($("#gp-status").textContent === P.snap.msg) status("");
    P.snap = null;
    $("#gp-snap").textContent = "Snap to kick";
  }
  async function snapToKick() {
    if (P.snap) { const by = P.snap.by; edit((g) => ({ ...g, start: g.start + by })); return; }
    hold();
    const bid = P.bid, i = P.i, at = P.pos, grid = P.grid;
    status("Looking for the kick…");
    try {
      const { t } = await api(`/api/grid/batch/${bid}/track/${i}/snap`, { t: at, bpm: grid.bpm });
      if (bid !== P.bid || i !== P.i) return;
      if (P.playing || P.pos !== at || P.grid !== grid || P.snap) { status(""); return; }
      if (t == null) { status("No clear kick here. Try a part with drums, or pause on the kick and press Beat here."); return; }
      const by = t - P.beats[nearestBeat(t)].t, ms = Math.round(by * 1000);
      if (!ms) { status("The beat is already on this kick"); return; }
      const how = `${Math.abs(ms)} ms ${ms > 0 ? "later" : "earlier"}`;
      P.snap = { t, by, how, msg: `The beat would move ${how}. Press again to keep it.` };
      status(P.snap.msg);
      $("#gp-snap").textContent = "Keep it";
    } catch (e) { status(e.message); }
  }
  function pushUndo(entry) {
    P.redo = [];
    P.undo.push(entry);
    if (P.undo.length > 100) P.undo.shift();
  }
  function takeBack(from, to) {                        // undo or redo: how it is now goes on the other pile
    const e = from.pop();
    if (!e) return;
    if (e.grid) { to.push({ grid: P.grid }); P.grid = e.grid; rebuildBeats(); scheduleSave(); }
    else if (e.phrases) { to.push({ phrases: P.t.phrases }); P.t = { ...P.t, phrases: e.phrases }; schedulePhraseSave(); }
    else if (e.cues) { to.push({ cues: P.t.cues || [] }); P.t = { ...P.t, cues: e.cues }; syncLoop(); renderPads(); scheduleCueSave(); }
  }
  const undo = () => takeBack(P.undo, P.redo), redo = () => takeBack(P.redo, P.undo);
  function scheduleSave() {
    status("Unsaved…");
    clearTimeout(P.saveT);
    P.saveT = setTimeout(() => save(), 600);
  }
  async function save(reset) {
    P.saveT = 0;
    const bid = P.bid, i = P.i;
    try {
      const v = await api(`/api/grid/batch/${bid}/track/${i}/grid`, reset ? { reset: true } : P.grid);
      if (bid !== P.bid || i !== P.i) return;
      P.t = { ...P.t, ...v };
      if (reset) { P.grid = gridOf(v); P.undo = []; P.redo = []; rebuildBeats(); P.over = null; }
      renderPads();
      if (!P.snap) status(reset ? "Back to the analyzed grid" : v.restructuring ? "Saved · redoing phrases…" : "Saved");
      if (P.onEdited) P.onEdited(bid, v);
      if (v.restructuring) watchPhrases(bid, i);
    } catch (e) { status(`Couldn't save: ${e.message}`); }
  }
  async function watchPhrases(bid, i) {
    for (let n = 0; n < 60; n++) {
      await new Promise((r) => setTimeout(r, 1500));
      if (bid !== P.bid || i !== P.i) return;
      try {
        const v = await api(`/api/grid/batch/${bid}/track/${i}`);
        if (!v.restructuring) {
          P.t = { ...P.t, phrases: v.phrases, vocals: v.vocals, has_vocals: v.has_vocals, vocal_share: v.vocal_share,
                  cues: v.cues, cues_edited: v.cues_edited };
          renderPads();
          P.over = null;
          if (!P.snap) status("Saved · phrases redone on your grid");
          if (P.onEdited) P.onEdited(bid, v);
          return;
        }
      } catch (_) { return; }
    }
  }

  // phrases placed by hand: saved a moment after the last drag
  function schedulePhraseSave() {
    P.t = { ...P.t, phrases_edited: true };
    status("Unsaved phrases…");
    clearTimeout(P.phraseT);
    P.phraseT = setTimeout(() => savePhrases(), 500);
  }
  async function savePhrases(reset) {
    P.phraseT = 0;
    const bid = P.bid, i = P.i;
    try {
      const body = reset ? { reset: true } : { phrases: (P.t.phrases || []).map((p) => ({ start: p.start, kind: p.kind })) };
      const v = await api(`/api/grid/batch/${bid}/track/${i}/phrases`, body);
      if (bid !== P.bid || i !== P.i) return;
      P.t = { ...P.t, phrases: v.phrases, phrases_edited: v.phrases_edited, vocals: v.vocals,
              cues: v.cues, cues_edited: v.cues_edited };
      renderPads();
      status(reset ? (v.restructuring ? "Redoing phrases on your grid…" : "Back to the worked-out phrases") : "Phrases saved");
      if (P.onEdited) P.onEdited(bid, v);
      if (reset && v.restructuring) watchPhrases(bid, i);
    } catch (e) { status(`Couldn't save the phrases: ${e.message}`); }
  }

  // ------------------------------------------------------------ hot cues
  const cues = () => P.t.cues || [];
  const cueOf = (pad) => cues().find((c) => c.pad === pad);
  const padColor = (pad) => {                          // rekordbox's own color for that pad
    const { color, rgb } = P.palette.find((x) => x.pad === pad) || { color: 22, rgb: rgbOf(22) };
    return { color, rgb };
  };
  const rgbOf = (col) => (P.palette.find((x) => x.color === col) || {}).rgb || "#28e214";
  function setCues(next, before) {
    if (before) pushUndo({ cues: before });
    P.t = { ...P.t, cues: next.sort((a, b) => a.pad.localeCompare(b.pad)), cues_edited: true };
    syncLoop();
    renderPads();
    scheduleCueSave();
  }
  // a loop that's playing follows edits to its cue (a new end, or no longer a loop)
  function syncLoop() {
    if (!P.loop) {                                     // the cue you're editing just became a loop: play it now
      const s = P.playing && P.src && P.cueSel ? cueOf(P.cueSel) : null;
      if (s && s.end != null) {
        const t = now();
        P.loop = { pad: s.pad, start: s.start, end: s.end };
        start(t >= s.start && t < s.end ? t : s.start);
      }
      return;
    }
    const c = cueOf(P.loop.pad);
    if (!c || c.end == null) { exitLoop(); return; }
    if (c.start !== P.loop.start || c.end !== P.loop.end) {
      P.loop = { pad: c.pad, start: c.start, end: c.end };
      if (P.playing && P.src) {
        const t = now();
        start(t >= c.start && t < c.end ? t : c.start);
      }
    }
  }
  const PRESETS = [0.25, 0.5, 1, 2, 4, 8, 16, 32];
  const beatsTxt = (b) => (b === 0.25 ? "¼" : b === 0.5 ? "½" : String(Math.round(b * 1000) / 1000));
  function loopBeats(c) { return P.grid && c.end != null ? (c.end - c.start) / period() : null; }
  function setLoopBeats(beats) {
    if (!P.cueSel || !P.grid || !(beats > 0)) return;
    const dur = P.t.duration || (P.buf && P.buf.duration) || 0;
    changeCue(P.cueSel, (c) => ({ ...c, end: Math.min(dur, c.start + beats * period()) }));
  }
  function scheduleCueSave() {
    status("Unsaved cues…");
    clearTimeout(P.cueT);
    P.cueT = setTimeout(() => saveCues(), 500);
  }
  async function saveCues(reset) {
    P.cueT = 0;
    const bid = P.bid, i = P.i;
    try {
      const body = reset ? { reset: true } : { cues: cues().map(({ pad, start, end, name, color }) => ({ pad, start, name, color, ...(end != null ? { end } : {}) })) };
      const v = await api(`/api/grid/batch/${bid}/track/${i}/cues`, body);
      if (bid !== P.bid || i !== P.i) return;
      P.t = { ...P.t, cues: v.cues, cues_edited: v.cues_edited };
      syncLoop();
      renderPads();
      status(!reset ? "Cues saved" : v.hot_cues === false ? "Hot cues cleared" : "Back to the automatic hot cues");
      if (P.onEdited) P.onEdited(bid, v);
    } catch (e) { status(`Couldn't save the cues: ${e.message}`); }
  }
  function cueSnap(t, anyBeat) { return P.beats.length ? snapTime(t, anyBeat) : t; }
  // a loop's end: on the nearest beat, or (free) exactly where asked, for loops of any length
  function loopEndAt(t, free) {
    if (!P.cueSel) return;
    const c = cueOf(P.cueSel);
    if (!c) return;
    let end = free || !P.beats.length ? t : snapTime(t, true);
    if (end <= c.start + 0.02) end = c.start + (P.grid ? period() : 0.5);
    changeCue(P.cueSel, (x) => ({ ...x, end }));
  }
  function padClick(pad, e) {
    const c = cueOf(pad);
    if (c) {
      P.cueSel = pad;
      if (c.end != null) {                             // a loop pad: loop it, or (if it's looping) let it run on
        if (P.loop && P.loop.pad === pad && P.playing) { exitLoop(); renderPads(); return; }
        exitLoop();
        P.loop = { pad, start: c.start, end: c.end };
        P.pos = c.start;
        if (P.buf) { ensureCtx(); start(c.start); }
      } else {
        seek(c.start);
        if (!P.playing && P.buf) toggle();
      }
    } else {
      if (!P.grid && !P.buf) return;
      const before = cues().map((x) => ({ ...x }));
      setCues([...before.map((x) => ({ ...x })), { pad, start: cueSnap(now(), e && e.altKey), name: "", ...padColor(pad) }], before);
      P.cueSel = pad;
    }
    renderPads();
  }
  function changeCue(pad, fn) {
    const before = cues().map((x) => ({ ...x }));
    const next = before.map((x) => (x.pad === pad ? fn({ ...x }) : { ...x })).filter(Boolean);
    setCues(next, before);
  }
  function renderPads() {
    const box = $("#gp-pads");
    if (!box || !P.t) return;
    box.innerHTML = [...PADS].map((pad) => {
      const c = cueOf(pad);
      return c ? `<button class="gp-pad ${P.cueSel === pad ? "on" : ""}" data-pad="${pad}" style="--cue:${esc(c.rgb || rgbOf(c.color))}"
          title="${c.end != null ? "Loop" : "Play from"} ${esc(c.name || "cue " + pad)}${C9Cmd.hint(` {cue${pad}}`)} · ${fmt(c.start)}${c.end != null ? ` · ${loopTxt(c)}` : ""}"><b>${pad}</b><span>${esc(c.name || fmt(c.start))}</span>${
            c.end != null ? `<i class="gp-loopbadge ${P.loop && P.loop.pad === pad ? "on" : ""}">↻ ${esc(loopShort(c))}</i>` : ""}</button>`
        : `<button class="gp-pad empty" data-pad="${pad}" title="Put cue ${pad} on the bar nearest the playhead (Option: the nearest beat)"><b>${pad}</b></button>`;
    }).join("");
    // with the batch's "Hot cues" box off there are no automatic cues: the button takes yours away instead
    const autoOn = P.t.hot_cues !== false, ab = dock.querySelector("[data-gp=autocues]");
    ab.hidden = !autoOn && !cues().length;
    ab.textContent = autoOn ? "Auto cues" : "Clear cues";
    ab.title = autoOn ? "Put back the automatic hot cues for this track" : "Remove the hot cues you placed on this track";
    $("#gp-cuehint").textContent = !autoOn && !cues().length ? "Automatic hot cues are off. Click a pad to place one." : P.t.cues_edited ? "edited by you" : cues().length ? "automatic" : "";
    const sel = P.cueSel && cueOf(P.cueSel), ed = $("#gp-cue-ed");
    ed.hidden = !sel;
    if (sel) {
      const isLoop = sel.end != null, lb = loopBeats(sel);
      $("#gp-ce-loop").setAttribute("aria-pressed", String(isLoop));
      $("#gp-ce-loop").classList.toggle("on", isLoop);
      $("#gp-ce-loopctl").hidden = !isLoop;
      $("#gp-ce-presets").innerHTML = PRESETS.map((b) => `<button data-beats="${b}" class="${lb != null && Math.abs(lb - b) < 0.002 ? "on" : ""}"
          title="${b} beat${b === 1 ? "" : "s"}">${beatsTxt(b)}</button>`).join("");
      const bi = $("#gp-ce-beats");
      if (document.activeElement !== bi) bi.value = lb != null ? String(Math.round(lb * 1000) / 1000) : "";
      $("#gp-ce-looplen").textContent = isLoop ? loopTxt(sel) : "";
      $("#gp-ce-pad").textContent = `${isLoop ? "Loop" : "Cue"} ${sel.pad}`;
      ed.style.setProperty("--cue", sel.rgb || rgbOf(sel.color));
      const nm = $("#gp-ce-name");
      if (document.activeElement !== nm) nm.value = sel.name || "";
      $("#gp-ce-colors").innerHTML = P.palette.map((x) => `<button class="gp-sw ${x.color === sel.color ? "on" : ""}" data-col="${x.color}"
          role="radio" aria-checked="${x.color === sel.color}" style="background:${x.rgb}" title="${x.name}" aria-label="${x.name}"></button>`).join("");
    }
  }
  function loopShort(c) {
    const b = loopBeats(c);
    return b == null ? fmt(c.end - c.start) : Math.abs(b - Math.round(b)) < 0.002 ? String(Math.round(b)) : beatsTxt(b) === "¼" || beatsTxt(b) === "½" ? beatsTxt(b) : b.toFixed(2);
  }
  function loopTxt(c) {
    const b = loopBeats(c), secs = (c.end - c.start).toFixed(2) + " s";
    if (b == null) return secs;
    const whole = Math.abs(b - Math.round(b)) < 0.002;
    const beats = whole ? Math.round(b) : Math.round(b * 100) / 100;
    const bars = whole && Math.round(b) % 4 === 0 && b >= 4 ? ` (${Math.round(b) / 4} bar${Math.round(b) === 4 ? "" : "s"})` : "";
    return `${beats} beat${beats === 1 ? "" : "s"}${bars} · ${secs}`;
  }
  $("#gp-ce-presets").addEventListener("click", (e) => {
    const b = e.target.closest("[data-beats]"); if (!b) return;
    setLoopBeats(Number(b.dataset.beats));
  });
  $("#gp-ce-beats").addEventListener("keydown", (e) => {
    e.stopPropagation();
    if (e.key === "Enter") { setLoopBeats(Number(e.target.value)); e.target.blur(); }
    if (e.key === "Escape") e.target.blur();
  });
  $("#gp-ce-beats").addEventListener("change", (e) => setLoopBeats(Number(e.target.value)));
  $("#gp-pads").addEventListener("click", (e) => {
    const b = e.target.closest("[data-pad]"); if (!b) return;
    b.blur();
    padClick(b.dataset.pad, e);
  });
  $("#gp-ce-colors").addEventListener("click", (e) => {
    const b = e.target.closest("[data-col]"); if (!b || !P.cueSel) return;
    const col = Number(b.dataset.col);
    changeCue(P.cueSel, (c) => ({ ...c, color: col, rgb: rgbOf(col) }));
  });
  $("#gp-ce-name").addEventListener("input", (e) => {
    if (!P.cueSel) return;
    const v = e.target.value;
    P.t = { ...P.t, cues: cues().map((c) => (c.pad === P.cueSel ? { ...c, name: v } : c)), cues_edited: true };
    const span = $(`#gp-pads [data-pad="${P.cueSel}"] span`);
    if (span) span.textContent = v || fmt(cueOf(P.cueSel).start);
    scheduleCueSave();
  });
  $("#gp-ce-name").addEventListener("keydown", (e) => { e.stopPropagation(); if (e.key === "Enter" || e.key === "Escape") e.target.blur(); });
  // a cue's flag on the zoomed waveform: grab it to move the cue
  function loopEndHandleAt(c, e) {                     // the end line of a loop on the zoomed waveform
    if (c !== zc) return null;
    const r = c.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    if (y < 20) return null;
    for (const q of cues()) {
      if (q.end == null) continue;
      const qx = ((q.end - now()) / P.zoom + 0.5) * r.width;
      if (Math.abs(x - qx) <= 6) return q.pad;
    }
    return null;
  }
  function cueAt(c, e) {
    if (c !== zc) return null;
    const r = c.getBoundingClientRect(), y = e.clientY - r.top, x = e.clientX - r.left;
    if (y < 20 || y > 40) return null;
    let best = null, bd = Infinity;
    for (const q of cues()) {                          // the flag spans the line to 15 px right of it
      const qx = ((q.start - now()) / P.zoom + 0.5) * r.width;
      if (x < qx - 3 || x > qx + 16) continue;
      const d = Math.abs(x - (qx + 6));
      if (d < bd) { best = q.pad; bd = d; }
    }
    return best;
  }

  // dragging the line between two phrases: which line is under the pointer, where it may go, where it snaps
  const BAND = { zoom: [0, 18], over: [41, 50] };         // css px: the phrase bar in each view
  function timeAt(c, clientX) {
    const r = c.getBoundingClientRect(), f = (clientX - r.left) / r.width;
    const dur = P.t.duration || (P.buf && P.buf.duration) || 0;
    return c === oc ? f * dur : now() + (f - 0.5) * P.zoom;
  }
  function boundaryAt(c, e) {
    const ps = P.t.phrases || [];
    if (ps.length < 2) return -1;
    const r = c.getBoundingClientRect(), y = e.clientY - r.top, band = c === oc ? BAND.over : BAND.zoom;
    if (y < band[0] - 3 || y > band[1] + 3) return -1;
    const dur = P.t.duration || (P.buf && P.buf.duration) || 1;
    const xOf = (t) => (c === oc ? (t / dur) * r.width : ((t - now()) / P.zoom + 0.5) * r.width);
    let best = -1, bestD = 7;                            // within 7 px of a line
    for (let k = 1; k < ps.length; k++) {
      const d = Math.abs(xOf(ps[k].start) - (e.clientX - r.left));
      if (d < bestD) { best = k; bestD = d; }
    }
    return best;
  }
  function snapTime(t, anyBeat) {
    let best = t, bd = Infinity;
    for (const B of P.beats) {
      if (!anyBeat && B.b !== 1) continue;
      const d = Math.abs(B.t - t);
      if (d < bd) { bd = d; best = B.t; }
    }
    return best;
  }
  function dragTo(t, anyBeat) {
    const ps = P.t.phrases, k = P.drag.k, bar = 4 * (P.grid ? 60 / P.grid.bpm : 2);
    const dur = P.t.duration || (P.buf && P.buf.duration) || 0;
    const lo = ps[k - 1].start + bar * 0.99, hi = (k + 1 < ps.length ? ps[k + 1].start : dur) - bar * 0.99;
    let x = snapTime(t, anyBeat);
    if (x < lo || x > hi) x = Math.min(hi, Math.max(lo, t));
    if (Math.abs(x - ps[k].start) < 1e-4) return;
    const next = ps.map((p) => ({ ...p }));
    next[k].start = x; next[k - 1].end = x;
    P.t = { ...P.t, phrases: next };
  }

  // ------------------------------------------------------------ audio
  function now() {
    if (!P.playing) return P.pos;
    const t = P.startPos + (P.ctx.currentTime - P.startCtx), L = P.loop;
    if (L && t >= L.end && P.startPos < L.end) return L.start + ((t - L.start) % (L.end - L.start));
    return t;
  }
  function ensureCtx() {
    if (!P.ctx) {
      P.ctx = new (window.AudioContext || window.webkitAudioContext)();
      P.gain = P.ctx.createGain(); P.gain.connect(P.ctx.destination);
    }
    if (P.ctx.state === "suspended") P.ctx.resume();
  }
  function stopSource() {
    if (P.src) { P.src.onended = null; try { P.src.stop(); } catch (_) { /* already */ } P.src.disconnect(); P.src = null; }
  }
  function start(at) {
    dropSnap();
    stopSource();
    const dur = P.buf.duration;
    at = Math.max(0, Math.min(at, dur - 0.01));
    const src = P.ctx.createBufferSource();
    src.buffer = P.buf; src.connect(P.gain);
    if (P.loop && at < P.loop.end) {                   // a hot cue loop: the audio repeats on its own, sample-exact
      src.loop = true; src.loopStart = Math.max(0, P.loop.start + P.lag); src.loopEnd = Math.max(src.loopStart + 0.01, P.loop.end + P.lag);
    }
    src.start(0, Math.max(0, at + P.lag));
    src.onended = () => { if (P.src === src) { P.pos = dur; P.playing = false; P.src = null; } };
    P.src = src; P.startCtx = P.ctx.currentTime; P.startPos = at; P.playing = true;
    P.sched = at - 0.001;
  }
  function exitLoop() {                                // let the track run on from where the loop is now
    if (!P.loop) return;
    if (P.playing && P.src) {
      const t = now();
      P.src.loop = false; P.startPos = t; P.startCtx = P.ctx.currentTime;
    }
    P.loop = null;
  }
  function seek(x) {
    dropSnap();
    const dur = P.t.duration || (P.buf && P.buf.duration) || 0;
    x = Math.max(0, Math.min(dur - 0.05, x));
    if (P.loop && (x < P.loop.start - 0.01 || x > P.loop.end)) exitLoop();
    if (P.playing && P.buf) start(x); else P.pos = x;
  }
  function toggle() {
    if (!P.buf) return;
    ensureCtx();
    if (P.playing) { P.pos = now(); stopSource(); P.playing = false; }
    else start(P.pos >= P.buf.duration - 0.05 ? 0 : P.pos);
  }
  function clickAt(when, accent) {
    const c = P.ctx, o = c.createOscillator(), g = c.createGain();
    o.frequency.value = accent ? 1760 : 1046;
    g.gain.setValueAtTime(0.0001, when);
    g.gain.exponentialRampToValueAtTime(accent ? 0.6 : 0.35, when + 0.002);
    g.gain.exponentialRampToValueAtTime(0.0001, when + 0.05);
    o.connect(g).connect(c.destination);
    o.start(when); o.stop(when + 0.06);
  }
  function scheduleClicks() {
    if (!P.click || !P.playing) return;
    const t = now();
    if (t < P.sched - 0.05) P.sched = t - 0.001;     // a loop went round
    for (let k = Math.max(0, beatIndex(P.sched) + 1); k < P.beats.length; k++) {
      const B = P.beats[k];
      if (B.t > t + 0.2) break;
      if (B.t > P.sched && B.t >= t - 0.005) clickAt(P.ctx.currentTime + (B.t - t), B.b === 1);
      P.sched = B.t;
    }
  }

  // line the browser's decoding up with the analysis: cross-correlate 1 ms loudness changes over 15 s
  function alignLag(buf, align) {
    try {
      const sr = buf.sampleRate, ref = decode(align.env), n = ref.length;
      const ch = [...Array(buf.numberOfChannels).keys()].map((c) => buf.getChannelData(c));
      const M = 150, len = n + 2 * M, env = new Float32Array(len);
      for (let k = 0; k < len; k++) {
        const a = Math.round((align.t0 + (k - M) / 1000) * sr), b = Math.round((align.t0 + (k - M + 1) / 1000) * sr);
        if (a < 0 || b > buf.length || b <= a) continue;
        let s = 0;
        for (const d of ch) for (let j = a; j < b; j++) s += d[j] * d[j];
        const rms = Math.sqrt(s / ((b - a) * ch.length));
        env[k] = Math.min(1, Math.max(0, (20 * Math.log10(rms + 1e-9) + 80) / 80));
      }
      const dr = new Float32Array(n), de = new Float32Array(len);
      for (let k = 1; k < n; k++) dr[k] = Math.max(0, (ref[k] - ref[k - 1]) / 255);
      for (let k = 1; k < len; k++) de[k] = Math.max(0, env[k] - env[k - 1]);
      let best = -1, bestLag = 0;
      for (let lag = -M; lag <= M; lag++) {
        let s = 0;
        for (let k = 1; k < n; k++) s += dr[k] * de[k + M + lag];
        if (s > best) { best = s; bestLag = lag; }
      }
      return bestLag / 1000;
    } catch (_) { return 0; }
  }

  // ------------------------------------------------------------ waveform data
  function decode(b64) {
    const s = atob(b64), a = new Uint8Array(s.length);
    for (let i = 0; i < s.length; i++) a[i] = s.charCodeAt(i);
    return a;
  }
  function prepWave(w) {
    const peak = decode(w.peak), lo = decode(w.low), mi = decode(w.mid), hi = decode(w.high);
    return { fps: w.fps, n: peak.length, ref: w.ref, peak, low: lo, mid: mi, high: hi };
  }
  // one colour per column: RGB (lows red, mids green, highs blue) or Blue (paler where it's brighter)
  function colorAt(W, k) {
    const a = W.low[k], b = W.mid[k], c = W.high[k], top = Math.max(a, b, c, 1), sum = a + b + c || 1;
    if (P.mode === "rgb") return `rgb(${60 + a / top * 195 | 0},${60 + b / top * 195 | 0},${60 + c / top * 195 | 0})`;
    const pale = Math.min(1, (b * 0.4 + c) / sum);
    return `rgb(${20 + pale * 175 | 0},${105 + pale * 130 | 0},${215 + pale * 40 | 0})`;
  }
  function setMode(m) {
    if (!["3band", "rgb", "blue"].includes(m)) return;
    P.mode = m; P.over = null; P.tiles.clear();
    $("#gp-mode").value = m;
  }

  // ------------------------------------------------------------ drawing
  function drawWave(ctx, x0, w, y, h, t0, t1, mirrored) {
    const W = P.wave;
    if (!W) return;
    const per = (t1 - t0) / w;
    // up close, the peaks come from the audio itself: 10 ms steps are too coarse to place a beat by eye
    const B = mirrored && P.zoom <= 4 ? P.buf : null, ch = B ? [...Array(B.numberOfChannels).keys()].map((c) => B.getChannelData(c)) : [];
    let last = "";
    for (let px = 0; px < w; px++) {
      const a = Math.floor((t0 + px * per) * W.fps), b = Math.max(a + 1, Math.floor((t0 + (px + 1) * per) * W.fps));
      if (b <= 0 || a >= W.n) continue;
      let m = 0, mk = Math.max(0, a);
      for (let k = Math.max(0, a); k < Math.min(W.n, b); k++) if (W.peak[k] > m) { m = W.peak[k]; mk = k; }
      let v = m / 255;
      if (B) {
        const s = (x) => Math.max(0, Math.min(B.length, Math.round((x + P.lag) * B.sampleRate))), z = s(t0 + (px + 1) * per);
        m = 0;
        for (let j = s(t0 + px * per); j < z; j++) { let x = 0; for (const d of ch) x += d[j]; m = Math.max(m, Math.abs(x)); }
        v = Math.min(1, m / ch.length / W.ref);
      }
      const bar = (c, v) => {
        if (c !== last) { ctx.fillStyle = c; last = c; }
        if (mirrored) ctx.fillRect(x0 + px, y + h / 2 - (v * h) / 2, 1, Math.max(1, v * h));
        else ctx.fillRect(x0 + px, y + h - v * h, 1, Math.max(1, v * h));
      };
      if (P.mode !== "3band") { bar(colorAt(W, mk), v); continue; }
      const top = Math.max(W.low[mk], W.mid[mk], W.high[mk], 1);      // three heights, tallest at the back
      BANDS.map(([b, c, tall]) => [c, tall * v * W[b][mk] / top]).sort((p, q) => q[1] - p[1]).forEach(([c, bv]) => bar(c, bv));
    }
  }
  function tile(k, pps, h) {                           // the waveform for [k*TW, (k+1)*TW) device px, at pps
    const key = `${pps.toFixed(5)}|${h}`;
    if (key !== P.tileKey) { P.tiles.clear(); P.tileKey = key; }
    let c = P.tiles.get(k);
    if (c) { P.tiles.delete(k); P.tiles.set(k, c); return c; }   // most recently used last
    c = document.createElement("canvas"); c.width = TW; c.height = h;
    drawWave(c.getContext("2d"), 0, TW, 0, h, (k * TW) / pps, ((k + 1) * TW) / pps, true);
    P.tiles.set(k, c);
    while (P.tiles.size > 40) P.tiles.delete(P.tiles.keys().next().value);
    return c;
  }
  function drawOverview(t) {
    const dpr = window.devicePixelRatio || 1, w = oc.width, h = oc.height, dur = P.t.duration || (P.buf && P.buf.duration) || 1;
    if (!P.over && P.wave) {                           // the waveform, drawn once
      const off = document.createElement("canvas"); off.width = w; off.height = h;
      drawWave(off.getContext("2d"), 0, w, 0, 38 * dpr, 0, dur, false);
      P.over = off;
    }
    const ctx = oc.getContext("2d");
    ctx.clearRect(0, 0, w, h);
    if (P.over) ctx.drawImage(P.over, 0, 0);
    const ps = P.t.phrases || [];
    for (const p of ps) {
      ctx.fillStyle = KIND[p.kind] || "#666";
      ctx.fillRect((p.start / dur) * w, 41 * dpr, Math.max(1, ((p.end - p.start) / dur) * w - dpr), 9 * dpr);
    }
    handles(ctx, ps, (x) => (x / dur) * w, 40 * dpr, 11 * dpr, dpr, w);
    ctx.fillStyle = "#e63cc8";
    for (const v of P.t.vocals || []) ctx.fillRect((v.start / dur) * w, 52 * dpr, ((v.end - v.start) / dur) * w, 4 * dpr);
    for (const q of cues()) {                          // hot cues: small coloured tabs along the top
      const x = (q.start / dur) * w;
      ctx.fillStyle = q.rgb || rgbOf(q.color);
      if (q.end != null) { ctx.globalAlpha = 0.35; ctx.fillRect(x, 0, Math.max(dpr, ((q.end - q.start) / dur) * w), 38 * dpr); ctx.globalAlpha = 1; }
      ctx.beginPath(); ctx.moveTo(x - 4 * dpr, 0); ctx.lineTo(x + 4 * dpr, 0); ctx.lineTo(x, 6 * dpr); ctx.fill();
      ctx.fillRect(x - dpr / 2, 0, dpr, 38 * dpr);
    }
    ctx.fillStyle = "rgba(255,255,255,.10)"; ctx.fillRect(((t - P.zoom / 2) / dur) * w, 0, (P.zoom / dur) * w, 38 * dpr);
    ctx.fillStyle = "#fff"; ctx.fillRect((t / dur) * w - dpr / 2, 0, dpr, h);
  }
  // the lines between phrases: a light bar you can grab, brighter under the pointer or while dragging
  function handles(ctx, ps, X, y, hh, dpr, w) {
    for (let k = 1; k < ps.length; k++) {
      const x = Math.round(X(ps[k].start));
      if (x < -4 || x > w + 4) continue;
      const on = (P.drag && P.drag.k === k) || P.hover === k;
      ctx.fillStyle = on ? "#fff" : "rgba(255,255,255,.55)";
      ctx.fillRect(x - (on ? 2 : 1) * dpr, y, (on ? 4 : 2) * dpr, hh);
    }
  }
  function drawZoom(t) {
    const dpr = window.devicePixelRatio || 1, w = zc.width, h = zc.height, ctx = zc.getContext("2d");
    const t0 = t - P.zoom / 2, t1 = t + P.zoom / 2, pps = w / P.zoom;
    const X = (x) => (x - t0) * pps;
    const top = 18 * dpr, wy = Math.round(top + 4 * dpr), wh = Math.round(h - wy - 10 * dpr);
    ctx.fillStyle = "#050505"; ctx.fillRect(0, 0, w, h);
    for (const p of P.t.phrases || []) {
      if (p.end < t0 || p.start > t1) continue;
      const a = Math.max(0, X(p.start)), b = Math.min(w, X(p.end));
      ctx.fillStyle = KIND[p.kind] || "#666"; ctx.globalAlpha = 0.85; ctx.fillRect(a, 0, b - a, top - 2 * dpr); ctx.globalAlpha = 1;
      if (p.start >= t0) { ctx.fillStyle = p.kind === "Up" ? "#0a0a0a" : "#fff"; ctx.font = `600 ${11 * dpr}px system-ui`; ctx.fillText(p.kind, X(p.start) + 4 * dpr, 12 * dpr); }
    }
    handles(ctx, P.t.phrases || [], X, 0, top - 2 * dpr, dpr, w);
    if (P.wave) {
      const px0 = t0 * pps;
      for (let k = Math.floor(px0 / TW); k * TW < px0 + w; k++) {
        if ((k + 1) * TW < 0) continue;
        ctx.drawImage(tile(k, pps, wh), Math.round(k * TW - px0), wy);
      }
    } else { ctx.fillStyle = "#969696"; ctx.font = `${12 * dpr}px system-ui`; ctx.fillText("Loading…", 8 * dpr, wy + 20 * dpr); }
    const first = Math.max(0, beatIndex(t0));
    ctx.font = `${10 * dpr}px system-ui`;
    for (let k = first; k < P.beats.length && P.beats[k].t <= t1; k++) {
      const B = P.beats[k], x = Math.round(X(B.t));
      if (x < 0) continue;
      if (B.b === 1) {
        ctx.fillStyle = "rgba(255,70,70,.95)"; ctx.fillRect(x - dpr, wy, 2 * dpr, wh);
        if (P.zoom <= 32 || B.bar % 4 === 1) { ctx.fillStyle = "#ff8080"; ctx.fillText(String(B.bar), x + 3 * dpr, wy + 11 * dpr); }
      } else if (P.zoom <= 16) {
        ctx.fillStyle = "rgba(255,255,255,.45)"; ctx.fillRect(x - dpr / 2, wy, dpr, wh);
      }
    }
    for (const q of cues()) {                          // hot cue loops: the looped stretch, shaded, with its end line
      if (q.end == null || q.end < t0 || q.start > t1) continue;
      const a = Math.max(0, X(q.start)), b = Math.min(w, X(q.end)), col = q.rgb || rgbOf(q.color);
      ctx.globalAlpha = P.loop && P.loop.pad === q.pad ? 0.32 : 0.18; ctx.fillStyle = col; ctx.fillRect(a, wy, b - a, wh); ctx.globalAlpha = 1;
      if (q.end <= t1) { ctx.fillStyle = col; ctx.fillRect(Math.round(X(q.end)) - dpr, wy, 2 * dpr, wh);
        ctx.font = `700 ${10 * dpr}px system-ui`; ctx.fillText("↻", Math.round(X(q.end)) - 12 * dpr, wy + wh - 4 * dpr); }
    }
    for (const q of cues()) {                          // hot cues: a line and a lettered flag
      if (q.start < t0 - 1 || q.start > t1) continue;
      const x = Math.round(X(q.start)), col = q.rgb || rgbOf(q.color), on = P.cueSel === q.pad;
      ctx.fillStyle = col; ctx.fillRect(x - dpr, wy, 2 * dpr, wh);
      ctx.fillRect(x - dpr, wy, (on ? 16 : 14) * dpr, (on ? 16 : 14) * dpr);
      ctx.fillStyle = col === "#305aff" ? "#fff" : "#000"; ctx.font = `700 ${10 * dpr}px system-ui`;
      ctx.fillText(q.pad, x + 2 * dpr, wy + 11 * dpr);
      if (q.name && P.zoom <= 32) { ctx.fillStyle = col; ctx.font = `600 ${10 * dpr}px system-ui`; ctx.fillText(q.name, x + 17 * dpr, wy + 11 * dpr); }
    }
    ctx.fillStyle = "#e63cc8";
    for (const v of P.t.vocals || []) {
      if (v.end < t0 || v.start > t1) continue;
      ctx.fillRect(Math.max(0, X(v.start)), h - 6 * dpr, Math.min(w, X(v.end)) - Math.max(0, X(v.start)), 4 * dpr);
    }
    ctx.fillStyle = "#fff"; ctx.fillRect(Math.round(w / 2) - dpr, 0, 2 * dpr, h);
    if (P.snap) {                                      // where the beat would land
      const x = Math.round(X(P.snap.t));
      ctx.fillStyle = "#ffe14d"; ctx.fillRect(x - dpr, wy, 2 * dpr, wh);
      ctx.font = `700 ${11 * dpr}px system-ui`; ctx.fillText(`Beat lands here · ${P.snap.how}`, x + 6 * dpr, wy + wh - 6 * dpr);
    }
  }
  function info(t) {
    const dur = P.t.duration || (P.buf && P.buf.duration) || 0;
    const k = beatIndex(t), B = k >= 0 ? P.beats[k] : null, ph = phraseAt(t);
    const bits = [];
    if (P.load) bits.push(P.load === 1 ? "Loading audio…" : "Couldn't load the audio");
    if (P.grid) bits.push(`<b>${bpmTxt(P.grid.bpm)}</b> BPM`);
    if (P.t.camelot) bits.push(`<b>${esc(P.t.camelot)}</b> ${esc(P.t.key || "")}`);
    if (B) bits.push(B.bar > 0 ? `Bar <b>${B.bar}.${B.b}</b>` : `Before bar 1 (beat ${B.b})`);
    if (ph) bits.push(`<span class="gp-kind ${esc(ph.kind)}" style="background:${KIND[ph.kind]}">${esc(ph.kind)}</span>`);
    if ((P.t.vocals || []).some((v) => v.start <= t && t < v.end)) bits.push(`<span class="gp-voc">vocal</span>`);
    if (P.loop && P.playing) bits.push(`<span class="gp-looping">↻ looping ${esc(P.loop.pad)}</span>`);
    if (P.t.edited) bits.push(`<span class="gp-ed">grid edited</span>`);
    if (P.t.phrases_edited) bits.push(`<span class="gp-ed">phrases edited</span>`);
    bits.push(`${fmt(t)} / ${fmt(dur)}`);
    const html = bits.join(" · ");
    if (html !== P.infoHTML) { $("#gp-info").innerHTML = html; P.infoHTML = html; }
    const play = P.playing ? "❚❚" : "▶", btn = dock.querySelector(".gp-play");
    if (btn.textContent !== play) btn.textContent = play;
  }
  function loop() {
    if (dock.hidden || !P.t) return;
    const t = now();
    scheduleClicks();
    drawZoom(t); drawOverview(t); info(t);
    P.raf = requestAnimationFrame(loop);
  }

  // ------------------------------------------------------------ actions
  const playable = () => P.items.filter((t) => t.status === "done" && t.path);
  function jumpBars(n) {
    const t = now(), k = beatIndex(t + 0.02);
    if (k < 0) { if (P.beats.length) seek(P.beats[0].t); return; }
    let bar1 = k; while (bar1 > 0 && P.beats[bar1].b !== 1) bar1--;
    const target = bar1 + 4 * n + (n < 0 && t - P.beats[bar1].t > 0.3 ? 4 : 0);
    seek(P.beats[Math.max(0, Math.min(P.beats.length - 1, target))].t);
  }
  function jumpPhrase(n) {
    const ps = P.t.phrases || [], t = now();
    if (!ps.length) return jumpBars(8 * n);
    let i = ps.findIndex((p) => p.start > t + 0.05) - 1;
    if (i < -1) i = ps.length - 1;
    if (n < 0 && i >= 0 && t - ps[i].start < 0.5) i -= 1;
    const to = n > 0 ? ps[i + 1] : ps[Math.max(0, i)];
    if (to) seek(to.start);
  }
  function step(n) {
    const list = playable(), at = list.findIndex((t) => t.i === P.i), to = list[at + n];
    if (to) open({ id: P.bid, items: P.items }, to.i, P.playing);
  }
  function zoom(d) {
    P.zoom = ZOOMS[Math.max(0, Math.min(ZOOMS.length - 1, ZOOMS.indexOf(P.zoom) + d))];
    $("#gp-zoomtxt").textContent = `${P.zoom} s`;
  }
  const ACTS = {
    prev: () => step(-1), next: () => step(1), play: toggle, pbar: () => jumpBars(-1), nbar: () => jumpBars(1),
    pphrase: () => jumpPhrase(-1), nphrase: () => jumpPhrase(1), zin: () => zoom(-1), zout: () => zoom(1),
    "n-10": () => nudge(-10), "n-1": () => nudge(-1), n1: () => nudge(1), n10: () => nudge(10),
    "b-": () => setBpm(Math.round((P.grid.bpm - 0.01) * 100) / 100),
    "b+": () => setBpm(Math.round((P.grid.bpm + 0.01) * 100) / 100),
    half: () => setBpm(P.grid.bpm / 2), double: () => setBpm(P.grid.bpm * 2),
    shift: () => nudge(period() * 500), snap: snapToKick, beathere: beatHere,
    bar1: bar1Here, "bar1-": () => moveBar1(-1), "bar1+": () => moveBar1(1), undo, reset: () => { clearTimeout(P.saveT); save(true); },
    resetph: () => { clearTimeout(P.phraseT); savePhrases(true); },
    autocues: () => { clearTimeout(P.cueT); P.cueSel = null; saveCues(true); },
    cuehere: () => { if (P.cueSel) changeCue(P.cueSel, (c) => ({ ...c, start: cueSnap(now(), false) })); },
    cuedel: () => { if (P.cueSel) { const pad = P.cueSel; P.cueSel = null; changeCue(pad, () => null); } },
    looptoggle: () => {
      if (!P.cueSel) return;
      const c = cueOf(P.cueSel), dur = P.t.duration || (P.buf && P.buf.duration) || 0;
      if (c.end != null) changeCue(P.cueSel, (x) => { const { end, ...rest } = x; return rest; });
      else changeCue(P.cueSel, (x) => ({ ...x, end: Math.min(dur, x.start + 8 * (P.grid ? period() : 0.5)) }));   // 8 beats: the loop length used most
    },
    loopend: () => loopEndAt(now(), false),
    tools: () => { showTools(!tools); showRow(); },
  };
  [...PADS].forEach((pad) => { ACTS[`cue${pad}`] = () => { if (cueOf(pad)) padClick(pad); }; });
  // From a button, a shortcut or the Mac menus (commands.js)
  const can = (name) => !dock.hidden && (!/^cue[A-H]$/.test(name) || !!cueOf(name[3]))
    && (P.grid ? true : !/^(n-?1|b|half|double|shift|snap|undo|resetph)/.test(name));
  const act = (name) => { if (can(name)) ACTS[name](); };
  showTools(tools);
  dock.addEventListener("click", (e) => {
    const b = e.target.closest("[data-gp]"); if (!b) return;
    if (e.detail) b.blur();                     // after a mouse click, Space is play / pause again
    if (b.dataset.gp === "cuehere" && e.altKey && P.cueSel) { changeCue(P.cueSel, (c) => ({ ...c, start: cueSnap(now(), true) })); return; }
    if (b.dataset.gp === "loopend" && e.altKey) { loopEndAt(now(), true); return; }
    act(b.dataset.gp);
  });
  $("#gp-bpm").addEventListener("keydown", (e) => {
    e.stopPropagation();
    if (e.key === "Enter") { setBpm(Number(e.target.value)); e.target.blur(); }
  });
  $("#gp-mode").onchange = (e) => {
    setMode(e.target.value); e.target.blur();
    api("/api/settings", { waveform: P.mode }).catch(() => {});
  };
  api("/api/settings").then((s) => setMode(s.waveform)).catch(() => {});
  $("#gp-x").onclick = close;
  window.addEventListener("c9:hide", hold);
  $("#gp-clickbox").onchange = (e) => { P.click = e.target.checked; if (P.click) ensureCtx(); P.sched = now() - 0.001; };
  function seekFrom(c, e) {
    const r = c.getBoundingClientRect(), f = (e.clientX - r.left) / r.width, dur = P.t.duration || (P.buf && P.buf.duration) || 0;
    seek(c === oc ? f * dur : now() + (f - 0.5) * P.zoom);
  }
  // Moving through the track by hand: silent while you hold it, then it plays on if it was playing.
  function hold() {
    if (!P.playing) return;
    P.pos = now(); stopSource(); P.playing = false;
  }
  function letGo(jump) {
    const s = P.scrub;
    if (!s) return;
    P.scrub = null;
    s.c.style.cursor = "";
    if (!s.moved && jump) jump();
    if (s.moved && s.was && P.buf) start(P.pos);
  }
  for (const c of [zc, oc]) {
    c.addEventListener("pointerdown", (e) => {
      c.setPointerCapture(e.pointerId);
      const cp = cueAt(c, e), le = cp ? null : loopEndHandleAt(c, e);
      if (cp || le) {                                  // grab a hot cue's flag, or a loop's end
        P.cueSel = cp || le; renderPads();
        P.cueDrag = { pad: cp || le, end: !!le, before: cues().map((x) => ({ ...x })), moved: false };
        return;
      }
      const k = P.grid ? boundaryAt(c, e) : -1;
      if (k > 0) {                                     // grab the line between phrases k-1 and k
        P.drag = { c, k, before: (P.t.phrases || []).map((p) => ({ ...p })), moved: false };
        return;
      }
      P.scrub = { c, x: e.clientX, t: 0, was: P.playing, moved: false };
      if (c === oc) seekFrom(c, e);
    });
    c.addEventListener("pointermove", (e) => {
      if (P.cueDrag) {
        const pad = P.cueDrag.pad, raw = timeAt(c, e.clientX);
        if (P.cueDrag.end) {                           // loop end: nearest beat, or anywhere with Option
          const q0 = cueOf(pad), t = e.altKey || !P.beats.length ? raw : snapTime(raw, true);
          if (q0 && t > q0.start + 0.02) P.t = { ...P.t, cues: cues().map((q) => (q.pad === pad ? { ...q, end: t } : q)) };
        } else {                                       // the whole cue (a loop keeps its length)
          const t = cueSnap(raw, e.altKey);
          const dur = P.t.duration || (P.buf && P.buf.duration) || Infinity;   // a loop stops at the track's end
          P.t = { ...P.t, cues: cues().map((q) => (q.pad === pad ? { ...q, start: t, ...(q.end != null ? { end: Math.min(dur, t + (q.end - q.start)) } : {}) } : q)) };
        }
        P.cueDrag.moved = true;
        return;
      }
      if (P.drag && P.drag.c === c) {
        dragTo(timeAt(c, e.clientX), e.altKey);
        P.drag.moved = true;
        return;
      }
      const s = P.scrub;
      if (s && s.c === c) {
        if (!s.moved) {
          if (Math.abs(e.clientX - s.x) < 4) return;   // still a click
          hold();
          Object.assign(s, { moved: true, t: P.pos });
          if (c === zc) c.style.cursor = "grabbing";
        }
        hold();                                        // Space pressed while dragging
        if (c === oc) seekFrom(c, e);
        else seek(s.t - (e.clientX - s.x) * P.zoom / c.clientWidth);     // the waveform stays under the pointer
        return;
      }
      if (!s) {                                 // show that the line can be grabbed
        const k = P.grid ? boundaryAt(c, e) : -1;
        P.hover = k > 0 ? k : null;
        c.style.cursor = cueAt(c, e) || loopEndHandleAt(c, e) || k > 0 ? "ew-resize" : "";
      }
    });
    c.addEventListener("pointercancel", () => letGo());
    c.addEventListener("pointerup", (e) => {
      letGo(c === zc ? () => seekFrom(c, e) : null);
      if (P.cueDrag) {
        const d = P.cueDrag; P.cueDrag = null;
        if (d.moved) { pushUndo({ cues: d.before }); P.t = { ...P.t, cues_edited: true }; syncLoop(); renderPads(); scheduleCueSave(); }
      }
      if (P.drag) {
        const d = P.drag; P.drag = null;
        if (d.moved && JSON.stringify(d.before.map((p) => p.start)) !== JSON.stringify((P.t.phrases || []).map((p) => p.start))) {
          pushUndo({ phrases: d.before });
          schedulePhraseSave();
        }
      }
    });
    c.addEventListener("pointerleave", () => { if (!P.drag) P.hover = null; });
  }
  zc.addEventListener("wheel", (e) => { e.preventDefault(); seek(now() + (e.deltaX || e.deltaY) * P.zoom / 800); }, { passive: false });
  document.addEventListener("keydown", (e) => {        // the other keys are in commands.js
    if (e.key !== "Escape" || dock.hidden || e.defaultPrevented || document.body.classList.contains("hist-open") || document.querySelector("dialog[open]")) return;
    if (/INPUT|SELECT|TEXTAREA/.test(e.target.tagName) && e.target.type !== "checkbox") return;
    e.preventDefault();
    if (P.snap) dropSnap(); else close();
  });

  function close() {
    hold(); P.scrub = null;
    const back = dock.contains(document.activeElement) && rowPlay();   // from the player's own buttons: back to the track
    dock.hidden = true;
    document.body.classList.remove("gp-open");
    cancelAnimationFrame(P.raf);
    if (back) back.focus({ preventScroll: true });
  }

  async function open(batch, i, autoplay = true, byKeys = false) {
    const t = batch.items.find((x) => x.i === i);
    if (!t) return;
    if (P.saveT) { clearTimeout(P.saveT); await save(); }
    if (P.phraseT) { clearTimeout(P.phraseT); await savePhrases(); }
    if (P.cueT) { clearTimeout(P.cueT); await saveCues(); }
    P.cueSel = null; P.loop = null; P.scrub = null;
    stopSource();
    Object.assign(P, { items: batch.items, bid: batch.id, i, t, wave: null, buf: null, over: null, lag: 0,
                       playing: false, pos: 0, undo: [], redo: [], infoHTML: "", load: 1, grid: gridOf(t) });
    P.tiles.clear();
    rebuildBeats();
    status(t.edited ? "Grid edited" : "");
    dock.hidden = false;
    document.body.classList.add("gp-open");
    if (byKeys) dock.querySelector('[data-gp="play"]').focus();
    size();
    showRow();
    $("#gp-t").textContent = t.title || "";
    $("#gp-a").textContent = t.artist ? ` — ${t.artist}` : "";
    $("#gp-zoomtxt").textContent = `${P.zoom} s`;
    renderPads();
    cancelAnimationFrame(P.raf);
    P.raf = requestAnimationFrame(loop);
    ensureCtx();
    const base = `/api/grid/batch/${batch.id}/track/${i}`;
    try {
      const [w, bytes] = await Promise.all([api(`${base}/wave`), fetch(`${base}/audio`).then((r) => {
        if (!r.ok) throw new Error("The audio file couldn't be read"); return r.arrayBuffer(); })]);
      if (P.i !== i || P.bid !== batch.id) return;
      P.wave = prepWave(w); P.over = null; P.tiles.clear();
      const buf = await P.ctx.decodeAudioData(bytes);
      if (P.i !== i || P.bid !== batch.id) return;
      P.buf = buf;
      P.lag = alignLag(buf, w.align);
      P.tiles.clear();                                 // close-up tiles drawn before the audio was ready
      P.load = 0;
      rebuildBeats();
      if (autoplay) toggle();
    } catch (e) {
      if (P.i === i) { P.load = 2; status(e.message); }
    }
  }
  // the batch list redraws while batches run: keep the player's track list current
  function update(batch) {
    if (!batch || batch.id !== P.bid) return;
    P.items = batch.items;
    const t = batch.items.find((x) => x.i === P.i);
    if (t && P.t && !P.saveT && !P.phraseT && !P.drag && !t.restructuring) {
      P.t = { ...P.t, phrases: t.phrases, vocals: t.vocals, edited: t.edited, phrases_edited: t.phrases_edited };
      if (!P.cueT && !P.cueDrag && document.activeElement !== $("#gp-ce-name")) {
        P.t = { ...P.t, cues: t.cues, cues_edited: t.cues_edited };
        renderPads();
      }
    }
  }
  return { open, close, update, act, can, undo, redo, get canUndo() { return !!P.undo.length; }, get canRedo() { return !!P.redo.length; }, set onEdited(fn) { P.onEdited = fn; }, get lag() { return P.lag; },
           set palette(p) { P.palette = p || []; } };
})();
