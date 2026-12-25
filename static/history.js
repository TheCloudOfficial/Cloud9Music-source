// History by date: a calendar of the month (days with something are marked, with how many), and what was
// done on the picked day. One window for Downloads, Sets, Stems and Cloud Catch; any [data-history] opens it.
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const api = (path, body) => fetch(path, { method: body === undefined ? "GET" : "POST",
    headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) })
    .then(async (r) => { const j = await r.json().catch(() => { throw new Error("Cloud9Music couldn't answer that. Try again."); }); if (!r.ok) throw new Error(j.error || r.statusText); return j; });
  const KINDS = { downloads: "Downloads", sets: "Sets", stems: "Stems", catch: "Cloud Catch" };
  const NOUN = { downloads: ["download", "downloads"], sets: ["set", "sets"], stems: ["song split", "songs split"],
                 catch: ["set caught", "sets caught"] };
  const pad = (n) => String(n).padStart(2, "0");
  const ymd = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const H = { kind: "downloads", month: null, day: null, days: {}, lastFocus: null };

  const box = document.createElement("div");
  box.className = "hist-wrap"; box.hidden = true;
  box.innerHTML = `<div class="hist" role="dialog" aria-modal="true" aria-labelledby="hist-title">
      <div class="hist-head"><h2 id="hist-title">History</h2>
        <div class="seg hist-kinds" role="radiogroup" aria-label="What to show">${Object.entries(KINDS).map(([k, l]) =>
          `<label><input type="radio" name="hist-kind" value="${k}"><span>${l}</span></label>`).join("")}</div>
        <button class="link hist-x" aria-label="Close history">Close</button></div>
      <div class="hist-body">
        <div class="cal" aria-label="Calendar">
          <div class="cal-top"><button class="cal-nav" data-step="-1" aria-label="Previous month">‹</button>
            <b class="cal-month"></b><button class="cal-nav" data-step="1" aria-label="Next month">›</button></div>
          <div class="cal-grid" role="grid"></div>
          <button class="link cal-today">Today</button>
        </div>
        <div class="hist-day"><h3 class="hist-date"></h3><div class="hist-items"></div></div>
      </div></div>`;
  document.body.appendChild(box);

  // ------------------------------------------------------------ calendar
  async function loadMonth() {
    const m = `${H.month.getFullYear()}-${pad(H.month.getMonth() + 1)}`;
    $(".cal-month", box).textContent = H.month.toLocaleDateString(undefined, { month: "long", year: "numeric" });
    try { const r = await api(`/api/history/${H.kind}/month?m=${m}`); H.days = r.days; H.latest = r.latest; }
    catch { H.days = {}; }
    drawGrid();
  }
  function drawGrid() {
    const first = new Date(H.month.getFullYear(), H.month.getMonth(), 1);
    const lead = (first.getDay() + 6) % 7;                      // weeks start on Monday
    const n = new Date(H.month.getFullYear(), H.month.getMonth() + 1, 0).getDate();
    const today = ymd(new Date()), top = Math.max(1, ...Object.values(H.days));
    const names = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"].map((d) => `<span class="cal-dow">${d}</span>`).join("");
    let cells = "";
    for (let i = 0; i < lead; i++) cells += `<span></span>`;
    for (let d = 1; d <= n; d++) {
      const key = `${H.month.getFullYear()}-${pad(H.month.getMonth() + 1)}-${pad(d)}`, c = H.days[key] || 0;
      const [one, many] = NOUN[H.kind];
      cells += `<button class="cal-day ${c ? "has" : ""} ${key === H.day ? "on" : ""} ${key === today ? "today" : ""}"
        data-day="${key}" style="--heat:${c ? 0.25 + 0.75 * c / top : 0}" aria-pressed="${key === H.day}"
        aria-label="${new Date(key + "T12:00").toDateString()}${c ? `, ${c} ${c === 1 ? one : many}` : ""}">
        <span>${d}</span>${c ? `<i>${c}</i>` : ""}</button>`;
    }
    $(".cal-grid", box).innerHTML = names + cells;
  }

  // ------------------------------------------------------------ one day
  const time = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const isWeb = (u) => /^https?:\/\//i.test(u || "");
  const STATUS = { done: ["Downloaded", "ok"], skipped: ["Already had it", "ok"], error: ["Failed", "bad"],
                   locked: ["Locked", "lock"], working: ["Working", ""], queued: ["Waiting", ""],
                   cancelled: ["Cancelled", "bad"], checking: ["Checking", ""] };

  function itemHTML(it) {
    const d = it.data || {};
    const btn = (attr, label) => `<button class="link" ${attr}>${label}</button>`;
    let side = "", extra = "";
    if (H.kind === "downloads") {
      const [lab, cls] = STATUS[d.status] || [d.status || "", ""];
      side = `<span class="hist-st ${cls}">${d.earlier ? "In your downloads" : lab}</span>`;
      extra = [d.file && d.exists ? btn(`data-reveal="${esc(d.file)}"`, "Show in Finder") : d.file ? `<span class="ta">File moved or deleted</span>` : "",
               isWeb(d.page_url || d.url) ? `<a class="link" href="${esc(d.page_url || d.url)}" target="_blank" rel="noopener noreferrer">Open page</a>` : "",
               (d.status === "error" || d.status === "locked" || (d.file && !d.exists)) && isWeb(d.url) ? btn(`data-again="${esc(d.url)}" data-fmt="${esc(d.format || "mp3")}"`, "Download again") : ""].join(" ");
      if (d.playlist) extra = `<span class="ta">from ${esc(d.playlist)}</span> ` + extra;
      if (d.error && d.status !== "done") extra += `<div class="hist-err">${esc(d.error)}</div>`;
    } else if (H.kind === "sets") {
      const m3u = d.exported && d.exported.m3u8;
      side = m3u ? `<span class="hist-st ok">Saved as a playlist</span>` : `<span class="hist-st">Built</span>`;
      extra = (m3u ? btn(`data-reveal="${esc(m3u)}"`, "Show playlist file") : "") +
        `<details class="hist-tracks"><summary>Tracks (${(d.tracks || []).length})</summary><ol>${(d.tracks || []).map((t) =>
          `<li>${esc(t.artist ? `${t.artist} - ${t.title}` : t.title)}${t.bpm ? ` <span class="ta">${Math.round(t.bpm)} BPM${t.camelot ? " · " + esc(t.camelot) : ""}</span>` : ""}</li>`).join("")}</ol></details>`;
    } else if (H.kind === "stems") {
      const [lab, cls] = d.status === "done" ? ["Split", "ok"] : (STATUS[d.status] || [d.status, ""]);
      side = `<span class="hist-st ${cls}">${lab}</span>`;
      extra = `<span class="ta">${d.mode === "2" ? "Vocals + instrumental" : "4 stems"} · ${esc((d.format || "").toUpperCase())}</span> ` +
        (d.exists ? btn(`data-reveal="${esc(d.out_dir)}"`, "Show in Finder") : d.status === "done" ? `<span class="ta">Files moved or deleted</span>` : "") +
        (d.hidden ? " " + btn(`data-unhide="stems:${esc(it.key)}"`, "Put back on the Stems list") : "");
    } else {
      const [lab, cls] = d.status === "done" ? [`${d.songs} songs · ${d.have} you have`, "ok"] : (STATUS[d.status] || [d.status, ""]);
      side = `<span class="hist-st ${cls}">${esc(lab)}</span>`;
      extra = btn(`data-open-catch="${esc(it.key)}"`, d.hidden ? "Put back and open" : "Open in Cloud Catch") +
        (isWeb(d.page_url) ? ` <a class="link" href="${esc(d.page_url)}" target="_blank" rel="noopener noreferrer">Set's page</a>` : "") +
        (d.top && d.top.length ? `<div class="ta hist-top">${d.top.map(esc).join(" · ")}${d.songs > d.top.length ? " …" : ""}</div>` : "");
    }
    return `<div class="hist-item"><span class="hist-time">${d.no_time ? "" : time(it.ts)}</span>
      <div class="hist-main"><b title="${esc(it.title)}">${esc(it.title)}</b>${it.subtitle ? `<small>${esc(it.subtitle)}</small>` : ""}
        <div class="hist-acts">${extra}</div></div>${side}</div>`;
  }

  async function loadDay() {
    const dt = new Date(H.day + "T12:00");
    $(".hist-date", box).textContent = dt.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric", year: "numeric" });
    $(".hist-items", box).innerHTML = `<div class="hint">Loading…</div>`;
    try {
      const r = await api(`/api/history/${H.kind}/day?d=${H.day}`);
      const [, many] = NOUN[H.kind];
      $(".hist-items", box).innerHTML = r.items.map(itemHTML).join("")
        || `<div class="empty">No ${many} on this day. Days with a number on the calendar have some.</div>`;
    } catch (e) { $(".hist-items", box).innerHTML = `<div class="hist-err">${esc(e.message)}</div>`; }
  }

  // ------------------------------------------------------------ open / close / actions
  async function open(kind) {
    H.kind = KINDS[kind] ? kind : "downloads";
    box.querySelector(`input[value="${H.kind}"]`).checked = true;
    if (box.hidden) {                       // also runs when you switch kind inside the window
      H.lastFocus = document.activeElement;
      box.hidden = false;
      document.body.classList.add("hist-open");
      $(".hist-x", box).focus();
      behind(true);
    }
    let r = {};
    try { r = await api(`/api/history/${H.kind}/month?m=${ymd(new Date()).slice(0, 7)}`); } catch {}
    H.day = (r.days && Object.keys(r.days).length) ? (r.days[ymd(new Date())] ? ymd(new Date()) : r.latest || ymd(new Date()))
            : (r.latest || ymd(new Date()));
    H.month = new Date(H.day + "T12:00"); H.month.setDate(1);
    await loadMonth(); loadDay();
  }
  // nothing behind the window can be clicked, tabbed to or read out while it's open
  const behind = (off) => [...document.body.children].forEach((el) => { if (el !== box) el.inert = off; });
  function close() {
    behind(false);
    box.hidden = true; document.body.classList.remove("hist-open");
    if (H.lastFocus && H.lastFocus.focus) H.lastFocus.focus();
  }
  box.addEventListener("click", async (e) => {
    if (e.target === box) return close();
    const b = e.target.closest("button"); if (!b) return;
    const d = b.dataset;
    if (b.classList.contains("hist-x")) close();
    else if (d.step) { H.month.setMonth(H.month.getMonth() + +d.step); loadMonth(); }
    else if (b.classList.contains("cal-today")) { H.day = ymd(new Date()); H.month = new Date(); H.month.setDate(1); loadMonth(); loadDay(); }
    else if (d.day) { H.day = d.day; drawGrid(); loadDay(); }
    else if (d.reveal) api("/api/history/reveal", { path: d.reveal }).catch((err) => { b.textContent = err.message; });
    else if (d.again) { b.disabled = true; await api("/api/download", { urls: d.again, format: d.fmt }); b.textContent = "Added to Downloads"; }
    else if (d.unhide) {
      const [, id] = d.unhide.split(":"); await api(`/api/stems/${id}/unhide`, {});
      close(); document.querySelector('[data-tab="stems"]').click();
    } else if (d.openCatch) {
      await api(`/api/setid/${d.openCatch}/unhide`, {});
      close(); document.querySelector('[data-tab="setid"]').click();
      if (window.C9Catch) window.C9Catch.open(d.openCatch);
    }
  });
  box.addEventListener("change", (e) => {
    if (e.target.name === "hist-kind") { H.kind = e.target.value; open(H.kind); }
  });
  document.addEventListener("keydown", (e) => { if (!box.hidden && e.key === "Escape") { e.preventDefault(); close(); } });
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-history]");
    if (b && !box.contains(b)) open(b.dataset.history);
  });
  window.C9History = { open };
})();
