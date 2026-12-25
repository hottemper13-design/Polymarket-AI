# =============================================================================
#  live_check.py  -  profit from live trading, shown next to paper
# -----------------------------------------------------------------------------
#  Nothing here places an order. Live trading follows paper's rules: same calls, same
#  amount, bought at the call price or better, held to the end.
#   Live off: a test run. One second after each call (when an order would arrive) it
#             notes what was really for sale at the call price, and fills only that.
#   Live on:  the real fills from Polymarket.
# =============================================================================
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
