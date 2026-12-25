"""Keeps Cloud9Music under each site's request limits, so a playlist of any size finishes.

Every request yt-dlp makes to SoundCloud's or YouTube's own servers (not the audio files themselves,
which come from separate media servers) passes through a Gate for that site. A gate:

- spaces requests out a little (a minimum gap between two requests);
- lets a short burst go at full speed (a small playlist never waits), then settles to a steady
  rate per minute, so long playlists are paced instead of being cut off part-way;
- when the site still says "too many requests", pauses that site (1 min, then 2, 4… up to 15 min),
  lowers the steady rate and slows the spacing, and remembers the lower rate for next time;
- speeds back up gradually after a long clean stretch.

Tracks that fail because of a limit are not marked failed: app.py waits for the pause and retries them.
"""
import threading
import time
from collections import deque
from urllib.parse import urlsplit

MAX_PAUSE = 900.0        # longest single pause after a "too many requests"
FIRST_PAUSE = 60.0
SUSPECT_403_SECONDS = 120.0
RECENT_THROTTLE = 1800.0  # within this long after a limit, a 403 from the site is treated as a limit too

context = threading.local()   # context.key: the track this thread is working on (for 403 checks)


class Gate:
    def __init__(self, name: str, label: str, hosts: tuple, gap: float, per_min: float, burst: int):
        self.name, self.label, self.hosts = name, label, hosts
        self.min_gap, self.gap = gap, gap
        self.default_rate, self.rate = per_min, per_min     # steady requests per minute
        self.burst = burst                                   # requests allowed back to back first
        self.tokens = float(burst)
        self.filled_at = time.time()
        self.lock = threading.Lock()
        self.next_at = 0.0
        self.paused_until = 0.0
        self.strikes = 0
        self.ok_run = 0
        self.last_limit = 0.0
        self.last_paced = 0.0               # last time a request had to wait for the steady rate
        self.suspect_403: deque = deque()   # (time, track key)
        self.timeouts: deque = deque()      # (time, track key)
        self.limits_hit = 0
        self.on_learn = None                # callback(gate) when the rate changes

    # ---------------------------------------------------------------- pacing
    def _refill(self, now: float) -> None:
        if now <= self.filled_at:           # still inside a pause: nothing refills yet
            return
        self.tokens = min(self.burst, self.tokens + (now - self.filled_at) * self.rate / 60)
        self.filled_at = now

    def wait_time(self, now: float) -> float:
        self._refill(now)
        w = max(self.paused_until - now, self.next_at - now, 0.0)
        if self.tokens < 1:
            w = max(w, (1 - self.tokens) * 60 / self.rate)
        return w

    def before(self) -> None:
        """Block until this site may take another request."""
        while True:
            with self.lock:
                now = time.time()
                w = self.wait_time(now)
                if w <= 0:
                    self.next_at = now + self.gap
                    self.tokens -= 1
                    return
                if self.tokens < 1 and now >= self.paused_until:
                    self.last_paced = now
            time.sleep(min(w, 1.0))

    def ok(self) -> None:
        with self.lock:
            self.ok_run += 1
            now = time.time()
            if self.ok_run % 40 == 0:
                self.gap = max(self.min_gap, self.gap * 0.8)
                if now - self.last_limit > RECENT_THROTTLE:
                    self.strikes = max(0, self.strikes - 1)
            # After an hour without a limit, let the rate creep back up towards the default.
            if self.rate < self.default_rate and now - self.last_limit > 3600 and self.ok_run % 20 == 0:
                self.rate = min(self.default_rate, self.rate * 1.05)
                self._learned()

    def limited(self) -> float:
        """The site said 'too many requests': pause it and slow down. Returns when it resumes."""
        with self.lock:
            now = time.time()
            if now < self.paused_until and now - self.last_limit < 10:
                return self.paused_until            # same burst, already handled
            self.strikes += 1
            self.limits_hit += 1
            self.last_limit = now
            self.ok_run = 0
            pause = min(FIRST_PAUSE * 2 ** (self.strikes - 1), MAX_PAUSE)
            self.paused_until = now + pause
            self.gap = min(self.gap * 2, 8.0)
            # Learn: a lower steady rate, and no burst straight after the pause.
            self.rate = max(6.0, self.rate * 0.6)
            self.tokens = 0.0
            self.filled_at = self.paused_until
            self._learned()
            return self.paused_until

    def forbidden(self) -> bool:
        """A 403 from the site's API. SoundCloud answers 403 to everything once it blocks for too many
        requests, so treat it as a limit when it comes right after one, or from 2+ tracks at once."""
        with self.lock:
            now = time.time()
            if now - self.last_limit < RECENT_THROTTLE:
                limit = True
            else:
                self.suspect_403.append((now, getattr(context, "key", None)))
                while self.suspect_403 and now - self.suspect_403[0][0] > SUSPECT_403_SECONDS:
                    self.suspect_403.popleft()
                limit = len({k for _, k in self.suspect_403}) >= 2
        if limit:
            self.limited()
        return limit

    def timed_out(self) -> bool:
        """The site's API didn't answer in time. One is a network blip; 3 within 2 minutes (from
        different tracks) usually means the site is slowing us down quietly, so treat that as a limit."""
        with self.lock:
            now = time.time()
            self.timeouts.append((now, getattr(context, "key", None)))
            while self.timeouts and now - self.timeouts[0][0] > SUSPECT_403_SECONDS:
                self.timeouts.popleft()
            limit = len({k for _, k in self.timeouts}) >= 3 or len(self.timeouts) >= 4
            if limit:
                self.timeouts.clear()
        if limit:
            self.limited()
        return limit

    def recently_limited(self) -> bool:
        return time.time() - self.last_limit < RECENT_THROTTLE

    def _learned(self) -> None:
        if self.on_learn:
            try:
                self.on_learn(self)
            except Exception:  # noqa: BLE001 - saving is best-effort
                pass

    def state(self) -> dict | None:
        """What the Download tab shows: paused (and until when), or pacing a big playlist."""
        now = time.time()
        if now < self.paused_until:
            return {"site": self.label, "state": "paused", "until": self.paused_until,
                    "seconds": round(self.paused_until - now)}
        if now - self.last_paced < 20:
            return {"site": self.label, "state": "pacing", "per_min": round(self.rate)}
        return None


# Defaults. SoundCloud cut off a 313-track playlist after ~140 tracks in 5 minutes, at ~3 requests per
# track (≈85 requests a minute). The steady rate here is under half that: about 13 tracks a minute once
# the first ~50 tracks have gone through at full speed.
GATES = [
    Gate("soundcloud", "SoundCloud",
         ("soundcloud.com", "api-v2.soundcloud.com", "api.soundcloud.com", "api-auth.soundcloud.com"),
         gap=0.25, per_min=40, burst=150),
    Gate("youtube", "YouTube",
         ("youtube.com", "music.youtube.com", "youtubei.googleapis.com"),
         gap=0.25, per_min=60, burst=200),
]
BY_NAME = {g.name: g for g in GATES}


def gate_for(url: str) -> Gate | None:
    host = (urlsplit(url).hostname or "").lower()
    if host.startswith(("www.", "m.")):
        host = host.split(".", 1)[1]
    for g in GATES:
        if host in g.hosts:
            return g
    return None


def gate_for_error(msg: str, url: str | None = None) -> Gate | None:
    """If an error message means a site limit, the gate it belongs to (and record it)."""
    m = (msg or "").lower()
    # The extractor named in the message ("[youtube] …") wins over the track's own link, since a
    # SoundCloud track can fail while searching YouTube for a replacement.
    g = (BY_NAME["youtube"] if "[youtube" in m else BY_NAME["soundcloud"] if "[soundcloud" in m
         else gate_for(url or "") or (BY_NAME["soundcloud"] if "soundcloud" in m
                                      else BY_NAME["youtube"] if "youtube" in m else None))
    if g is None:
        return None
    if "429" in m or "too many requests" in m:
        g.limited()
        return g
    if "confirm you" in m and "bot" in m:          # YouTube's "Sign in to confirm you're not a bot"
        g.limited()
        return g
    if "403" in m and g.recently_limited():
        return g
    return None


def load(saved: dict) -> None:
    for name, s in (saved if isinstance(saved, dict) else {}).items():
        g = BY_NAME.get(name)
        if g and isinstance(s, dict) and s.get("per_min"):
            try:
                rate, at = float(s["per_min"]), float(s.get("at") or 0)
            except (TypeError, ValueError):                    # a damaged settings file never stops the app opening
                continue
            g.rate, g.last_limit = max(6.0, min(g.default_rate, rate)), at


def snapshot() -> dict:
    return {g.name: {"per_min": round(g.rate, 1), "at": g.last_limit} for g in GATES if g.rate < g.default_rate}


def status() -> list:
    return [s for s in (g.state() for g in GATES) if s]
