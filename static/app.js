// Shared by every tab: tiny helpers ($, esc, api), browser sign-in settings and the dark / light switch.
// Plain scripts share their top-level names, so the tab scripts below can use these.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const api = (path, body) => fetch(path, { method: body === undefined ? "GET" : "POST",
  headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) })
  .then(async (r) => { const j = await r.json().catch(() => { throw new Error("Cloud9Music couldn't answer that. Try again."); }); if (!r.ok) throw new Error(j.error || r.statusText); return j; });

// What the page remembers for next time: the server keeps it, since the app's window forgets everything when it quits.
const pageChoices = JSON.parse(document.documentElement.dataset.page || "{}");
function remember(key, value) {
  if (pageChoices[key] === value) return;
  pageChoices[key] = value;
  api("/api/settings", { page: { [key]: value } }).catch(() => {});
}

// Links to other sites leave the app for your browser: say where first (ASVS V3.7.3).
document.addEventListener("click", (e) => {
  const a = e.target.closest?.("a[href]");
  if (!a || a.origin === location.origin || !/^https?:$/.test(a.protocol)) return;
  if (!confirm(`Open ${a.hostname} in your browser?`)) e.preventDefault();
}, true);

// A cover that can't load (offline, or gone from the site): the plain square used when there is none.
document.addEventListener("error", (e) => {
  if (!e.target.matches?.("img.si-cover, img.si-art")) return;
  const d = document.createElement("div");
  d.className = e.target.className;
  e.target.replaceWith(d);
}, true);

// ---- sign-in settings
function renderSettings(s) {
  const sel = $("#browser");
  if (sel.options.length === 1) s.browsers.forEach((b) => sel.add(new Option(b[0].toUpperCase() + b.slice(1), b)));
  sel.value = s.browser || "";
  const on = [s.youtube && "YouTube", s.soundcloud && "SoundCloud"].filter(Boolean);
  $("#signin-short").textContent = s.loading ? "connecting…" : s.browser ? (on.length ? on.join(" + ") : "no accounts found") : "off";
  $("#signin-state").textContent = s.loading ? "Reading sign-in…" : "";
  $("#signin-status").innerHTML = s.error ? `<span class="bad">${esc(s.error)}</span>`
    : s.browser ? `<span class="${s.youtube ? "yes" : "no"}">${s.youtube ? "✓" : "✗"} YouTube signed in</span>
                   <span class="${s.soundcloud ? "yes" : "no"}">${s.soundcloud ? "✓" : "✗"} SoundCloud signed in</span>` : "";
  $("#yt-fallback").checked = s.youtube_fallback !== false;
  $("#lyrics-check").checked = s.lyrics_check !== false;
  const ts = document.querySelector(`input[name=text-size][value="${s.text_size || "normal"}"]`); if (ts) ts.checked = true;
  if (s.loading) setTimeout(loadSettings, 1500);
}
const loadSettings = () => api("/api/settings").then(renderSettings);
$("#yt-fallback").onchange = (e) => api("/api/settings", { youtube_fallback: e.target.checked }).then(renderSettings);
$("#lyrics-check").onchange = (e) => api("/api/settings", { lyrics_check: e.target.checked }).then(renderSettings);

// Explicit / Clean badge for a song (Download and Playlists tabs). `l` comes from lyrics.badge() on the server.
const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.round(s) % 60).padStart(2, "0")}`;
function lyricsBadge(l) {
  if (!l) return "";
  if (l.state === "explicit") {
    const at = (l.at || []).map(mmss).join(", ");
    return `<span class="lyr e" title="Explicit words heard in the vocals${at ? ` at ${at}` : ""}">Explicit</span>`;
  }
  if (l.state === "clean") return `<span class="lyr c" title="No explicit words heard in the vocals">Clean</span>`;
  if (l.state === "instrumental") return `<span class="lyr c" title="Instrumental: no vocals, so nothing explicit">Clean</span>`;
  if (l.state === "checking") return `<span class="lyr wait" title="${esc(l.stage || "")}">Checking lyrics…</span>`;
  if (l.state === "waiting") return `<span class="lyr wait" title="Its lyrics are checked after the songs before it">Lyrics next</span>`;
  return "";   // couldn't check: no badge
}
document.querySelectorAll("input[name=text-size]").forEach((r) => r.addEventListener("change", () => {
  api("/api/settings", { text_size: r.value }).catch(() => {});
  window.pywebview?.api?.set_text_size?.(r.value);
}));
// report a bug / send feedback
const fbOpen = (kind) => {
  $("#fb-form").hidden = false; $("#fb-form").dataset.kind = kind; $("#fb-msg").textContent = "";
  $("#fb-label").textContent = kind === "bug" ? "What happened? What did you click just before?" : "What would you like to tell us?";
  $("#fb-log-l").hidden = kind !== "bug"; $("#fb-text").focus();
};
$("#fb-bug").onclick = () => fbOpen("bug");
$("#fb-idea").onclick = () => fbOpen("feedback");
$("#fb-cancel").onclick = () => { $("#fb-form").hidden = true; };
$("#fb-form").onsubmit = async (e) => {
  e.preventDefault();
  $("#fb-send").disabled = true; $("#fb-msg").textContent = "Sending…";
  try {
    await api("/api/feedback", { kind: $("#fb-form").dataset.kind, text: $("#fb-text").value,
                                 contact: $("#fb-contact").value, include_log: $("#fb-log").checked });
    $("#fb-text").value = ""; $("#fb-msg").textContent = "Sent. Thank you.";
    setTimeout(() => { $("#fb-form").hidden = true; }, 2500);
  } catch (err) { $("#fb-msg").textContent = err.message; }
  finally { $("#fb-send").disabled = false; }
};
$("#toggle-settings").onclick = () => $("#settings").classList.toggle("open");
// dark / light: switches at once, saved in the app's settings (the page itself can't keep it between launches)
const themeBtn = $("#theme-btn");
const showTheme = () => {
  const light = document.documentElement.dataset.theme === "light";
  themeBtn.setAttribute("aria-pressed", String(light));
  themeBtn.title = light ? "Switch to dark mode" : "Switch to light mode";
};
let themeChoice = document.documentElement.dataset.themeChoice || document.documentElement.dataset.theme;   // light, dark or auto
const systemDark = matchMedia("(prefers-color-scheme: dark)");
const paintTheme = (t) => { document.documentElement.dataset.theme = t; showTheme(); };
async function setTheme(choice) {
  themeChoice = choice;
  if (choice !== "auto") paintTheme(choice);
  await api("/api/settings", { theme: choice }).catch(() => {});        // saved first: the window reads it back
  await window.pywebview?.api?.set_theme?.(choice);   // the Mac window follows, and with "auto" the page can then see what the Mac uses
  if (themeChoice === choice) paintTheme(choice === "auto" ? (systemDark.matches ? "dark" : "light") : choice);
}
systemDark.addEventListener("change", (e) => {
  if (themeChoice !== "auto") return;
  paintTheme(e.matches ? "dark" : "light");
  window.pywebview?.api?.set_theme?.("auto");
});
themeBtn.onclick = () => setTheme(document.documentElement.dataset.theme === "light" ? "dark" : "light");
showTheme();
$("#save-browser").onclick = async () => {
  $("#save-browser").disabled = true; $("#signin-state").textContent = "Reading sign-in… (check for a Keychain prompt)";
  try { renderSettings(await api("/api/settings", { browser: $("#browser").value })); }
  catch (e) { $("#signin-status").innerHTML = `<span class="bad">${esc(e.message)}</span>`; }
  finally { $("#save-browser").disabled = false; $("#signin-state").textContent = ""; }
};

loadSettings();

api("/api/service").then((b) => { $("#help-us").hidden = !b.online; }).catch(() => {});   // reports and the rating test
