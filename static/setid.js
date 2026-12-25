// Cloud Catch tab (was Set ID): identify the songs in a DJ set, see which you have, and get the rest.
(() => {
  const { api, esc } = window.C9Media;
  const $ = (s, el = document) => el.querySelector(s);
  const card = $('[data-intake="setid"]');
  const intake = C9Media.mount(card, {
    tab: "setid", linkLabel: "Links to sets or videos on YouTube, SoundCloud, Mixcloud, TikTok, Instagram, Twitch, X or Facebook, one per line",
    placeholder: "https://www.youtube.com/watch?v=…\nhttps://soundcloud.com/dj/live-at-…",
    dropLabel: "Drop a set recording here, or", choosePrompt: "Choose a recording of a set",
  });
  const S = { open: new Set(), full: {}, timer: null, audio: new Audio(), playing: null, firstLoad: true, clip: new Audio(), clipOf: null };
  const DONE = ["done", "error", "cancelled"];
  const ts = (sec) => { sec = Math.max(0, Math.round(sec || 0)); const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), x = sec % 60;
    return h ? `${h}:${String(m).padStart(2, "0")}:${String(x).padStart(2, "0")}` : `${m}:${String(x).padStart(2, "0")}`; };
  const keyOf = (e) => `${e.key || e.tl_key}:${e.occ || 0}`;

  $("#si-go").onclick = async () => {
    $("#si-msg").textContent = "";
    const files = intake.files().map((f) => f.path), urls = intake.links();
    if (!files.length && !urls.length) { $("#si-msg").textContent = "Add a link to a set or a recording first."; return; }
    $("#si-go").disabled = true;
    try {
      const r = await api("/api/setid", { urls, files });
      r.added.forEach((id) => S.open.add(id));
      intake.clear(); load();
    } catch (e) { $("#si-msg").textContent = e.message; }
    finally { $("#si-go").disabled = false; }
  };

  // ---------------------------------------------------------------- loading
  async function load() {
    clearTimeout(S.timer);
    let d;
    try { d = await api("/api/setid"); } catch { S.timer = setTimeout(load, 4000); return; }
    if (S.firstLoad && d.jobs.length) { S.open.add(d.jobs[0].id); S.firstLoad = false; }
    await Promise.all(d.jobs.filter((j) => S.open.has(j.id)).map(async (j) => {
      const f = S.full[j.id];
      if (!f || !DONE.includes(j.status) || f.status !== j.status || f.songs !== j.songs || j.sound_status === "working" || f.sound_status !== j.sound_status || Date.now() - f._at > 4000) {
        try { S.full[j.id] = Object.assign(await api(`/api/setid/${j.id}`), { _at: Date.now() }); } catch {}
      }
    }));
    render(d);
    const busy = d.jobs.some((j) => !DONE.includes(j.status) || j.sound_status === "working");
    if (!$("#tab-setid").hidden || busy) S.timer = setTimeout(load, busy ? 1500 : 5000);
  }

  function render(d) {
    $("#si-count").textContent = d.jobs.length;
    $("#si-limit").innerHTML = d.limit && d.limit.state === "paused"
      ? `<div class="limit"><b>Recognition is pausing for ${ts(d.limit.seconds)}.</b> It was asked to slow down; listening continues on its own.</div>` : "";
    const list = $("#si-jobs");
    if (!d.jobs.length) { list.innerHTML = `<div class="empty">Sets you catch songs from show up here.</div>`; return; }
    const keep = new Set(d.jobs.map((j) => j.id));
    list.querySelectorAll(":scope > .si-job").forEach((el) => { if (!keep.has(el.dataset.id)) el.remove(); });
    list.querySelector(".empty")?.remove();
    let prev = null;
    for (const j of d.jobs) {
      let el = list.querySelector(`:scope > .si-job[data-id="${j.id}"]`);
      if (!el) { el = document.createElement("div"); el.className = "si-job"; el.dataset.id = j.id; }
      const full = S.open.has(j.id) ? S.full[j.id] : null;
      const sig = JSON.stringify([j, full && full.entries, S.open.has(j.id), full && full.status, full && full.sound]);
      if (el.dataset.sig !== sig) {
        // keep the list's scroll and any open "Where to get it" while it updates
        el.dataset.sig = sig; el.innerHTML = jobHTML(j, full);
        if (S.playing === j.id) el.querySelector(".si-ribbon")?.classList.add("live");
      }
      if (prev ? prev.nextSibling !== el : list.firstChild !== el) list.insertBefore(el, prev ? prev.nextSibling : list.firstChild);
      prev = el;
    }
  }

  // ---------------------------------------------------------------- one set
  function tally(j) {
    if (!j.songs && !DONE.includes(j.status)) return "";
    const miss = j.songs - j.have;
    return `<div class="si-tally"><span>${j.songs} song${j.songs === 1 ? "" : "s"}</span>
      ${j.status === "done" ? `<span class="have">${j.have} you have</span><span class="miss">${miss} to get</span>` : ""}
      ${j.ids ? `<span class="ids">${j.ids} not recognized</span>` : ""}
      ${j.posted ? `<span>Posted tracklist: ${j.posted} lines</span>` : ""}</div>`;
  }

  function jobHTML(j, full) {
    const open = S.open.has(j.id);
    const running = !DONE.includes(j.status);
    const cover = j.cover ? `<img class="si-cover" src="${esc(j.cover)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : `<div class="si-cover"></div>`;
    let state = "";
    if (running) state = `<div class="si-run">${j.status === "queued" ? "Waiting for the set before it…" : esc(j.stage || "Working…")}
        ${j.status === "working" && j.progress ? ` ${Math.round(j.progress * 100)}% listened` : ""}</div>`;
    if (j.status === "error") state = `<div class="si-err">${esc(j.error)}</div>`;
    if (j.status === "cancelled") state = `<div class="si-err">Cancelled.</div>`;
    const actions = running ? `<button class="link" data-cancel="${j.id}">Cancel</button>`
      : j.status === "done" ? "" : `<button class="link" data-retry="${j.id}">Try again</button>`;
    return `<div class="si-top">${cover}
        <div class="si-title"><b title="${esc(j.title)}">${esc(j.title || "Reading the set…")}</b>
          <small>${j.artist ? esc(j.artist) + " · " : ""}${j.duration ? ts(j.duration) : ""}${j.page_url ? ` · <a href="${esc(j.page_url)}" target="_blank" rel="noopener noreferrer">Open the set's page</a>` : ""}</small>
          ${tally(j)}</div>
        ${actions}
        ${!running ? `<button class="link" data-remove="${j.id}" title="Takes it off this list (History still has it). Your music files aren't touched.">Remove from list</button>` : ""}
        <button class="link" data-toggle="${j.id}" aria-expanded="${open}">${open ? "Hide songs" : "Show songs"}</button>
      </div>
      ${state}
      ${open && full ? detailHTML(j, full) : ""}`;
  }

  function spans(full) {
    const es = full.entries || [], dur = full.duration || 1;
    return es.map((e, i) => {
      if (e.time == null) return null;
      let end = dur;
      for (let k = i + 1; k < es.length; k++) if (es[k].time != null && es[k].time > e.time) { end = es[k].time; break; }
      if (e.heard && !e.id_gap) end = Math.min(end, Math.max(e.heard[1], e.time + 30));
      return { e, a: e.time / dur, b: Math.min(1, end / dur) };
    }).filter(Boolean);
  }

  function detailHTML(j, full) {
    const es = full.entries || [];
    const ribbon = `<div class="si-ribbon ${S.playing === j.id ? "live" : ""}" data-ribbon="${j.id}" title="Click to listen from here">
        ${j.status === "working" ? `<i class="si-scan" style="width:${(j.progress || 0) * 100}%"></i>` : ""}
        ${spans(full).map(({ e, a, b }) => `<i class="si-seg ${e.id_gap ? "gap" : e.from_tracklist ? "posted" : e.have_exact ? "have" : ""}"
            style="left:${a * 100}%;width:${Math.max(0.3, (b - a) * 100)}%" title="${esc(ts(e.time))} ${esc(e.artist)} - ${esc(e.title)}"></i>`).join("")}
        <i class="si-head"></i></div>
      <div class="si-axis"><span>0:00</span><span>${ts((full.duration || 0) / 2)}</span><span>${ts(full.duration)}</span></div>
      <div class="si-key"><span><i class="have"></i>You have it</span><span><i></i>To get</span>
        <span><i class="gap"></i>Not recognized</span>
        ${full.tracklist && full.tracklist.length ? `<span><i class="posted"></i>Only in the posted tracklist</span>` : ""}</div>`;
    const done = j.status === "done";
    const missing = es.filter((e) => !e.id_gap && !e.have_exact && !e.download);
    const looking = es.filter((e) => e.download && ["waiting", "searching"].includes(e.download.status)).length;
    const actions = es.length ? `<div class="si-actions">
        ${looking ? `<span class="dl-note">Finding ${looking} song${looking > 1 ? "s" : ""} on YouTube, one at a time. Each one found goes to Downloads.</span>`
          : done && missing.length ? `<button class="primary small" data-dlall="${j.id}">Download the ${missing.length} you don't have</button>` : ""}
        ${done ? `<button class="small" data-m3u="${j.id}" title="Saves an M3U8 playlist of the songs you have, in set order, to Cloud9Music / Sets">Save playlist</button>` : ""}
        <button class="small" data-copy-tl="${j.id}">Copy tracklist</button>
        ${done ? `<button class="link" data-tosound="${j.id}">In this set's sound ↓</button>` : ""}
        <span class="spacer"></span>
        ${done ? `<button class="link" data-recheck="${j.id}" title="After downloading songs or plugging in a drive">Check my library again</button>` : ""}
      </div>` : "";
    const rows = es.map((e) => rowHTML(j, e, full)).join("");
    return ribbon + actions + (rows ? `<div class="si-list">${rows}</div>`
      : `<div class="si-posted">${j.status === "working" ? "Listening… songs appear here as they're recognized." : "No songs were recognized in this recording."}</div>`)
      + (done && es.length ? soundHTML(j, full) : "");
  }

  // ---------------------------------------------------------------- in this set's sound
  const DIM_NAME = { rhythm: "rhythm", bass: "bass", texture: "texture", harmony: "harmony", energy: "energy" };
  const clipLook = (path) => S.clipOf !== path ? "▶" : S.clip.src ? "■" : "…";
  function soundRow(j, m) {
    const why = m.closest.map((d) => DIM_NAME[d]).join(" & ");
    return `<div class="snd-row" title="${esc(Object.entries(m.scores).map(([d, v]) => `${d} ${Math.round(v)}`).join(" · "))}">
      <span class="snd-score">${m.score}%</span>
      <button class="play ${S.clipOf === m.path ? "on" : ""}" data-clip="${esc(m.path)}" title="Preview 30 seconds"
        aria-label="${S.clipOf === m.path ? "Stop preview of" : "Preview"} ${esc(m.name)}">${clipLook(m.path)}</button>
      <div><div class="snd-name" title="${esc(m.name)}">${esc(m.name)}</div>
        <small>${esc(m.where)} · closest in ${esc(why)}${m.like ? ` · like <button class="link" data-seekto="${j.id}" data-time="${m.like_time ?? 0}">${esc(m.like)}</button>` : ""}</small></div>
      <button class="link" data-show="${esc(m.path)}">Show in Finder</button></div>`;
  }
  function soundHTML(j, full) {
    const s = full.sound;
    const intro = `<h3 tabindex="-1">In this set's sound</h3>`;
    if (!s) return `<div class="si-sound">${intro}<span class="hint">Tracks from your downloads and rekordbox library that sound like the songs in this set, by rhythm, bass, texture, harmony and energy. The first time, your library is measured once and saved: about 3–4 minutes per 1,000 tracks.</span>
      <button class="small" data-sound="${j.id}">Find tracks in its sound</button></div>`;
    if (s.status === "working") return `<div class="si-sound">${intro}<span class="hint">${esc(s.stage || "Working…")}</span></div>`;
    if (s.status === "error") return `<div class="si-sound">${intro}<span class="bad">${esc(s.error)}</span>
      <button class="link" data-sound="${j.id}">Try again</button></div>`;
    const ms = s.matches || [];
    return `<div class="si-sound">${intro}<span class="hint">${ms.length ? `The ${ms.length} closest of ${(s.searched || 0).toLocaleString()} tracks in your library, leaving out the ones already in the set.` : "Nothing in your library to compare with yet."}
      <button class="link" data-sound="${j.id}" title="After downloading songs or plugging in a drive">Search again</button></span>
      ${ms.map((m) => soundRow(j, m)).join("")}</div>`;
  }

  function rowHTML(j, e, full) {
    const playingHere = S.playing === j.id && e.time != null && S.audio.currentTime >= e.time;
    if (e.id_gap) {
      const near = (full?.sound?.ids || {})[e.key] || [];
      return `<div class="si-row" data-k="${esc(keyOf(e))}">
        <button class="si-t" data-seekto="${j.id}" data-time="${e.time}">${ts(e.time)}</button>
        <div class="si-art gap">ID</div>
        <div class="si-song"><b>Not recognized</b><small>${ts(e.time)} – ${ts(e.end)}. Could be an unreleased track, an edit, or a long blend.</small>
          ${near.length ? `<div class="snd-id">Sounds closest to, in your library: ${near.map((m) => `${esc(m.name)} (${m.score}%)`).join(" · ")}</div>` : ""}</div>
        <div class="si-have"></div></div>`;
    }
    const tags = [];
    if (e.in_tracklist) tags.push(`<span class="ok">In the posted tracklist</span>`);
    if (e.from_tracklist) tags.push(`<span class="warn" title="Listed in the set's description, but it wasn't recognized in the audio">Posted tracklist only</span>`);
    if (e.confidence === "check") tags.push(`<span class="warn" title="Recognized in only one clip. Give it a listen to check.">Heard once</span>`);
    if (e.genre) tags.push(`<span>${esc(e.genre)}</span>`);
    if (e.label) tags.push(`<span>${esc(e.label)}</span>`);
    const art = e.cover ? `<img class="si-art" src="${esc(e.cover)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : `<div class="si-art"></div>`;
    return `<div class="si-row ${playingHere ? "" : ""}" data-k="${esc(keyOf(e))}">
      ${e.time != null ? `<button class="si-t" data-seekto="${j.id}" data-time="${e.time}" title="Listen from here">${ts(e.time)}</button>` : `<span class="si-t">–</span>`}
      ${art}
      <div class="si-song"><b title="${esc(e.title)}">${esc(e.title)}</b><small>${esc(e.artist)}</small>
        ${tags.length ? `<div class="si-tags">${tags.join("")}</div>` : ""}</div>
      <div class="si-have">${haveHTML(j, e)}</div></div>`;
  }

  function haveHTML(j, e) {
    if (j.status !== "done" && !e.have) return `<span class="hint">Checking your library after listening…</span>`;
    const list = (hs) => `<ul>${hs.map((h) => `<li title="${esc(h.path || "")}"><span class="nm">${esc(h.rekordbox ? "rekordbox" : h.drive || "File")}${h.rekordbox && h.drive ? ` on ${esc(h.drive)}` : ""}: ${esc(h.name)}</span>
        ${h.path ? `<button class="link" data-show="${esc(h.path)}">Show in Finder</button>` : ""}</li>`).join("")}</ul>`;
    const have = e.have || [];
    if (e.have_exact) return `<span class="yes">✓ You have it</span>${list(have.filter((h) => h.on_disk && !h.other_version).slice(0, 3))}`;
    let out = "";
    const other = have.filter((h) => h.other_version && h.on_disk);
    const offline = have.filter((h) => !h.on_disk && !h.other_version);
    if (other.length) out += `<span class="alt">You have another version</span>${list(other.slice(0, 2))}`;
    if (offline.length) out += `<span class="alt">In rekordbox, but the file isn't on this Mac or a connected drive</span>`;
    if (!other.length && !offline.length) out += `<span class="no">Not in your library</span>`;
    const dl = e.download;
    if (dl && dl.status === "searching") out += `<div class="dl-note">Looking for it on YouTube…</div>`;
    else if (dl && dl.status === "waiting") out += `<div class="dl-note">Waiting its turn to be looked up on YouTube…</div>`;
    else if (dl && dl.status === "queued") out += `<div class="dl-note">✓ ${esc(dl.note)}</div>`;
    else if (dl && dl.status === "none") out += `<div class="dl-note">${esc(dl.note)}${dl.candidate ? ` <a href="${esc(dl.candidate)}" target="_blank" rel="noopener noreferrer">Possible match</a>` : ""}</div>`;
    else if (j.status === "done") out += ` <button class="link" data-dl="${j.id}" data-key="${esc(keyOf(e))}">Download</button>`;
    if (e.sources && e.sources.sources) out += `<div class="where-wrap">${whereHTML({ id: `si-${j.id}-${keyOf(e)}`, sources: e.sources })}</div>`;
    return out;
  }

  // ---------------------------------------------------------------- listening to the set
  S.audio.preload = "none";
  function listen(id, t) {
    playClip(null);
    if (S.playing !== id) { S.audio.src = `/api/setid/${id}/audio`; S.playing = id; }
    const go = () => { S.audio.currentTime = t; S.audio.play().catch(() => {}); };
    S.audio.readyState >= 1 ? go() : S.audio.addEventListener("loadedmetadata", go, { once: true });
    if (S.audio.readyState < 1) S.audio.load();
    document.querySelectorAll(".si-ribbon").forEach((r) => r.classList.toggle("live", r.dataset.ribbon === id));
    requestAnimationFrame(follow);
  }
  function follow() {
    if (!S.playing) return;
    const full = S.full[S.playing], r = document.querySelector(`[data-ribbon="${S.playing}"]`);
    if (r && full && full.duration) r.style.setProperty("--p", S.audio.currentTime / full.duration);
    if (full) {
      const t = S.audio.currentTime;
      let cur = null;
      for (const e of full.entries || []) if (e.time != null && e.time <= t) cur = keyOf(e);
      document.querySelectorAll(`.si-job[data-id="${S.playing}"] .si-row`).forEach((row) => row.classList.toggle("on", row.dataset.k === cur));
    }
    if (!S.audio.paused) requestAnimationFrame(follow);
  }
  S.audio.addEventListener("play", () => requestAnimationFrame(follow));

  // 30 seconds of a sound match; the set pauses meanwhile. null, or the one that's playing: stop.
  function clipButtons() {
    document.querySelectorAll("#si-jobs [data-clip]").forEach((b) => {
      const on = b.dataset.clip === S.clipOf;
      b.classList.toggle("on", on); b.textContent = clipLook(b.dataset.clip);
      b.setAttribute("aria-label", b.getAttribute("aria-label").replace(/^(Stop preview of|Preview)/, on ? "Stop preview of" : "Preview"));
    });
  }
  async function playClip(path, btn) {
    const again = S.clipOf === path;
    S.clip.pause(); S.clip.removeAttribute("src");
    S.clipOf = again ? null : path;
    clipButtons();
    if (!S.clipOf) return;
    S.audio.pause();
    try {
      const { url } = await api("/api/setid/preview", { path });
      if (S.clipOf !== path) return;            // you clicked something else meanwhile
      S.clip.src = url;
      await S.clip.play();
    } catch (err) {
      if (S.clipOf !== path) return;
      S.clipOf = null;
      const small = btn.closest(".snd-row").querySelector("small");
      small.className = "bad"; small.textContent = `Couldn't preview: ${err.message}`;
    }
    clipButtons();
  }
  S.clip.onended = () => playClip(null);

  const tracklistText = (full) => (full.entries || []).map((e) =>
    `${e.time != null ? ts(e.time) + " " : ""}${e.id_gap ? "ID - ID" : `${e.artist} - ${e.title}`}`).join("\n");

  $("#si-jobs").addEventListener("toggle", (e) => { if (typeof onToggle === "function") onToggle(e); }, true);
  $("#si-jobs").addEventListener("click", async (e) => {
    const r = e.target.closest(".si-ribbon");
    if (r && !e.target.closest("button")) {
      const full = S.full[r.dataset.ribbon]; if (!full) return;
      const b = r.getBoundingClientRect();
      listen(r.dataset.ribbon, ((e.clientX - b.left) / b.width) * (full.duration || 0));
      return;
    }
    const b = e.target.closest("button"); if (!b) return;
    const d = b.dataset;
    if (d.toggle) { S.open.has(d.toggle) ? S.open.delete(d.toggle) : S.open.add(d.toggle); load(); }
    else if (d.seekto) {
      if (S.playing === d.seekto && !S.audio.paused && Math.abs(S.audio.currentTime - +d.time) < 2) S.audio.pause();
      else listen(d.seekto, +d.time);
    }
    else if (d.cancel) api(`/api/setid/${d.cancel}/cancel`, {}).then(load);
    else if (d.retry) api(`/api/setid/${d.retry}/retry`, {}).then(load);
    else if (d.remove) {
      if (S.playing === d.remove) { S.audio.pause(); S.playing = null; }
      playClip(null);
      api(`/api/setid/${d.remove}/remove`, {}).then(load);
    }
    else if (d.recheck) api(`/api/setid/${d.recheck}/recheck`, {}).then(() => setTimeout(load, 400));
    else if (d.sound) {
      b.disabled = true;
      try { await api(`/api/setid/${d.sound}/sound`, {}); } catch (err) { b.textContent = err.message; }
      if (S.full[d.sound]) S.full[d.sound]._at = 0;   // fetch the set again now
      setTimeout(load, 300);
    }
    else if (d.tosound) {
      const h = b.closest(".si-job").querySelector(".si-sound h3");
      h.scrollIntoView({ block: "start" }); h.focus({ preventScroll: true });
    }
    else if (d.clip) playClip(d.clip, b);
    else if (d.show) api("/api/setid/reveal", { path: d.show });
    else if (d.copyTl) {
      const full = S.full[d.copyTl];
      if (full) api("/api/copy", { text: tracklistText(full) }).then(() => { b.textContent = "Copied"; setTimeout(() => { b.textContent = "Copy tracklist"; }, 1500); });
    }
    else if (d.m3u) {
      try { const r2 = await api(`/api/setid/${d.m3u}/playlist`, {}); b.textContent = `Saved (${r2.tracks} songs)`; }
      catch (err) { b.textContent = err.message; }
      setTimeout(() => { b.textContent = "Save playlist"; }, 3000);
    }
    else if (d.dl || d.dlall) {
      const id = d.dl || d.dlall, full = S.full[id];
      const keys = d.dl ? [d.key] : (full.entries || []).filter((x) => !x.id_gap && !x.have_exact && !x.download).map(keyOf);
      b.disabled = true;
      await api(`/api/setid/${id}/download`, { keys });
      setTimeout(load, 600);
    }
  });
  document.addEventListener("c9:tab", (e) => { if (e.detail === "setid") load(); });
  window.addEventListener("c9:hide", () => { S.audio.pause(); S.clip.pause(); S.clipOf = null; clipButtons(); });
  window.C9Catch = { open: (id) => { S.open.add(id); load(); } };
  load();
})();
