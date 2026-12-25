// Energy rating test (Settings): rate 30-second clips of your own songs, a few per genre, and send the ratings
// to the Cloud9Music team to tune energy per genre. Progress is saved, so you can stop and come back.
(() => {
  const dlg = $("#rt"), body = $("#rt-body");
  let T = null;                                    // the test as the server has it
  const next = () => T.songs.find((s) => s.rating == null);

  function intro() {
    body.innerHTML = T.sent ? `<h2 id="rt-title">Thank you</h2><p>Your ratings were sent. They help tune energy levels for every genre.</p>
        <div class="row"><button class="primary" data-a="close">Close</button><button class="link" data-a="start">Do another round</button></div>`
      : T.started ? `<h2 id="rt-title">Rate your genres' energy</h2><p>You've rated ${T.done} of ${T.total} songs.</p>
        <div class="row"><button class="primary" data-a="go">Carry on</button><button data-a="send" ${T.done ? "" : "disabled"}>Send what I've rated</button>
          <button class="link" data-a="close">Later</button></div>`
      : `<h2 id="rt-title">Rate your genres' energy</h2>
        <p>Listen to 30 seconds of a few songs from each genre in your rekordbox, Serato and download libraries, and rate how
          much energy each one has: 1 is a chilled warm-up, 10 is peak time. Rate how it feels, not what the app says.</p>
        <p>It takes about 15 minutes. You can stop any time and come back from Settings. Your ratings, the genres and the
          song names go to the Cloud9Music team, with what the app measured in each song. Nothing else from your library is sent.</p>
        <div class="row"><button class="primary" data-a="start">Start</button><button class="link" data-a="close">Not now</button></div>`;
  }
  async function song() {
    const s = next();
    if (!s) return finish();
    const n = T.songs.indexOf(s) + 1;
    body.innerHTML = `<p>Song ${n} of ${T.total} · <b>${esc(s.genre)}</b></p>
      <h2 id="rt-title">${esc(s.title)}</h2><p>${esc(s.artist)}</p>
      <audio controls id="rt-audio"></audio><p id="rt-msg">Finding the drop…</p>
      <div class="rt-scale" role="group" aria-label="Energy, 1 to 10">${[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((v) =>
        `<button data-r="${v}" title="Energy ${v} (key ${v % 10})">${v}</button>`).join("")}</div>
      <div class="rt-ends"><span>Chilled</span><span>Peak time</span></div>
      <div class="row"><button class="link" data-r="skip">Skip (don't know it / won't play)</button><span class="spacer"></span>
        <button class="link" data-a="pause">Stop for now</button></div>`;
    try {
      const c = await api(`/api/ratetest/${s.id}/clip`);
      if (next() !== s) return;
      const a = $("#rt-audio"); a.src = c.url; a.play().catch(() => {});
      $("#rt-msg").textContent = "";
    } catch (e) { $("#rt-msg").textContent = e.message; }
  }
  function finish() {
    body.innerHTML = `<h2 id="rt-title">All rated</h2><p>${T.done} songs. Send them to the Cloud9Music team?</p>
      <div class="row"><button class="primary" data-a="send">Send</button><button class="link" data-a="close">Later</button></div><p id="rt-msg"></p>`;
  }
  async function send(btn) {
    btn.disabled = true;
    for (;;) {
      let r;
      try { r = await api("/api/ratetest/send", {}); } catch (e) { $("#rt-msg") ? ($("#rt-msg").textContent = e.message) : alert(e.message); btn.disabled = false; return; }
      if (!r.waiting) { T = r; return intro(); }
      if (!$("#rt-msg")) finish();
      $("#rt-msg").textContent = `Finishing up: measuring ${r.waiting} more song${r.waiting === 1 ? "" : "s"}…`;
      await new Promise((ok) => setTimeout(ok, 2000));
    }
  }
  async function rate(v) {
    const s = next(); if (!s) return;
    const a = $("#rt-audio"); if (a) a.pause();
    T = await api(`/api/ratetest/${s.id}/rate`, { rating: v === "skip" ? "skip" : Number(v) });
    song();
  }

  body.addEventListener("click", async (e) => {
    const b = e.target.closest("button"); if (!b) return;
    try {
      if (b.dataset.r) await rate(b.dataset.r);
      else if (b.dataset.a === "start") { b.disabled = true; T = await api("/api/ratetest/start", {}); song(); }
      else if (b.dataset.a === "go") song();
      else if (b.dataset.a === "send") await send(b);
      else if (b.dataset.a === "pause") { const a = $("#rt-audio"); if (a) a.pause(); intro(); }
      else if (b.dataset.a === "close") dlg.close();
    } catch (err) { alert(err.message); b.disabled = false; }
  });
  // keys 1-9 and 0 (for 10) rate the song playing
  dlg.addEventListener("keydown", (e) => {
    if (!$("#rt-audio") || e.metaKey || e.ctrlKey || e.target.tagName === "INPUT") return;
    if (/^[0-9]$/.test(e.key)) { e.preventDefault(); rate(e.key === "0" ? 10 : Number(e.key)).catch((err) => alert(err.message)); }
  });
  window.addEventListener("c9:hide", () => { const a = $("#rt-audio"); if (a) a.pause(); });
  dlg.addEventListener("close", () => { const a = $("#rt-audio"); if (a) a.pause(); });
  $("#rt-open").onclick = async () => { T = await api("/api/ratetest"); intro(); dlg.showModal(); };
})();
