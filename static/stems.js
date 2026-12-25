// Stems tab: split songs into stems, then play them back stem by stem (mute / solo) before using them.
(() => {
  const { api, esc } = window.C9Media;
  const $ = (s, el = document) => el.querySelector(s);
  const card = $('[data-intake="stems"]');
  const intake = C9Media.mount(card, {
    tab: "stems", linkLabel: "Links from YouTube, SoundCloud, Mixcloud, TikTok, Instagram, Twitch, X or Facebook, one per line",
    placeholder: "https://soundcloud.com/artist/track\nhttps://www.youtube.com/watch?v=…",
    dropLabel: "Drop songs here, or", choosePrompt: "Choose songs to split into stems",
  });
  const ORDER = { vocals: 0, drums: 1, bass: 2, other: 3, instrumental: 1 };
  const S = { cards: new Map(), sig: new Map(), timer: null, player: null };
  const fmt = (s) => { s = Math.max(0, Math.round(s || 0)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
  const PLAY = `<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M6 3.8v12.4a1 1 0 0 0 1.5.86l10-6.2a1 1 0 0 0 0-1.72l-10-6.2A1 1 0 0 0 6 3.8Z"/></svg>`;
  const PAUSE = `<svg viewBox="0 0 20 20" aria-hidden="true"><rect x="4.5" y="3.5" width="4" height="13" rx="1.4"/><rect x="11.5" y="3.5" width="4" height="13" rx="1.4"/></svg>`;

  $("#st-go").onclick = async () => {
    $("#st-msg").textContent = "";
    const files = intake.files(), urls = intake.links();
    if (!files.length && !urls.length) { $("#st-msg").textContent = "Add a link or a song first."; return; }
    $("#st-go").disabled = true;
    try {
      await api("/api/stems", { urls, files, mode: document.querySelector("input[name=st-mode]:checked").value,
                                format: $("#st-format").value });
      intake.clear();
      load();
    } catch (e) { $("#st-msg").textContent = e.message; }
    finally { $("#st-go").disabled = false; }
  };
  $("#st-open").onclick = () => api("/api/stems/x/reveal", {});
  $("#st-clear").onclick = () => api("/api/stems/clear", {}).then(load);

  // ---------------------------------------------------------------- list
  async function load() {
    clearTimeout(S.timer);
    let d;
    try { d = await api("/api/stems"); } catch { S.timer = setTimeout(load, 4000); return; }
    render(d);
    const busy = d.jobs.some((j) => !["done", "error", "cancelled"].includes(j.status));
    if (!$("#tab-stems").hidden || busy) S.timer = setTimeout(load, busy ? 1000 : 6000);
  }

  function render(d) {
    $("#st-count").textContent = d.jobs.length;
    $("#st-device").textContent = d.device === "mps" ? "Using the Mac's graphics chip" : d.device === "cpu" ? "Using the processor (slower)" : "";
    const list = $("#st-jobs");
    if (!d.jobs.length) { list.innerHTML = `<div class="empty">Songs you split show up here, ready to play stem by stem.</div>`; S.cards.clear(); return; }
    if (list.querySelector(".empty")) list.innerHTML = "";
    const ids = new Set(d.jobs.map((j) => j.id));
    for (const [id, el] of S.cards) if (!ids.has(id)) { if (S.player && S.player.id === id) stop(); el.remove(); S.cards.delete(id); }
    let prev = null;
    for (const j of d.jobs) {
      const sig = JSON.stringify([j.status, j.stage, j.progress, j.error, j.title, j.artist, j.stems.map((s) => s.exists)]);
      let el = S.cards.get(j.id);
      if (!el) { el = document.createElement("div"); el.className = "st-job"; S.cards.set(j.id, el); }
      if (S.sig.get(j.id) !== sig) { S.sig.set(j.id, sig); el.innerHTML = jobHTML(j); el.job = j; }
      if (prev ? prev.nextSibling !== el : list.firstChild !== el) list.insertBefore(el, prev ? prev.nextSibling : list.firstChild);
      prev = el;
    }
  }

  function jobHTML(j) {
    const who = j.artist ? `${esc(j.artist)}` : "";
    const head = (extra = "") => `<div class="st-top">
        ${extra}
        <div class="st-title"><b title="${esc(j.title)}">${esc(j.title || "Getting the song…")}</b>
          <small>${who}${who ? " · " : ""}${j.mode === "2" ? "Vocals + instrumental" : "4 stems"} · ${esc(j.format.toUpperCase())}${j.source === "link" ? " · from a link" : ""}</small></div>`;
    if (j.status === "done") {
      const stems = [...j.stems].sort((a, b) => ORDER[a.name] - ORDER[b.name]);
      const missing = stems.some((s) => !s.exists);
      return `${head(`<button class="st-play" data-play="${j.id}" aria-label="Play" ${missing ? "disabled" : ""}>${PLAY}</button>`)}
          <span class="st-time" data-time="${j.id}">0:00 / ${fmt(j.length)}</span></div>
        <div class="st-desk" data-desk="${j.id}">
          ${stems.map((s, i) => `<div class="st-lane" data-lane="${s.name}" style="--c: var(--st-${s.name})">
            <div class="st-name"><b>${esc(s.label)}</b>
              <button class="m" data-mute="${s.name}" aria-pressed="false" title="Mute ${esc(s.label)}">M</button>
              <button class="s" data-solo="${s.name}" aria-pressed="false" title="Solo ${esc(s.label)}">S</button></div>
            <div class="st-wave" data-seek="${j.id}" title="Click to jump here" ${i ? "" : `tabindex="0" role="slider" aria-label="Position in ${esc(j.title)}, ← → to jump 5 seconds" aria-valuemin="0" aria-valuemax="${Math.round(j.length)}" aria-valuenow="0" aria-valuetext="0:00"`}>${waveSVG((j.peaks || {})[s.name])}</div>
          </div>`).join("")}
          <i class="st-head"></i>
        </div>
        <div class="st-foot">
          ${missing ? `<span class="st-err">Some stem files were moved or deleted.</span>` : `<span>Split in ${j.secs ? Math.round(j.secs) + " s" : "—"}. Drag the files from the folder into rekordbox, Serato or your DJ app.</span>`}
          <span class="spacer"></span>
          ${missing ? "" : `<button class="link" data-merge="${j.id}" title="Saves the stems you can hear, mixed together. Use M and S to pick them.">Save as one file</button>`}
          <button class="link" data-reveal="${j.id}">Show in Finder</button>
          <button class="link" data-remove="${j.id}" title="Takes it off this list (History still has it). The files stay.">Remove from list</button>
        </div>`;
    }
    if (j.status === "error" || j.status === "cancelled") {
      return `${head()}<button class="link" data-retry="${j.id}">Try again</button>
          <button class="link" data-remove="${j.id}">Remove from list</button></div>
        <div class="st-err">${j.status === "cancelled" ? "Cancelled." : esc(j.error)}</div>`;
    }
    const pct = Math.round((j.progress || 0) * 100);
    return `${head()}<button class="link" data-cancel="${j.id}">Cancel</button></div>
      <div class="st-run"><span class="stage">${j.status === "queued" ? "Waiting for the song before it…" : esc(j.stage || "Working…")}${pct ? ` ${pct}%` : ""}</span>
        <div class="bar"><i style="width:${pct}%"></i></div></div>`;
  }

  function waveSVG(peaks) {
    if (!peaks || !peaks.length) return "";
    const n = peaks.length, m = 25, y = (v) => (v / 100) * (m - 1);
    const top = peaks.map((v, i) => `L${i} ${(m - y(v)).toFixed(1)}`).join(" ");
    const bot = peaks.map((v, i) => `L${i} ${(m + y(v)).toFixed(1)}`).reverse().join(" ");
    return `<svg viewBox="0 0 ${Math.max(1, n - 1)} 50" preserveAspectRatio="none" aria-hidden="true"><path d="M0 ${m} ${top} ${bot} Z"/></svg>`;
  }

  // ---------------------------------------------------------------- playback (Web Audio, all stems in sync)
  let ctx = null;
  async function play(id) {
    if (S.player && S.player.id === id) { S.player.playing ? pause() : resume(); return; }
    const el = S.cards.get(id), j = el.job;
    const btn = $(`[data-play="${id}"]`, el);
    if (btn.disabled) return;                       // still loading: a second start would play on top of the first
    stop();
    btn.disabled = true; $(`[data-time="${id}"]`, el).textContent = "Loading stems…";
    ctx = ctx || new (window.AudioContext || window.webkitAudioContext)();
    try {
      const bufs = await Promise.all(j.stems.map(async (s) => {
        const ab = await fetch(`/api/stems/${id}/audio/${s.name}`).then((r) => { if (!r.ok) throw new Error("missing"); return r.arrayBuffer(); });
        return [s.name, await ctx.decodeAudioData(ab)];
      }));
      const gains = {};
      for (const [name] of bufs) { const g = ctx.createGain(); g.connect(ctx.destination); gains[name] = g; }
      S.player = { id, el, bufs, gains, offset: 0, started: 0, playing: false,
                   mute: new Set([...el.querySelectorAll("[data-mute][aria-pressed=true]")].map((b) => b.dataset.mute)),
                   solo: new Set([...el.querySelectorAll("[data-solo][aria-pressed=true]")].map((b) => b.dataset.solo)),
                   length: Math.max(...bufs.map(([, b]) => b.duration)) };
      applyMix();
      resume();
    } catch (e) {
      $(`[data-time="${id}"]`, el).textContent = "Couldn't load the stems.";
    } finally { btn.disabled = false; }
  }
  function startSources(at) {
    const p = S.player;
    p.sources = p.bufs.map(([name, b]) => { const s = ctx.createBufferSource(); s.buffer = b; s.connect(p.gains[name]); s.start(0, at); return s; });
    p.sources[0].onended = () => { if (S.player === p && p.playing && now() >= p.length - 0.05) { pause(); p.offset = 0; tick(); } };
  }
  const now = () => S.player.playing ? S.player.offset + (ctx.currentTime - S.player.started) : S.player.offset;
  function resume() {
    const p = S.player; if (!p) return;
    if (ctx.state === "suspended") ctx.resume();
    if (p.offset >= p.length) p.offset = 0;
    startSources(p.offset); p.started = ctx.currentTime; p.playing = true;
    $(`[data-play="${p.id}"]`, p.el).innerHTML = PAUSE; $(`[data-play="${p.id}"]`, p.el).setAttribute("aria-label", "Pause");
    $(`[data-desk="${p.id}"]`, p.el).classList.add("live");
    requestAnimationFrame(tick);
  }
  function pause() {
    const p = S.player; if (!p || !p.playing) return;
    p.offset = now(); p.playing = false;
    p.sources.forEach((s) => { s.onended = null; try { s.stop(); } catch {} });
    $(`[data-play="${p.id}"]`, p.el).innerHTML = PLAY; $(`[data-play="${p.id}"]`, p.el).setAttribute("aria-label", "Play");
  }
  function stop() {
    if (!S.player) return;
    pause();
    const p = S.player;
    const desk = $(`[data-desk="${p.id}"]`, p.el); if (desk) desk.classList.remove("live");
    const t = $(`[data-time="${p.id}"]`, p.el); if (t) t.textContent = `0:00 / ${fmt(p.length)}`;
    S.player = null;
  }
  window.addEventListener("c9:hide", pause);
  function seek(frac) {
    const p = S.player; if (!p) return;
    const was = p.playing; pause(); p.offset = Math.max(0, Math.min(p.length, frac * p.length)); if (was) resume(); else tick();
  }
  function tick() {
    const p = S.player; if (!p) return;
    const t = now();
    const desk = $(`[data-desk="${p.id}"]`, p.el);
    if (desk) { desk.style.setProperty("--p", Math.min(1, t / p.length)); desk.classList.add("live"); }
    const tm = $(`[data-time="${p.id}"]`, p.el); if (tm) tm.textContent = `${fmt(t)} / ${fmt(p.length)}`;
    const sl = p.el.querySelector("[role=slider]"); if (sl) { sl.setAttribute("aria-valuenow", Math.round(t)); sl.setAttribute("aria-valuetext", fmt(t)); }
    if (p.playing) requestAnimationFrame(tick);
  }
  function applyMix() {
    const p = S.player; if (!p) return;
    for (const [name] of p.bufs) {
      const on = p.solo.size ? p.solo.has(name) : !p.mute.has(name);
      p.gains[name].gain.setTargetAtTime(on ? 1 : 0, ctx.currentTime, 0.015);
      const lane = $(`[data-lane="${name}"]`, $(`[data-desk="${p.id}"]`, p.el)); if (lane) lane.classList.toggle("quiet", !on);
    }
  }

  // the stems you can hear (S wins over M): what Save as one file layers together
  function audible(el) {
    const on = (k) => [...el.querySelectorAll(`[data-${k}][aria-pressed=true]`)].map((x) => x.dataset[k]);
    const solo = on("solo"), muted = on("mute");
    return [...el.querySelectorAll("[data-lane]")].map((l) => l.dataset.lane)
      .filter((n) => solo.length ? solo.includes(n) : !muted.includes(n));
  }
  function mergeLabel(el) {
    const b = el.querySelector("[data-merge]"); if (!b) return;
    const names = audible(el), all = names.length === el.querySelectorAll("[data-lane]").length;
    b.textContent = all || names.length < 2 ? "Save as one file"
      : "Save as one file: " + names.map((n) => el.querySelector(`[data-lane="${n}"] .st-name b`).textContent).join(" + ");
  }

  // the stems share one position, so the top waveform moves them all by key
  $("#st-jobs").addEventListener("keydown", (e) => {
    const step = { ArrowLeft: -5, ArrowRight: 5, Home: -1e9, End: 1e9 }[e.key], id = e.target.dataset.seek;
    if (!step || !id || e.metaKey || e.ctrlKey || e.altKey) return;
    e.preventDefault();
    const go = () => { const p = S.player; if (p && p.id === id) seek((now() + step) / p.length); };
    if (S.player && S.player.id === id) go(); else play(id).then(go);
  });

  $("#st-jobs").addEventListener("click", (e) => {
    const b = e.target.closest("button, .st-wave");
    if (!b) return;
    const d = b.dataset, el = b.closest(".st-job");
    if (d.play) play(d.play);
    else if (d.seek) {
      const r = b.getBoundingClientRect(), frac = (e.clientX - r.left) / r.width;
      if (!S.player || S.player.id !== d.seek) play(d.seek).then(() => seek(frac)); else seek(frac);
    } else if (d.mute || d.solo) {
      const name = d.mute || d.solo;
      const pressed = b.getAttribute("aria-pressed") !== "true";
      b.setAttribute("aria-pressed", String(pressed));
      mergeLabel(el);
      if (S.player && S.player.el === el) {
        const set = d.mute ? S.player.mute : S.player.solo; pressed ? set.add(name) : set.delete(name); applyMix();
      } else {
        // not playing yet: show it now, applied when it starts
        el.querySelectorAll(`[data-lane]`).forEach((lane) => {
          const solos = [...el.querySelectorAll("[data-solo][aria-pressed=true]")].map((x) => x.dataset.solo);
          const muted = el.querySelector(`[data-mute="${lane.dataset.lane}"]`).getAttribute("aria-pressed") === "true";
          lane.classList.toggle("quiet", solos.length ? !solos.includes(lane.dataset.lane) : muted);
        });
      }
    } else if (d.merge) {
      const names = audible(el), all = names.length === el.querySelectorAll("[data-lane]").length;
      if (names.length < 2 || all) { alert("Pick the stems to save first: press S on each one you want (for example Vocals and Melody), then Save as one file."); return; }
      b.disabled = true; b.textContent = "Saving…";
      api(`/api/stems/${d.merge}/merge`, { names })
        .then((r) => { b.textContent = "Saved: " + r.file; })
        .catch((err) => { alert(err.message); mergeLabel(el); })
        .finally(() => { b.disabled = false; setTimeout(() => mergeLabel(el), 4000); });
    } else if (d.reveal) api(`/api/stems/${d.reveal}/reveal`, {});
    else if (d.remove) { if (S.player && S.player.id === d.remove) stop(); api(`/api/stems/${d.remove}/remove`, {}).then(load); }
    else if (d.cancel) api(`/api/stems/${d.cancel}/cancel`, {}).then(load);
    else if (d.retry) api(`/api/stems/${d.retry}/retry`, {}).then(load);
  });
  document.addEventListener("c9:tab", (e) => { if (e.detail === "stems") load(); else if (S.player && S.player.playing) pause(); });
  load();
})();
