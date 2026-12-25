// File › Back Up and Restore from Backup (backup.py). A restore is used the next time the app opens, so it ends by quitting.
window.C9Backup = (() => {
  const dlg = $("#restore"), what = $("#rs-what"), msg = $("#rs-msg"), go = $("#rs-go");
  const buttons = [go, $("#rs-choose"), $("#rs-undo")];
  const date = (t) => new Date(t * 1000).toLocaleString(undefined, { dateStyle: "long", timeStyle: "short" });
  const count = (n, one) => `${n.toLocaleString()} ${one}${n === 1 ? "" : "s"}`;
  let busy = false;

  async function make() {
    if (busy) return;
    busy = true;
    try {
      const r = await api("/api/backup", {});
      if (!r.cancelled) C9Help.say(`Backed up to ${r.name}, ${Math.max(1, Math.round(r.size / 1e6)).toLocaleString()} MB.`);
    } catch (e) { C9Help.say(e.message); }
    finally { busy = false; }
  }
  async function open() {
    msg.textContent = ""; go.hidden = true;
    what.textContent = "Brings back your grids, hot cues, song analysis, history and settings.";
    const { before } = await api("/api/restore").catch(() => ({}));
    $("#rs-undo").hidden = !before;
    if (before) what.textContent += ` Your last restore was on ${date(before)}.`;
    dlg.showModal();
  }
  async function step(run) {
    msg.textContent = ""; buttons.forEach((b) => { b.disabled = true; });
    try { await run(); } catch (e) { msg.textContent = e.message; }
    finally { buttons.forEach((b) => { b.disabled = false; }); }
  }
  $("#rs-choose").onclick = () => step(async () => {
    const r = await api("/api/restore/choose", {});
    if (r.cancelled) return;
    what.textContent = `This backup is from ${date(r.made)}: ${count(r.songs, "analyzed song")} and ${count(r.grids, "grid")} you corrected. Cloud9Music quits, then uses it when you open it again.`;
    go.hidden = false; $("#rs-undo").hidden = true;
  }).then(() => { if (!go.hidden) go.focus(); });
  const restore = (undo) => step(async () => {
    await api("/api/restore", { undo });
    dlg.close();
    C9Help.say("Quit Cloud9Music and open it again to finish the restore.");
    window.pywebview?.api?.quit_app?.();
  });
  go.onclick = () => restore(false);
  $("#rs-undo").onclick = () => restore(true);
  $("#rs-x").onclick = () => dlg.close();
  api("/api/restore").then((r) => { if (r.note) C9Help.say(r.note); }).catch(() => {});
  return { make, open, get busy() { return busy; } };
})();
