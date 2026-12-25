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

ORDER_DELAY_SEC = 1.0          # time for the order to reach Polymarket
MEASURE_WITHIN_SEC = 10        # no fresh prices by then: leave the call unmeasured
FIELDS_5M = ["call_id", "ts", "side", "ask", "levels"]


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
            "close": 0, "past": 0, "unknown": 0, "stop_pnl": 0.0}


def add(out, pnl, won, got, want=None):
    out["n"] += 1
    if got <= 0:
        out["missed"] += 1
        return
    out["pnl"] += pnl
    out["wins" if won else "losses"] += 1
    out["partial"] += want is not None and got < want - 0.005


def test_run(trades, stake, daily_loss=None):
    """trades: dicts with ask, won, day, levels ('' = not measured). close: '1' = best estimate."""
    out, day, day_pnl = blank(), None, 0.0
    for t in trades:
        if not t.get("levels"):
            out["unknown"] += 1
            continue
        want, got, cost = fill_now(t["levels"], t["ask"], stake)
        pnl = (got if t["won"] else 0.0) - cost
        add(out, pnl, t["won"], got, want)
        out["close"] += t.get("close") == "1"
        out["past"] += bool(t.get("past"))
        if t.get("day") != day:
            day, day_pnl = t.get("day"), 0.0
        if daily_loss is None or day_pnl > -daily_loss:      # with the daily loss stop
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
    """Notes what was for sale one second after each 5M call."""
    def __init__(self, path):
        self.path = path
        self.done = {}
        self.cur = None
        try:
            with open(path, newline="", encoding="utf-8") as f:
                self.done = {r["call_id"]: r for r in csv.DictReader(f) if r.get("call_id")}
        except OSError:
            pass

    def start(self, c, state, t):
        slug = ((state.get("live") or {}).get("window") or {}).get("slug")
        if c.get("entry") and slug == c.get("slug") and t - float(c.get("t") or 0) <= 5:
            self.cur = {"call_id": c["id"], "ts": int(t), "side": c["side"], "ask": c["entry"],
                        "slug": slug, "t0": float(c.get("t") or t)}

    def step(self, state, t):
        x = self.cur
        if x is None:
            return
        live = state.get("live") or {}
        if t - x["t0"] > MEASURE_WITHIN_SEC or (live.get("window") or {}).get("slug") != x["slug"]:
            self.cur = None
            return
        s = (live.get("sides") or {}).get(x["side"]) or {}
        if float(live.get("updated") or 0) < x["t0"] + ORDER_DELAY_SEC or (s.get("ask") is None and s.get("bid") is None):
            return
        levels = [(s["ask"], s.get("ask_depth") or 0.0)] if s.get("ask") is not None else []
        row = {**{k: x[k] for k in FIELDS_5M[:4]}, "levels": levels_text(levels, x["ask"])}
        self.cur = None
        self.done[row["call_id"]] = row
        try:
            new = not os.path.exists(self.path)
            with open(self.path, "a", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=FIELDS_5M)
                if new:
                    w.writeheader()
                w.writerow(row)
        except OSError:
            pass
