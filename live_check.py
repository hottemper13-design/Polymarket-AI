# =============================================================================
#  live_check.py  -  "what would automated live trading have made?" next to paper
# -----------------------------------------------------------------------------
#  Nothing here places an order. It watches the real order book after each call
#  and works out what the bot's own live order would have done.
#   15M: a "fill now at this price or cancel" order, checked 1 second after the call.
#   5M:  a resting bid just under the ask for 10 seconds, then take-profit, stop
#        or early exit, as in 5M's live mode. It counts as filled only when the
#        market actually trades down to the bid.
# =============================================================================
import csv
import os

ORDER_DELAY_SEC = 1.0          # time for the order to reach Polymarket
ENTRY_TTL_SEC = 10             # 5M cancels an unfilled entry after this long
EXIT_Z = 0.5                   # 5M sells early in the last minute below this cushion
FIELDS_5M = ["call_id", "ts", "side", "ask", "limit", "filled", "exit_px", "exit_kind"]


def fee(p):
    return 0.11 * p * (1.0 - p)


# ---- 15-minute ---------------------------------------------------------------
def levels_text(levels, limit):
    """What was for sale at or below our limit: '0.72x40;0.73x200', or 'none'."""
    ok = [(p, q) for p, q in levels if p <= limit + 1e-9 and q > 0]
    return ";".join(f"{p:.4g}x{q:.6g}" for p, q in sorted(ok)) or "none"


def fill_now(text, limit, stake):
    """(contracts wanted, contracts filled, total cost with fees) for a fill-now-or-cancel order."""
    want = int(stake // (limit + fee(limit)))
    left, cost = want, 0.0
    if text != "none":
        for part in text.split(";"):
            p, q = (float(x) for x in part.split("x"))
            n = min(left, int(q))
            cost += n * (p + fee(p))
            left -= n
    return want, want - left, cost


def compare_15m(trades, stake):
    """trades: dicts with ask, won, pnl (paper) and levels. Same calls on both sides."""
    out = blank()
    for t in trades:
        if not t.get("levels"):
            continue                       # call made before this was measured
        want, got, cost = fill_now(t["levels"], t["ask"], stake)
        add(out, t["pnl"], got * (1.0 if t["won"] else 0.0) - cost, want, got)
    return out


def blank():
    return {"n": 0, "paper": 0.0, "auto": 0.0, "filled": 0, "partial": 0, "missed": 0}


def add(out, paper, auto, want, got):
    out["n"] += 1
    out["paper"] += paper
    out["auto"] += auto
    out["missed" if got <= 0 else ("filled" if got >= want else "partial")] += 1


# ---- 5-minute ----------------------------------------------------------------
class Follow5M:
    """Follows each new 5M call through the live book, one state reading per second."""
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
        """A new call was just seen. Too late to follow it fairly? Then leave it unmeasured."""
        live = state.get("live") or {}
        s = (live.get("sides") or {}).get(c.get("side")) or {}
        ask, bid = c.get("entry"), s.get("bid")
        if not ask or t - float(c.get("t") or 0) > 5 or (live.get("window") or {}).get("slug") != c.get("slug"):
            return
        limit = round(min(bid + 0.01, ask - 0.01) if bid is not None else ask - 0.01, 2)
        self.cur = {"call_id": c["id"], "ts": int(t), "side": c["side"], "ask": ask, "limit": limit,
                    "filled": 0, "exit_px": "", "exit_kind": "", "slug": c.get("slug"), "tp": c.get("tp"),
                    "sl": c.get("sl"), "t0": t, "last": t, "dead": False}

    def step(self, state, t):
        x = self.cur
        if x is None:
            return
        live = state.get("live") or {}
        w = live.get("window") or {}
        left = (w.get("end") or 0) - (t + (state.get("clock_offset") or 0.0))
        if w.get("slug") != x["slug"] or left <= 0:
            self.finish()
            return
        s = (live.get("sides") or {}).get(x["side"]) or {}
        ask, bid = s.get("ask"), s.get("bid")
        if t - float(live.get("updated") or t) > 5 or (ask is None and bid is None):
            return                                  # no fresh prices in this reading
        gap, x["last"] = t - x["last"], t
        if x["dead"] or x["exit_kind"]:
            return
        if not x["filled"]:
            if gap > 5:                             # lost sight of the book while the bid was resting
                self.cur = None
            elif t - x["t0"] > ENTRY_TTL_SEC or left < 20:
                x["dead"] = True
            elif t - x["t0"] >= ORDER_DELAY_SEC and ask is not None and ask <= x["limit"] + 1e-9:
                x["filled"] = 1
            return
        if gap > 15:
            self.cur = None                         # could have missed a stop: don't guess
            return
        if bid is None:
            return
        z = (live.get("model") or {}).get("z")
        z = None if z is None else (z if x["side"] == "UP" else -z)
        if x["tp"] and bid >= x["tp"] - 1e-9:
            x["exit_px"], x["exit_kind"] = x["tp"], "tp"
        elif left <= 60 and z is not None and z <= EXIT_Z:
            x["exit_px"], x["exit_kind"] = bid, "early"
        elif x["sl"] and bid <= x["sl"] + 1e-9:
            x["exit_px"], x["exit_kind"] = bid, "stop"

    def finish(self):
        x, self.cur = self.cur, None
        row = {k: x[k] for k in FIELDS_5M}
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


def compare_5m(trades, checks, stake):
    """trades: dicts with id, won, pnl (paper). checks: Follow5M.done."""
    out = blank()
    for t in trades:
        c = checks.get(t.get("id"))
        if not c:
            continue
        limit = float(c["limit"])
        want = int(stake // limit) if limit > 0 else 0
        got = want if int(c["filled"]) else 0
        if c["exit_kind"]:
            px = float(c["exit_px"])
            back = px - (0.0 if c["exit_kind"] == "tp" else fee(px))    # a resting sell pays no fee
        else:
            back = 1.0 if t["won"] else 0.0
        add(out, t["pnl"], got * (back - limit), want, got)
    return out

