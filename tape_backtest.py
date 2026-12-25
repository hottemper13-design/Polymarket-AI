# =============================================================================
#  tape_backtest.py  -  what live trading would have got on past 5-minute calls
# -----------------------------------------------------------------------------
#  Polymarket US publishes every trade (time, market, price, size) in one file per trading
#  day, 5 PM to 5 PM New York time. The files are 500+ MB, so this reads only the few KB
#  around each call. For each call it looks at the trades just before and after the moment
#  an order would have arrived (1 second after the call) and decides whether the call price
#  was still there. Only prices are published, not the order book, so a call within a cent
#  of the limit is a best estimate and is marked "close".
# =============================================================================
import bisect
import csv
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests

URL = "https://www.polymarketexchange.com/files/time-and-sales/{}-time-and-sales.csv"
FIELDS = ["call_id", "ts", "side", "ask", "levels", "close"]
ORDER_DELAY_SEC = 1.0
MAX_TRADE_AGE_SEC = 10         # no trade that recent: can't tell
RETRY_SEC = 3600               # look again for newly published days
DAY = 86400


def row_time(line):
    m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?(Z|[+-]\d\d:\d\d)", line)
    if not m:
        return None
    return datetime.fromisoformat(m[1] + m[3].replace("Z", "+00:00")).timestamp() + float(m[2] or 0)


class Missing(Exception):
    """That day's file isn't published (yet)."""


class DayFile:
    def __init__(self, sess, day, url=URL):
        self.sess, self.url, self.size = sess, url.format(day), 0
        first = self.read(0, 1500).split("\n")
        self.start = next(t for t in map(row_time, first[1:]) if t)
        self.pts = [(self.start, 0), (self.start + DAY, self.size)]      # known (time, position) pairs
        self.lock = threading.Lock()

    def read(self, a, b):
        for wait in (0, 2, 6):
            time.sleep(wait)
            r = self.sess.get(self.url, headers={"Range": f"bytes={a}-{b}", "User-Agent": "PolyAI-backtest"}, timeout=20)
            if r.status_code in (404, 416):
                raise Missing(self.url)
            if r.status_code == 206:
                self.size = int(r.headers["Content-Range"].split("/")[1])
                return r.content.decode("latin-1")
            r.close()
        raise OSError(f"trade file answered {r.status_code}")

    def trades(self, slug, t0, t1):
        """[(time, price)] for one market between t0 and t1."""
        with self.lock:
            i = bisect.bisect_right(self.pts, (t0, 0))
            (tl, lo), (th, hi) = self.pts[max(0, i - 1)], self.pts[min(i, len(self.pts) - 1)]
        for k in range(40):
            if hi - lo <= 60_000:
                break
            f = .5 if k % 3 == 2 or th <= tl else min(.97, max(.03, (t0 - tl) / (th - tl)))
            m = int(lo + (hi - lo) * f)
            t = next((x for x in map(row_time, self.read(m, m + 1500).split("\n")[1:-1]) if x), None)
            if t is None:
                break
            with self.lock:
                bisect.insort(self.pts, (t, m))
            if t < t0:
                lo, tl = m, t
            else:
                hi, th = m, t
        text, pos = "", lo
        while pos < self.size and len(text) < 8_000_000:
            text += self.read(pos, min(pos + 199_999, self.size - 1))
            pos += 200_000
            tail = text.rsplit("\n", 2)
            last = row_time(tail[-2]) if len(tail) > 2 else None
            if last and last > t1:
                break
        out = []
        for ln in text.split("\n")[0 if lo == 0 else 1:]:
            if slug in ln:
                p = ln.split(",")
                t = row_time(ln)
                if len(p) >= 4 and p[1] == slug and t is not None and t0 <= t <= t1:
                    out.append((t, float(p[2])))
        return out


def judge(trades, side, limit, t_order):
    """(levels, close) for a buy at `limit` or better arriving at t_order. trades: (time, Up price)."""
    pr = [(t, p if side == "UP" else round(1 - p, 4)) for t, p in trades]
    before, prev = [], None
    for t, p in pr:
        if t <= t_order and t >= t_order - MAX_TRADE_AGE_SEC:
            if prev and p == prev[1] and t - prev[0] < 0.03:      # one order split into many small fills
                continue
            prev = (t, p)
            before.append(p)
    if not before:
        return "", ""
    near = before[-3:]
    seen = near + [p for t, p in pr if t_order < t <= t_order + 0.5][:1]
    filled = sum(near) / len(near) <= limit + 1e-6
    sure = all(p > limit + 1e-6 for p in seen) or all(p <= limit - 0.01 + 1e-6 for p in seen)
    if not filled:
        return "none", "" if sure else "1"
    return f"{min(limit, max(near)):.4g}x1000000", "" if sure else "1"


class Backtest:
    """Fills in past calls in the background. calls() -> [{id, slug, side, ask, t}]."""
    def __init__(self, path, calls, skip, url=URL):
        self.path, self.calls, self.skip, self.url = path, calls, skip, url
        self.done, self.status, self.left, self.days = {}, "", 0, {}
        self.lock = threading.Lock()
        try:
            with open(path, newline="", encoding="utf-8") as f:
                self.done = {r["call_id"]: r for r in csv.DictReader(f) if r.get("call_id")}
        except OSError:
            pass

    def start(self):
        threading.Thread(target=self._loop, name="tape-backtest", daemon=True).start()

    def _loop(self):
        time.sleep(5)
        while True:
            try:
                self.run_once()
            except Exception as e:  # noqa: BLE001
                self.status = f"error: {type(e).__name__}: {str(e)[:120]}"
            self.days.clear()
            time.sleep(RETRY_SEC)

    def day_file(self, day):
        with self.lock:
            if day not in self.days:
                try:
                    self.days[day] = DayFile(self.sess, day, self.url)
                except Missing:
                    self.days[day] = None
            return self.days[day]

    def file_for(self, t):
        day = (datetime.fromtimestamp(t, tz=timezone.utc) + timedelta(hours=2)).date()
        for d in (day, day + timedelta(days=1), day - timedelta(days=1)):
            if d > datetime.now(timezone.utc).date():
                continue
            f = self.day_file(d.strftime("%Y%m%d"))
            if f and f.start <= t < f.start + DAY:
                return f
        return None

    def run_once(self):
        self.sess = requests.Session()
        todo = [c for c in self.calls() if c["id"] not in self.done and c["id"] not in self.skip()
                and time.time() - c["t"] > 120]
        self.left, errors = len(todo), []

        def one(c):
            try:
                t = c["t"] + ORDER_DELAY_SEC
                f = self.file_for(t)
                if f is None:
                    return                                   # that day isn't published yet
                levels, close = judge(f.trades(c["slug"], t - MAX_TRADE_AGE_SEC, t + 1), c["side"], c["ask"], t)
                self.save({"call_id": c["id"], "ts": int(c["t"]), "side": c["side"], "ask": c["ask"],
                           "levels": levels, "close": close})
            except Exception as e:  # noqa: BLE001
                errors.append(f"{type(e).__name__}: {str(e)[:100]}")
            finally:
                self.left -= 1
        self.status = "running"
        with ThreadPoolExecutor(max_workers=4) as ex:
            list(ex.map(one, sorted(todo, key=lambda c: c["t"])))
        self.left = 0
        self.status = f"{len(errors)} failed, first: {errors[0]}" if errors else "ok"

    def save(self, row):
        with self.lock:
            self.done[row["call_id"]] = row
            new = not os.path.exists(self.path)
            with open(self.path, "a", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=FIELDS)
                if new:
                    w.writeheader()
                w.writerow(row)
