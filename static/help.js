// The in-app help (the user guide's own words, made by make_help.py), what's new, the privacy policy and credits
// (make_credits.py), the first-time welcome, the question after a crash and the notice of a newer version.
window.C9Help = (() => {
  const dlg = $("#help"), body = $("#help-body"), nav = $("#help-nav"), q = $("#help-q");
  const pages = {};
  const TOPIC = { download: "downloading-music", playlists: "building-a-set", stems: "stems", setid: "cloud-catch",
                  analyze: "analyze-prep-tab-what-you-can-analyze", sync: "syncing-your-libraries" };
  let shown = "";

  async function page(name) {                      // split into one section per topic, so searching can hide the others
    if (pages[name]) return pages[name];
    const r = await fetch(`/static/${name}.html`);
    if (!r.ok) throw new Error();
    const all = document.createElement("div"), out = [];
    all.innerHTML = await r.text();
    for (const el of [...all.children]) {
      if (el.tagName === "H2" || !out.length) out.push(document.createElement("section"));
      out.at(-1).append(el);
    }
    return pages[name] = out;
  }
  const title = (s) => $H(s)?.textContent || "Start here";
  const $H = (s) => s.querySelector("h2");
  const go = (s) => { s.scrollIntoView({ block: "start" }); here(s); };
  const here = (s) => [...nav.children].forEach((b) => {
    const on = b.classList.toggle("on", b.section === s);
    b.ariaCurrent = on ? "true" : null;
    if (on) b.scrollIntoView({ block: "nearest" });      // the list of topics is taller than the window
  });

  function search() {
    const words = q.value.trim().toLowerCase();
    body.querySelectorAll("mark").forEach((m) => { m.replaceWith(m.textContent); });
    body.normalize();
    let n = 0;
    for (const b of nav.children) {
      const s = b.section, hit = !words || s.textContent.toLowerCase().includes(words);
      s.hidden = b.hidden = !hit;
      if (hit) n++;
      if (hit && words) mark(s, words);
    }
    $("#help-none")?.remove();
    if (!n) body.insertAdjacentHTML("beforeend", `<p id="help-none">Nothing about “${esc(q.value.trim())}”. Try another word.</p>`);
    body.scrollTop = 0;
    if (words) body.querySelector("mark")?.scrollIntoView({ block: "center" });
  }
  function mark(el, words) {
    const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), found = [];
    while (walk.nextNode()) if (walk.currentNode.data.toLowerCase().includes(words)) found.push(walk.currentNode);
    for (let t of found) {
      for (let i; (i = t.data.toLowerCase().indexOf(words)) >= 0;) {
        const hit = t.splitText(i); t = hit.splitText(words.length);
        const m = document.createElement("mark"); hit.replaceWith(m); m.append(hit);
      }
    }
  }

  async function open(name) {
    $("#help-title").textContent = { news: "What's new", privacy: "Privacy policy", credits: "Acknowledgements" }[name] || "Help";
    let list;
    try { list = await page(name); }
    catch (_) { body.innerHTML = `<p class="bad">Couldn't open that page. Quit Cloud9Music, open it again and try once more.</p>`; nav.innerHTML = ""; dlg.showModal(); return; }
    shown = name; q.value = "";
    body.replaceChildren(...list);
    nav.replaceChildren(...list.map((s) => { const b = document.createElement("button"); b.textContent = title(s); b.section = s; b.onclick = () => go(s); return b; }));
    search();
    if (!dlg.open) dlg.showModal();
    const topic = !$("#gp").hidden ? "results-and-the-player" : TOPIC[$(".apphead .tabs button.on").dataset.tab];
    const at = name === "help" && list.find((s) => $H(s)?.id === `help-${topic}`);
    go(at || list[0]);
    q.focus({ preventScroll: true });
  }
  q.oninput = search;
  // A Mac search box keeps Esc for itself, even when it's empty: then Esc closes the window, like everywhere else.
  q.addEventListener("keydown", (e) => { if (e.key === "Escape" && !q.value) { e.preventDefault(); dlg.close(); } });
  body.onscroll = () => {
    const top = body.getBoundingClientRect().top + 40;
    const s = [...body.children].filter((x) => x.tagName === "SECTION" && !x.hidden).findLast((x) => x.getBoundingClientRect().top <= top);
    if (s) here(s);
  };
  $("#help-x").onclick = () => dlg.close();
  $("#help-open").onclick = () => open("help");
  $("#privacy-open").onclick = () => open("privacy");

  // ------------------------------------------------------------ the welcome
  const wl = $("#welcome");
  const count = (n, one) => `${n.toLocaleString()} ${one}${n === 1 ? "" : "s"}`;
  function library() {
    const s = C9Analyze.source, lib = s?.library || {}, crates = s?.serato?.length || 0;
    const found = [lib.loaded && `rekordbox ✓ ${count(s.playlists.length, "playlist")}`, crates && `Serato ✓ ${count(crates, "crate")}`].filter(Boolean);
    $("#wl-lib").textContent = !s ? "Couldn't look for your DJ library. It's looked for again each time you open the app."
      : found.length ? `Found by itself: ${found.join(", ")}.`
      : "No rekordbox or Serato library on this Mac. That's fine: everything else still works.";
    $("#wl-xml").hidden = !!lib.loaded;
  }
  async function welcome() {
    $("#wl-msg").textContent = $("#wl-folder-ok").textContent = "";
    $("#wl-lib").textContent = "Looking for rekordbox and Serato…"; $("#wl-xml").hidden = true;
    wl.showModal();
    await C9Analyze.load();
    library();
  }
  $("#wl-folder").onclick = async () => {
    try {
      const r = await api("/api/grid/choose-folder", {});
      if (!r.cancelled) $("#wl-folder-ok").textContent = `✓ ${r.folder.name}, ${count(r.folder.tracks, "song")}. It's in Analyze & Prep.`;
    } catch (e) { $("#wl-msg").textContent = e.message; }
  };
  $("#wl-xml").onclick = async () => {
    try { if (!(await api("/api/library/choose", {})).cancelled) { await C9Analyze.load(); library(); } }
    catch (e) { $("#wl-msg").textContent = e.message; }
  };
  $("#wl-song").onclick = async () => {
    try {
      const r = await api("/api/media/choose", {});
      if (r.cancelled) return;
      if (!r.paths.length) { $("#wl-msg").textContent = "That isn't a song Cloud9Music can read. Pick an MP3, WAV, AIFF, FLAC or M4A."; return; }
      wl.close(); $("#t-analyze").click(); C9Analyze.openSongs(r.paths);
    } catch (e) { $("#wl-msg").textContent = e.message; }
  };
  $("#wl-link").onclick = () => { wl.close(); $("#t-download").click(); $("#tab-download textarea").focus(); };
  $("#wl-x").onclick = () => wl.close();
  wl.addEventListener("close", () => { api("/api/settings", { welcomed: true }).catch(() => {}); });
  if ("welcome" in document.documentElement.dataset) welcome();

  // ------------------------------------------------------------ after a crash: asks each time, until Send or Don't send
  const crash = $("#crash");
  const answer = async (send) => {
    $("#crash-send").disabled = $("#crash-no").disabled = true; $("#crash-msg").textContent = "";
    try { await api("/api/crash", { send }); crash.close(); }
    catch (e) { $("#crash-msg").textContent = e.message; }
    finally { $("#crash-send").disabled = $("#crash-no").disabled = false; }
  };
  $("#crash-send").onclick = () => answer(true);
  $("#crash-no").onclick = () => answer(false);
  api("/api/crash").then((c) => {
    if (!c.text || $("dialog[open]")) return;
    $("#crash-text").textContent = c.text; crash.showModal();
  }).catch(() => {});

  // ------------------------------------------------------------ a newer version: a notice, nothing installs by itself
  const newer = $("#newer");
  let updates = false, later = "";
  function say(text, url) {
    newer.innerHTML = `<span>${esc(text)}</span>${url ? `<a href="${esc(url)}" target="_blank" rel="noreferrer">Download</a>` : ""}<button class="link">${url ? "Later" : "OK"}</button>`;
    newer.querySelector("button").onclick = () => { newer.hidden = true; };
    newer.hidden = false;
  }
  async function look(now) {
    const r = await api("/api/newer" + (now ? "?now=1" : ""));
    updates = r.on;
    if (r.newer && (now || later !== r.newer)) { later = r.newer; say(`Cloud9Music ${r.newer} is out. You have ${r.current}.`, r.url); }
    else if (now) say(r.error || `You have the newest version, ${r.current}.`);
  }
  const checkUpdates = () => look(true).catch((e) => say(e.message));
  api("/api/settings").then((s) => s.downloads_blocked
    ? say("macOS isn't letting Cloud9Music use your Downloads folder. Allow it in System Settings › Privacy & Security › Files & Folders, then open the app again.")
    : look()).catch(() => {});
  setInterval(() => look().catch(() => {}), 6 * 3600e3);   // the app can stay open for days

  // ------------------------------------------------------------ back where you were
  if (pageChoices.tab && pageChoices.tab !== "download") $(`.apphead [data-tab="${CSS.escape(pageChoices.tab)}"]`)?.click();

  // ------------------------------------------------------------ songs opened from Finder or dropped on the Dock icon
  window.c9Open = (paths) => {
    document.querySelectorAll("dialog[open]").forEach((d) => d.close());
    if (C9Media.open(paths)) return;
    $("#t-analyze").click();
    C9Analyze.openSongs(paths);
  };
  return { open, welcome, checkUpdates, say, get updates() { return updates; } };
})();
