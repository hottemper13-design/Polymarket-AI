# =============================================================================
#  live_check.py  -  profit from live trading, shown next to paper
# -----------------------------------------------------------------------------
#  Nothing here places an order. Live trading follows paper's rules: same calls, same
#  amount, bought at the call price or better, held to the end.
#   Live off: a test run. One second after each call (when an order would arrive) it
#             notes what was really for sale at the call price, and fills only that.
#   Live on:  the real fills from Polymarket.
# =============================================================================
import csv
import os
import time

ORDER_DELAY_SEC = 1.0          # time for the order to reach Polymarket


def fee(p):
    return 0.11 * p * (1.0 - p)


def size_for(ask, stake):
    """Contracts the amount buys at the ask, fee included, in Polymarket's 0.01 steps."""
    return int(stake / (ask + fee(ask)) * 100) / 100


def levels_text(levels, limit):
    """What was for sale at or below our limit: '0.72x40;0.73x200', or 'none'."""
    ok = [(p, q) for p, q in levels if p <= limit + 1e-9 and q > 0]
    return ";".join(f"{p:.4g}x{q:.10g}" for p, q in sorted(ok)) or "none"


def fill_now(text, limit, stake):
    """(contracts wanted, contracts filled, total cost with fees) for a fill-now-or-cancel order."""
    want = size_for(limit, stake)
    left, cost = want, 0.0
    if text != "none":
        for part in text.split(";"):
            p, q = (float(x) for x in part.split("x"))
            n = min(left, q)
            cost += n * (p + fee(p))
            left = round(left - n, 6)
    return want, round(want - left, 6), cost


def blank(real=False):
    return {"n": 0, "pnl": 0.0, "wins": 0, "losses": 0, "missed": 0, "partial": 0, "real": real,
            "close": 0, "past": 0, "now": 0, "unknown": 0, "stop_pnl": 0.0}


def add(out, pnl, won, got, want=None):
    out["n"] += 1
    if got <= 0:
        out["missed"] += 1
        return
    out["pnl"] += pnl
    out["wins" if won else "losses"] += 1
    out["partial"] += want is not None and got < want - 0.005


def at_limit(day_pnl, amount, limit):
    """True when the day is done: the limit is reached, or losing one more trade would go past it."""
    return day_pnl <= -limit + 1e-9 or (day_pnl < 0 and day_pnl - amount < -limit - 0.01)


def test_run(trades, stake, daily_loss=None):
    """trades: dicts with ask, won, day, levels ('' = not measured). close: '1' = best estimate."""
    out, day, day_pnl = blank(), None, 0.0
    for t in trades:
        if not t.get("levels"):
            out["unknown"] += 1
            continue
        if t.get("day") != day:
            day, day_pnl = t.get("day"), 0.0
        if daily_loss is not None and at_limit(day_pnl, stake, daily_loss):      # the daily loss stop
            continue
        want, got, cost = fill_now(t["levels"], t["ask"], stake)
        pnl = (got if t["won"] else 0.0) - cost
        add(out, pnl, t["won"], got, want)
        out["close"] += t.get("close") == "1"
        out["past"] += bool(t.get("past"))
        out["now"] += not t.get("past")
        out["stop_pnl"] += pnl
        day_pnl += pnl
    return out


def real_run(trades):
    """trades: dicts with won, got (contracts really bought) and pnl."""
    out = blank(real=True)
    for t in trades:
        add(out, t["pnl"], t["won"], t["got"])
    return out


class Follow5M:
    """5M test run, right away: what was for sale one second after each call, from the instant order book.
    A quick estimate; Polymarket's own trade records replace it when they come out each evening."""
    FIELDS = ["call_id", "ts", "side", "ask", "levels"]

    def __init__(self, path, stream):
        self.path, self.stream = path, stream       # stream: btc_engine.BookStream for the 5M market
        self.done, self.todo = {}, []
        try:
            with open(path, newline="", encoding="utf-8") as f:
                self.done = {r["call_id"]: r for r in csv.DictReader(f) if r.get("call_id") and r.get("levels")}
        except OSError:
            pass

    def start(self, c):
        if c.get("entry") and c.get("slug") and time.time() - float(c.get("t") or 0) <= 8:
            self.todo.append(c)

    def step(self, state):
        """Every second: keep the stream on the current 5M market and check calls that are due."""
        self.stream.want = ((state.get("live") or {}).get("window") or {}).get("slug") or None
        for c in list(self.todo):
            t = float(c["t"]) + ORDER_DELAY_SEC
            if time.time() < t + 0.3:                # let updates from that moment arrive
                continue
            bk = self.stream.book_at(c["slug"], t)
            if bk is None and time.time() < t + 5:
                continue
            self.todo.remove(c)
            if bk is not None:                       # else: not measured, the evening records fill it in
                side = bk.asks if c["side"] == "UP" else [(round(1 - p, 4), q) for p, q in bk.bids]
                self.save({"call_id": c["id"], "ts": int(c["t"]), "side": c["side"], "ask": c["entry"],
                           "levels": levels_text(side, c["entry"])})

    def save(self, row):
        self.done[row["call_id"]] = row
        try:
            new = not os.path.exists(self.path)
            with open(self.path, "a", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=self.FIELDS)
                if new:
                    w.writeheader()
                w.writerow(row)
        except OSError:
            pass
