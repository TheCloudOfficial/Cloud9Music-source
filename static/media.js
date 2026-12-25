// Getting audio into the Stems and Cloud Catch tabs: links, dropped / chosen files, and a search of this Mac,
// connected drives and the rekordbox library. Each tab mounts one intake: C9Media.mount(card, options).
(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const api = (path, body) => fetch(path, { method: body === undefined ? "GET" : "POST",
    headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) })
    .then(async (r) => { const j = await r.json().catch(() => { throw new Error("Cloud9Music couldn't answer that. Try again."); }); if (!r.ok) throw new Error(j.error || r.statusText); return j; });
  const base = (p) => p.split("/").pop();
  const CLOUD = `<svg class="mark" viewBox="0 0 40 28" aria-hidden="true"><path d="M10 25H30A6 6 0 0 0 31.5 13.2A9 9 0 0 0 14.6 10.6A7.5 7.5 0 0 0 10 25Z"/></svg>`;
  const intakes = [];

  function mount(card, opt) {
    const body = $(".in-body", card);
    body.innerHTML = `
      <div class="in-grid">
        <label class="in-links"><span class="hint">${esc(opt.linkLabel)}</span>
          <textarea placeholder="${esc(opt.placeholder)}"></textarea></label>
        <div class="in-drop">
          <div class="lead">${CLOUD}<span>${esc(opt.dropLabel)}</span>
            <button type="button" class="small" data-choose>Choose files…</button></div>
          <div class="in-search"><input type="search" placeholder="Search this Mac, your drives and rekordbox" aria-label="Search your music"></div>
          <div class="hint in-status" aria-live="polite"></div>
        </div>
      </div>
      <div class="in-results" role="listbox" aria-label="Search results"></div>
      <div class="in-picked" aria-label="Files to use"></div>`;
    const st = { picked: new Map(), seq: 0 };
    const links = $("textarea", body), results = $(".in-results", body), picked = $(".in-picked", body);
    const status = $(".in-status", body), q = $(".in-search input", body);

    const renderPicked = () => {
      picked.innerHTML = [...st.picked.values()].map((f) => `<span class="in-chip" title="${esc(f.path)}">
        <span>${esc(f.label || base(f.path))}</span><button type="button" data-unpick="${esc(f.path)}" aria-label="Remove">×</button></span>`).join("");
    };
    const add = (files) => {
      for (const f of files) if (f && f.path) st.picked.set(f.path, f);
      renderPicked();
    };
    picked.onclick = (e) => { const p = e.target.dataset.unpick; if (p) { st.picked.delete(p); renderPicked(); } };

    $("[data-choose]", body).onclick = async () => {
      try {
        const r = await api("/api/media/choose", { prompt: opt.choosePrompt || "Choose audio files" });
        if (r.paths) add(r.paths.map((p) => ({ path: p })));
        status.textContent = r.skipped && r.skipped.length ? `${r.skipped.length} file(s) skipped: not audio.` : "";
      } catch (e) { status.textContent = e.message; }
    };

    let timer;
    q.oninput = () => { clearTimeout(timer); timer = setTimeout(search, 280); };
    async function search() {
      const term = q.value.trim(), my = ++st.seq;
      if (!term) { results.innerHTML = ""; status.textContent = ""; return; }
      try {
        const r = await api("/api/media/search?q=" + encodeURIComponent(term));
        if (my !== st.seq) return;
        results.innerHTML = r.results.map((x, i) => `<div class="in-res ${x.playable ? "" : "off"}" data-i="${i}" role="option"
            title="${esc(x.path || "The file isn't on this Mac or a connected drive")}">
            <span>${x.playable ? "＋" : "–"}</span>
            <span class="nm">${esc(x.artist ? `${x.artist} - ${x.title}` : x.title)}</span>
            <span class="wh">${esc(x.where)}</span></div>`).join("")
          || `<div class="hint in-none">Nothing matches “${esc(term)}”.</div>`;
        results.onclick = (e) => {
          const row = e.target.closest(".in-res"); if (!row) return;
          const x = r.results[+row.dataset.i];
          if (!x.playable) return;
          add([{ path: x.path, label: x.artist ? `${x.artist} - ${x.title}` : x.title, title: x.title, artist: x.artist }]);
          row.style.opacity = .5;
        };
        status.textContent = r.indexing ? "Still looking through your drives. Search again in a moment for more." : "";
      } catch (e) { status.textContent = e.message; }
    }

    const ctl = {
      card, tab: opt.tab,
      links: () => links.value.split(/\s+/).map((u) => u.trim()).filter((u) => /^https?:\/\//i.test(u)),
      files: () => [...st.picked.values()],
      add,
      clear: () => { links.value = ""; st.picked.clear(); renderPicked(); results.innerHTML = ""; q.value = ""; status.textContent = ""; },
      status: (t) => { status.textContent = t; },
    };
    intakes.push(ctl);
    return ctl;
  }

  // ------------------------------------------------------------ drag and drop
  // In the app window, macOS gives the app the dropped files' real paths (desktop.py calls c9Dropped).
  // In a browser tab there are no paths, so the files are copied into the app's data folder instead.
  const visible = () => intakes.find((i) => !i.card.closest("section").hidden);
  let target = null, waiting = null;
  document.addEventListener("dragover", (e) => {
    if (![...(e.dataTransfer.types || [])].includes("Files")) return;
    e.preventDefault();
    const i = visible();
    intakes.forEach((x) => x.card.classList.toggle("over", x === i));
  });
  document.addEventListener("dragleave", (e) => {
    if (!e.relatedTarget) intakes.forEach((x) => x.card.classList.remove("over"));
  });
  document.addEventListener("drop", (e) => {
    if (![...(e.dataTransfer.types || [])].includes("Files")) return;
    e.preventDefault();
    intakes.forEach((x) => x.card.classList.remove("over"));
    target = visible();
    if (!target) return;
    const files = [...e.dataTransfer.files];
    target.status("Adding…");
    clearTimeout(waiting);
    // The app window delivers paths a moment later; if they don't come (a browser tab), upload instead.
    waiting = setTimeout(() => upload(target, files), window.pywebview ? 900 : 0);
  });
  async function upload(intake, files) {
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f, f.name));
    try {
      const x = await fetch("/api/media/upload", { method: "POST", body: fd }), r = await x.json().catch(() => ({}));
      if (!x.ok) throw new Error(r.error || (x.status === 413 ? "together they're over 4 GB. Add fewer at a time." : "Try again."));
      intake.add((r.paths || []).map((p) => ({ path: p })));
      intake.status(r.paths && r.paths.length ? "" : "Those files aren't audio.");
    } catch (e) { intake.status("Couldn't add those files: " + e.message); }
  }
  window.c9Dropped = async (paths) => {
    clearTimeout(waiting);
    const intake = target || visible();
    if (!intake) return;
    try {
      const r = await api("/api/media/check", { paths: (paths || []).filter(Boolean) });
      intake.add(r.paths.map((p) => ({ path: p })));
      intake.status(r.paths.length ? "" : "Those files aren't audio.");
    } catch (e) { intake.status(e.message); }
  };

  // Songs opened from Finder or the Dock while Stems or Cloud Catch is showing. False: neither is.
  const open = (paths) => { target = visible() || null; if (target) window.c9Dropped(paths); return !!target; };

  window.C9Media = { mount, api, esc, open };
})();
