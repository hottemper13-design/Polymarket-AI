#!/usr/bin/env python3
"""
btc_engine.py  -  BTC 15m Caller engine
=======================================
Used by the BTC 15m Caller desktop app (caller_app.py / BTC15mCaller.exe).
Also runs on its own in a terminal:  python btc_engine.py
Directional caller for Polymarket US 15-minute Bitcoin "Up or Down" markets
(series slug: btc-updown-15m). Signals only by default; optional live limit orders.

----------------------------------------------------------------------------
SETUP
----------------------------------------------------------------------------
Desktop app: download BTC15mCaller.exe from the GitHub releases page and run it.
It updates itself. settings.json and btc_15m_calls_log.csv live next to the .exe.

Terminal: pip install polymarket-us websockets, then python btc_engine.py

Live trading only: set PM_US_KEY and PM_US_SECRET environment variables
(API key from https://polymarket.us/developer). Signals need no keys.
Optional: PM_MARKET_SLUG forces a market slug; PM_LOG_DIR moves the CSV log.

----------------------------------------------------------------------------
HOW IT DECIDES (per 15-min round:  CALL UP / CALL DOWN / SKIP)
----------------------------------------------------------------------------
  Gate 1  Timing        : only between 240s and 65s before close.
  Gate 2  Volatility    : skip if 1-min realized vol or strike-crossing chop is too high.
  Gate 3  Z-distance    : P_win = Phi(|Z|) >= 0.78 AND dollar cushion >= $35 ($55 estimated strike).
  Gate 4  Confirmation  : >= 3 of 4 (distance, momentum, 15s-bar EMA9/21, order-book imbalance).
  Gate 5  +EV           : Net_Edge = P_win - Ask - 0.11*Ask*(1-Ask) >= 0.04 -> STRONG BUY CALL,
                          else HIGH-PROBABILITY CALL (MARKET PRICED IN - MAKER ONLY).
  A call is locked once issued for that round (no flip-flopping). In the final 60s the
  Hold/Exit advisor uses the partially-observed settlement average.

IMPORTANT: the 78% is the MODEL's probability, built on a free-exchange proxy of BRTI
(median of Coinbase/Kraken/Bitstamp), not BRTI itself. Real win rate must be measured
from the CSV over many rounds; a high win rate alone does not mean profit if you pay ~0.80+.
"""

from __future__ import annotations

import asyncio
import csv
import json
import math
import os
import statistics
import sys
import time
import traceback
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

import live_check

try:
    import websockets
except ImportError:
    sys.exit("Missing dependency: pip install websockets")

try:
    from polymarket_us import PolymarketUS
except ImportError:
    sys.exit("Missing dependency: pip install polymarket-us")


# =============================================================================
# CONFIGURATION
# =============================================================================
DRY_RUN = True                 # True = signals only (default). Must be False to trade.
LIVE_EXECUTION = False         # True + DRY_RUN False = place real limit orders.

SERIES_SLUG = "btc-updown-15m"
WINDOW_SEC = 900

# Risk (live mode)
MAX_RISK_PER_TRADE = 1.00      # USD per trade, fee included. The app sets this to the paper amount.
MAX_DAILY_LOSS = 10.00         # USD; stop trading until midnight after this loss
MAX_TRADES_PER_ROUND = 1
LIVE_STRONG_ONLY = False       # The app sets this to match which calls paper takes.
LONG_IS_UP = True              # LONG (Yes) instrument = "Up". Flip only if the market is inverted.

# Timing gate
EVAL_MAX_SEC_LEFT = 240
EVAL_MIN_SEC_LEFT = 65

# Probability model
MIN_P_WIN = 0.78
# "spec"     : Z = (S-K) / (sigma_1m * sqrt(minutes_remaining))          (as specified; conservative)
# "averaged" : uses the exact variance of the 60s settlement average     (sqrt(minutes_left - 2/3))
Z_MODEL = "spec"
VOL_LOOKBACK_SEC = 600         # 10 minutes of history for sigma_1m
VOL_BAR_SEC = 15               # realized vol computed from 15s returns (less tick noise than 1s)
MIN_VOL_SAMPLES_SEC = 300      # need >= 5 min of history before any call
SIGMA_FLOOR_BPS = 2.0          # floor on sigma_1m (bps of price) so quiet markets don't explode Z

# Volatility / chop filter
MAX_SIGMA_1M_BPS = 12.0        # skip if sigma_1m > 12 bps of price per sqrt(minute)
MAX_STRIKE_CROSSES_5M = 4      # skip if the 15s-bar price crossed the strike > 4 times in 5 min
MAX_JUMP_15S_SIGMAS = 4.0      # skip if any 15s move in last 3 min > 4x typical (spike)

# Cushion (USD)
MIN_CUSHION_OFFICIAL = 35.0
MIN_CUSHION_ESTIMATED = 55.0
ESTIMATED_STRIKE_EXTRA_P = 0.02    # require P_win >= 0.80 when strike is ESTIMATED

# Signals
MOMENTUM_REVERSAL_SIGMAS = 0.6     # 60s move against the call bigger than 0.6*sigma_1m = "reversing"
EMA_FAST, EMA_SLOW, EMA_BAR_SEC = 9, 21, 15
BOOK_LEVELS = 5
BOOK_MIN_IMBALANCE = -0.25         # favored-side imbalance must be >= this
BOOK_WALL_MULT = 3.0               # a single level > 3x the average opposite level = "wall"
MIN_SIGNALS = 3

# Heads-up (early warning before a call)
HEADS_UP_LEAD_SEC = 120            # start watching this many seconds before the call window opens
HEADS_UP_MIN_P = 0.70              # model P(win) that counts as "setup forming"
HEADS_UP_STABLE_SEC = 15           # same direction for this long before alerting

# Edge
TAKER_FEE_COEF = 0.11              # Tier 1: fee = 0.11 * contracts * p * (1 - p)
MIN_NET_EDGE = 0.04
MAX_ENTRY_PRICE = 0.90             # max contract price for a call; 0.99 = no cap

# Exit advisor
EXIT_IF_P_BELOW = 0.60             # advise EXIT EARLY if live P_win falls below this ...
EXIT_IF_BID_ABOVE_P = 0.03         # ... or if the bid exceeds P_win by this much (take the money)

# Feeds / polling
SPOT_STALE_SEC = 5.0
BOOK_POLL_FAST_SEC = 3.0         # order book refresh while calls/advice matter (last ~5 min)
BOOK_POLL_SLOW_SEC = 15.0        # order book refresh earlier in the round
DISCOVERY_RETRY_SEC = 6.0
RESEARCH_LOG = True                # save research data (checkpoints, 1s prices, strike accuracy)
RESEARCH_CHECKPOINTS = [600, 420, 300, 240, 180, 120, 90, 65, 30, 10]   # seconds left
DASHBOARD_SEC = 5.0
HISTORY_SEC = 1500                 # keep 25 min of 1s prices
OFFICIAL_SETTLEMENT_WAIT_SEC = 600 # wait up to 10 min for official settlement before using synthetic

LOG_DIR = ""                       # "" = this script's folder

BOT_VERSION = "2.36.0"


def _data_dir() -> str:
    """settings.json + the CSV log live next to the .exe (or next to this script)."""
    d = os.environ.get("BTC_CALLER_DATA_DIR")
    if not d:
        if getattr(sys, "frozen", False) and sys.platform == "darwin":
            import mac_support               # a Mac app can't keep its data next to itself
            d = mac_support.data_dir_15m()
        elif getattr(sys, "frozen", False):
            d = os.path.dirname(os.path.abspath(sys.executable))
        else:
            d = os.path.dirname(os.path.abspath(__file__))
    os.makedirs(d, exist_ok=True)
    return d


SCRIPT_DIR = _data_dir()
SETTINGS_PATH = os.path.join(SCRIPT_DIR, "settings.json")
# Every setting above can be changed in settings.json (created on first run). Code updates
# never overwrite settings.json; new settings added in later versions are appended with defaults.
SETTING_KEYS = [
    "DRY_RUN", "LIVE_EXECUTION", "MAX_RISK_PER_TRADE", "MAX_DAILY_LOSS", "MAX_TRADES_PER_ROUND",
    "LIVE_STRONG_ONLY", "LONG_IS_UP", "EVAL_MAX_SEC_LEFT", "EVAL_MIN_SEC_LEFT",
    "MIN_P_WIN", "Z_MODEL", "VOL_LOOKBACK_SEC", "VOL_BAR_SEC", "MIN_VOL_SAMPLES_SEC",
    "SIGMA_FLOOR_BPS", "MAX_SIGMA_1M_BPS", "MAX_STRIKE_CROSSES_5M", "MAX_JUMP_15S_SIGMAS",
    "MIN_CUSHION_OFFICIAL", "MIN_CUSHION_ESTIMATED", "ESTIMATED_STRIKE_EXTRA_P",
    "MOMENTUM_REVERSAL_SIGMAS", "EMA_FAST", "EMA_SLOW", "EMA_BAR_SEC", "BOOK_LEVELS",
    "BOOK_MIN_IMBALANCE", "BOOK_WALL_MULT", "MIN_SIGNALS", "TAKER_FEE_COEF", "MIN_NET_EDGE", "MAX_ENTRY_PRICE",
    "EXIT_IF_P_BELOW", "EXIT_IF_BID_ABOVE_P", "BOOK_POLL_FAST_SEC", "BOOK_POLL_SLOW_SEC",
    "DASHBOARD_SEC", "LOG_DIR", "RESEARCH_LOG",
    "HEADS_UP_LEAD_SEC", "HEADS_UP_MIN_P", "HEADS_UP_STABLE_SEC",
]
LAUNCHER_DEFAULTS: dict = {}


def load_settings() -> list[str]:
    """Apply settings.json over the defaults above; add any missing keys. Returns notes."""
    notes: list[str] = []
    g = globals()
    data: dict = {}
    if os.path.exists(SETTINGS_PATH):
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("top level must be an object")
        except Exception as e:
            notes.append(f"settings.json unreadable ({e}); using defaults for this run")
            return notes
    for k, v in data.items():
        if k in SETTING_KEYS:
            default = g[k]
            ok = (type(v) is type(default)) or (isinstance(default, float) and type(v) is int)
            if ok:
                g[k] = float(v) if isinstance(default, float) else v
            else:
                notes.append(f"settings.json: {k}={v!r} has wrong type, keeping {default!r}")
    # "" means "this app's folder": never let a reload leave the log folder blank
    if sys.platform == "darwin" and g.get("LOG_DIR") and not os.path.isabs(g["LOG_DIR"]):
        g["LOG_DIR"] = ""                    # a Windows path, from a copied settings.json
    g["LOG_DIR"] = os.environ.get("PM_LOG_DIR") or g.get("LOG_DIR") or SCRIPT_DIR
    g["CSV_PATH"] = os.path.join(g["LOG_DIR"], "btc_15m_calls_log.csv")
    added = [k for k in SETTING_KEYS if k not in data]
    added += [k for k in LAUNCHER_DEFAULTS if k not in data]
    if added:
        for k in SETTING_KEYS:
            data.setdefault(k, g[k])
        for k, v in LAUNCHER_DEFAULTS.items():
            data.setdefault(k, v)
        try:
            with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            notes.append(f"settings.json: added {len(added)} setting(s) with default values")
        except OSError as e:
            notes.append(f"could not write settings.json: {e}")
    return notes


SETTINGS_NOTES = load_settings()
LOG_DIR = os.environ.get("PM_LOG_DIR") or LOG_DIR or SCRIPT_DIR
CSV_PATH = os.path.join(LOG_DIR, "btc_15m_calls_log.csv")
CSV_FIELDS = [
    "timestamp", "slug", "strike", "strike_type", "spot_at_call", "seconds_left",
    "model_prob", "ask_price", "net_edge", "decision", "direction", "signals",
    "skip_reason", "settlement_avg", "actual_outcome", "outcome_source", "result",
    "paper_pnl", "rolling_win_rate", "call_kind", "bid_at_call", "exit_bid", "exit_sec_left",
    "auto_levels", "live_sent", "live_qty", "live_px", "live_pnl",
]


# =============================================================================
# SMALL HELPERS (defensive parsing)
# =============================================================================
def now() -> float:
    return time.time()


def utc_str(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def window_bounds(ts: float) -> tuple[int, int]:
    start = int(ts // WINDOW_SEC) * WINDOW_SEC
    return start, start + WINDOW_SEC


def to_float(x: Any) -> Optional[float]:
    """Parse numbers, numeric strings, and Amount dicts {'value': '0.55', 'currency': 'USD'}."""
    if x is None or isinstance(x, bool):
        return None
    if isinstance(x, (int, float)):
        return float(x) if math.isfinite(x) else None
    if isinstance(x, str):
        try:
            v = float(x.replace(",", "").replace("$", "").strip())
            return v if math.isfinite(v) else None
        except ValueError:
            return None
    if isinstance(x, dict):
        for k in ("value", "px", "price", "amount"):
            if k in x:
                return to_float(x[k])
    return None


def parse_time(x: Any) -> Optional[float]:
    if x is None:
        return None
    if isinstance(x, (int, float)):
        v = float(x)
        return v / 1000.0 if v > 1e12 else v
    if isinstance(x, str):
        s = x.strip()
        if not s:
            return None
        if s.isdigit():
            return parse_time(int(s))
        try:
            s = s.replace("Z", "+00:00")
            if "." in s:  # trim nanoseconds to microseconds
                head, tail = s.split(".", 1)
                frac = "".join(ch for ch in tail if ch.isdigit())
                tz = tail[len(frac):]
                s = f"{head}.{frac[:6]}{tz}"
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except ValueError:
            return None
    return None


def dget(d: Any, *keys: str, default: Any = None) -> Any:
    """Safe nested get: dget(resp, 'marketData', 'bids')."""
    cur = d
    for k in keys:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(k)
        if cur is None:
            return default
    return cur


def find_key(obj: Any, names: set[str], depth: int = 0) -> Any:
    """Depth-first search for the first key (case-insensitive) in names."""
    if depth > 8:
        return None
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str) and k.lower() in names and v is not None:
                return v
        for v in obj.values():
            r = find_key(v, names, depth + 1)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = find_key(v, names, depth + 1)
            if r is not None:
                return r
    return None


STRIKE_KEYS = {"pricetobeat", "price_to_beat", "strikeprice", "strike", "targetprice",
               "target", "threshold", "referenceprice", "openprice", "startprice", "floorstrike"}


def extract_strike(obj: Any) -> Optional[float]:
    terms = find_key(obj, {"assetpriceterms"})
    for src in ([terms] if terms is not None else []) + [obj]:
        v = find_key(src, STRIKE_KEYS)
        f = to_float(v)
        if f is None and isinstance(v, (dict, list)):
            f = to_float(find_key(v, {"value", "price", "px"}))
        if f is not None and f > 1000:  # BTC-sized number, not a probability
            return f
    return None


def phi(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def taker_fee(p: float, contracts: float = 1.0) -> float:
    p = min(max(p, 0.0), 1.0)
    return TAKER_FEE_COEF * contracts * p * (1.0 - p)


def ema(values: list[float], n: int) -> Optional[float]:
    if len(values) < n:
        return None
    k = 2.0 / (n + 1)
    e = sum(values[:n]) / n
    for v in values[n:]:
        e = v * k + e * (1 - k)
    return e


def err_text(e: Exception) -> str:
    """Short readable error: no HTML pages dumped into the log."""
    name = type(e).__name__
    if "RateLimit" in name or getattr(e, "status_code", None) == 429:
        return "rate limited by Polymarket (HTTP 429)"
    text = str(e)
    if "<html" in text.lower() or "<!doctype" in text.lower():
        code = getattr(e, "status_code", None)
        text = f"HTTP {code} error page" if code else "error page returned"
    return f"{name}: {text.strip().splitlines()[0][:100] if text.strip() else ''}"


def log(msg: str) -> None:
    line = f"[{utc_str(now())}Z] {msg}"
    EVENTS.append(line)
    if not DASHBOARD_ACTIVE and not GUI_MODE:
        print(line, flush=True)


EVENTS: deque[str] = deque(maxlen=200)
DASHBOARD_ACTIVE = False
GUI_MODE = False                 # set True by the desktop app: no terminal dashboard
SNAPSHOT: dict = {}              # latest state for the app window (replaced every second)
HISTORY: deque = deque(maxlen=500)   # resolved rounds (CSV rows) for the app's history view
LISTENERS: list = []             # callables(kind, title, body) for alerts: call / exit / result


def log_exception(where: str) -> None:
    """Write a full traceback to app_errors.log next to settings.json."""
    try:
        with open(os.path.join(SCRIPT_DIR, "app_errors.log"), "a", encoding="utf-8") as f:
            f.write(f"[{utc_str(now())}Z] {where}\n{traceback.format_exc()}\n")
    except Exception:
        pass


def cents(v: Optional[float]) -> str:
    """0.735 -> 73.5¢"""
    return "--" if v is None else f"{round(v * 100, 1):g}¢"


def clock(sec: float) -> str:
    return f"{int(sec) // 60}:{int(sec) % 60:02d}"


def notify(kind: str, title: str, body: str) -> None:
    for fn in list(LISTENERS):
        try:
            fn(kind, title, body)
        except Exception:
            pass


# =============================================================================
# SPOT FEEDS -> SYNTHETIC BRTI (median of fresh exchanges, sampled every second)
# =============================================================================
class SpotFeeds:
    def __init__(self) -> None:
        self.last: dict[str, tuple[float, float]] = {}   # name -> (price, ts)
        self.history: deque[tuple[int, float]] = deque(maxlen=HISTORY_SEC)  # (unix_sec, price)

    def update(self, name: str, price: Optional[float]) -> None:
        if price and price > 1000:
            self.last[name] = (price, now())

    def composite(self) -> Optional[float]:
        t = now()
        fresh = [p for p, ts in self.last.values() if t - ts <= SPOT_STALE_SEC]
        return statistics.median(fresh) if fresh else None

    def sources(self) -> str:
        t = now()
        return ",".join(f"{n}{'' if t - ts <= SPOT_STALE_SEC else '(stale)'}"
                        for n, (_, ts) in sorted(self.last.items())) or "none"

    # ---- history accessors ----
    def sample(self) -> None:
        p = self.composite()
        if p is None:
            return
        sec = int(now())
        if self.history and self.history[-1][0] == sec:
            self.history[-1] = (sec, p)
        else:
            # forward-fill short gaps so the ring buffer is truly 1-per-second
            if self.history and 0 < sec - self.history[-1][0] <= 10:
                last_sec, last_p = self.history[-1]
                for s in range(last_sec + 1, sec):
                    self.history.append((s, last_p))
            self.history.append((sec, p))

    def range_prices(self, t0: float, t1: float) -> list[float]:
        """Prices with t0 <= sec < t1."""
        return [p for s, p in self.history if t0 <= s < t1]

    def avg(self, t0: float, t1: float, min_n: int = 50) -> Optional[float]:
        xs = self.range_prices(t0, t1)
        return round(sum(xs) / len(xs), 2) if len(xs) >= min_n else None

    def rolling60(self) -> Optional[float]:
        t = int(now()) + 1
        return self.avg(t - 60, t, min_n=30)

    def bars(self, bar_sec: int, lookback: int) -> list[float]:
        """Close prices of fixed bars over the lookback."""
        t = int(now())
        start = t - lookback
        out: list[float] = []
        cur_bar, cur_p = None, None
        for s, p in self.history:
            if s < start:
                continue
            b = s // bar_sec
            if cur_bar is not None and b != cur_bar:
                out.append(cur_p)
            cur_bar, cur_p = b, p
        if cur_p is not None:
            out.append(cur_p)
        return out

    def coverage(self, lookback: int) -> int:
        t = int(now())
        return sum(1 for s, _ in self.history if s >= t - lookback)


async def ws_loop(name: str, url: str, sub: dict, parse, feeds: SpotFeeds) -> None:
    backoff = 1.0
    while True:
        try:
            async with websockets.connect(url, ping_interval=20, ping_timeout=20,
                                          open_timeout=15, max_size=2**22) as ws:
                await ws.send(json.dumps(sub))
                log(f"{name}: connected")
                backoff = 1.0
                async for raw in ws:
                    try:
                        msg = json.loads(raw)
                    except (ValueError, TypeError):
                        continue
                    try:
                        feeds.update(name, parse(msg))
                    except Exception:
                        pass
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log(f"{name}: disconnected ({err_text(e)}); retry in {backoff:.0f}s")
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, 30.0)


def parse_coinbase(msg: dict) -> Optional[float]:
    if msg.get("channel") != "ticker":
        return None
    for ev in msg.get("events") or []:
        for t in ev.get("tickers") or []:
            if t.get("product_id") == "BTC-USD":
                return to_float(t.get("price"))
    return None


def parse_kraken(msg: dict) -> Optional[float]:
    if msg.get("channel") != "ticker":
        return None
    data = msg.get("data") or []
    if data and isinstance(data[0], dict):
        return to_float(data[0].get("last"))
    return None


class Pressure:
    """Who is pushing the price: Bitcoin bought against sold at market in the last minute, on all three exchanges.
    For the screen only; calls don't use it."""
    WINDOW, MIN_BTC = 60, 0.05

    def __init__(self) -> None:
        self.trades: deque[tuple[float, float]] = deque(maxlen=60_000)      # (time, +BTC bought / -BTC sold)

    def add(self, size: Optional[float], buy: bool) -> None:
        if size:
            self.trades.append((now(), size if buy else -size))

    def read(self) -> Optional[dict]:
        """{"buy": share of buying 0-1, "btc": amount traded}; None when hardly anything traded."""
        t0 = now() - self.WINDOW
        while self.trades and self.trades[0][0] < t0:
            self.trades.popleft()
        xs = [q for _, q in list(self.trades)]
        total = sum(abs(q) for q in xs)
        return {"buy": sum(q for q in xs if q > 0) / total, "btc": total} if total >= self.MIN_BTC else None


PRESSURE = Pressure()


VOL_LEVELS = ((4.3, "Low"), (7.5, "Normal"), (MAX_SIGMA_1M_BPS, "High"))      # bps per minute; above: no 15M calls


def read_volatility(sigma: Optional[float], price: Optional[float]) -> Optional[dict]:
    """How much Bitcoin typically moves in a minute, and whether that is a lot (VOL_LEVELS: a week of real rounds)."""
    if not sigma or not price:
        return None
    bps = sigma / price * 1e4
    level = next((name for top, name in VOL_LEVELS if bps < top), "Extreme")
    return {"usd": sigma, "bps": bps, "level": level}


def parse_coinbase_trades(msg: dict) -> None:
    if msg.get("type") == "match":               # Coinbase names the resting order's side; the buyer/seller is the other
        PRESSURE.add(to_float(msg.get("size")), msg.get("side") == "sell")


def parse_kraken_trades(msg: dict) -> None:
    if msg.get("channel") == "trade" and msg.get("type") == "update":
        for d in msg.get("data") or []:
            PRESSURE.add(to_float(d.get("qty")), d.get("side") == "buy")


def parse_bitstamp(msg: dict) -> Optional[float]:
    if msg.get("event") != "trade":
        return None
    PRESSURE.add(to_float(dget(msg, "data", "amount")), dget(msg, "data", "type") == 0)
    return to_float(dget(msg, "data", "price"))


FEEDS_CFG = [
    ("coinbase", "wss://advanced-trade-ws.coinbase.com",
     {"type": "subscribe", "product_ids": ["BTC-USD"], "channel": "ticker"}, parse_coinbase),
    ("kraken", "wss://ws.kraken.com/v2",
     {"method": "subscribe", "params": {"channel": "ticker", "symbol": ["BTC/USD"]}}, parse_kraken),
    ("bitstamp", "wss://ws.bitstamp.net",
     {"event": "bts:subscribe", "data": {"channel": "live_trades_btcusd"}}, parse_bitstamp),
    ("coinbase trades", "wss://ws-feed.exchange.coinbase.com",
     {"type": "subscribe", "product_ids": ["BTC-USD"], "channels": ["matches"]}, parse_coinbase_trades),
    ("kraken trades", "wss://ws.kraken.com/v2",
     {"method": "subscribe", "params": {"channel": "trade", "symbol": ["BTC/USD"], "snapshot": False}},
     parse_kraken_trades),
]


# =============================================================================
# POLYMARKET US: discovery, strike, order book, orders
# =============================================================================
@dataclass
class Book:
    best_bid: Optional[float] = None     # LONG (Up/Yes) instrument
    best_ask: Optional[float] = None
    bid_vol: float = 0.0
    ask_vol: float = 0.0
    max_bid_lvl: float = 0.0
    max_ask_lvl: float = 0.0
    avg_bid_lvl: float = 0.0
    avg_ask_lvl: float = 0.0
    state: str = ""
    ts: float = 0.0
    bids: list = field(default_factory=list)     # top levels: (price, contracts)
    asks: list = field(default_factory=list)

    @property
    def spread(self) -> Optional[float]:
        if self.best_bid is None or self.best_ask is None:
            return None
        return self.best_ask - self.best_bid

    @property
    def imbalance(self) -> float:  # + = more bid (Up demand)
        tot = self.bid_vol + self.ask_vol
        return (self.bid_vol - self.ask_vol) / tot if tot > 0 else 0.0

    def up_ask(self) -> Optional[float]:
        return self.best_ask

    def up_bid(self) -> Optional[float]:
        return self.best_bid

    def down_ask(self) -> Optional[float]:   # buying NO == selling YES at the YES bid
        return round(1.0 - self.best_bid, 4) if self.best_bid is not None else None

    def down_bid(self) -> Optional[float]:
        return round(1.0 - self.best_ask, 4) if self.best_ask is not None else None


def parse_levels(levels: Any, descending: bool) -> list[tuple[float, float]]:
    out = []
    for lvl in levels or []:
        if not isinstance(lvl, dict):
            continue
        px = to_float(lvl.get("px") if "px" in lvl else lvl.get("price"))
        qty = to_float(lvl.get("qty") if "qty" in lvl else lvl.get("size"))
        if px is None or qty is None:
            continue
        if px > 1.0:  # cents
            px = px / 100.0
        out.append((px, qty))
    out.sort(key=lambda x: x[0], reverse=descending)
    return out


def book_from_marketdata(md: dict) -> Book:
    """Order book from a REST book response or a live-stream marketData message."""
    bids = parse_levels(md.get("bids"), descending=True)[:BOOK_LEVELS]
    asks = parse_levels(md.get("offers") or md.get("asks"), descending=False)[:BOOK_LEVELS]
    b = Book(state=str(md.get("state") or ""), ts=now(), bids=bids, asks=asks)
    if bids:
        b.best_bid = bids[0][0]
        b.bid_vol = sum(q for _, q in bids)
        b.max_bid_lvl = max(q for _, q in bids)
        b.avg_bid_lvl = b.bid_vol / len(bids)
    if asks:
        b.best_ask = asks[0][0]
        b.ask_vol = sum(q for _, q in asks)
        b.max_ask_lvl = max(q for _, q in asks)
        b.avg_ask_lvl = b.ask_vol / len(asks)
    return b


def _env(*names: str) -> Optional[str]:
    for n in names:
        v = os.environ.get(n)
        if v and v.strip():
            return v.strip()
    return None


KEY_ENV_NAMES = ("PM_US_KEY", "POLYMARKET_KEY_ID", "POLYMARKET_US_KEY_ID", "PM_US_KEY_ID")
SECRET_ENV_NAMES = ("PM_US_SECRET", "POLYMARKET_SECRET_KEY", "POLYMARKET_US_SECRET_KEY", "PM_US_SECRET_KEY")


class PolyUS:
    def __init__(self) -> None:
        key = _env(*KEY_ENV_NAMES)
        secret = _env(*SECRET_ENV_NAMES)
        self.key, self.secret = key, secret
        self.authed = bool(key and secret)
        self.client = PolymarketUS(key_id=key, secret_key=secret, timeout=8.0, max_retries=1) \
            if self.authed else PolymarketUS(timeout=8.0, max_retries=1)
        self.series_id: Optional[int] = None
        self.cooldown_until = 0.0
        self.cooldown_len = 0.0

    # ---- rate-limit handling: one 429 pauses ALL Polymarket calls, doubling each time ----
    def cooling(self) -> bool:
        return now() < self.cooldown_until

    def _hit(self, e: Exception) -> bool:
        if "RateLimit" in type(e).__name__ or getattr(e, "status_code", None) == 429:
            self.cooldown_len = min(max(self.cooldown_len * 2, 20.0), 90.0)
            self.cooldown_until = now() + self.cooldown_len
            log(f"Polymarket rate limit hit - pausing Polymarket requests for {self.cooldown_len:.0f}s")
            return True
        return False

    def _ok(self) -> None:
        if self.cooldown_len and not self.cooling():
            self.cooldown_len = max(0.0, self.cooldown_len / 2 - 15)

    # ---- discovery ----
    def _series_id(self) -> Optional[int]:
        if self.series_id is None:
            try:
                r = self.client.series.list({"slug": [SERIES_SLUG], "limit": 5})
                for s in (r or {}).get("series") or []:
                    if s.get("slug") == SERIES_SLUG and s.get("id") is not None:
                        self.series_id = int(s["id"])
                        break
            except Exception as e:
                if not self._hit(e):
                    log(f"series lookup failed: {err_text(e)}")
        return self.series_id

    @staticmethod
    def _is_btc15(ev: dict) -> bool:
        ser = ev.get("series") or {}
        if isinstance(ser, dict) and ser.get("slug") == SERIES_SLUG:
            return True
        text = f"{ev.get('slug', '')} {ev.get('title', '')}".lower()
        return ("btc" in text or "bitcoin" in text) and ("15" in text) and \
               ("up" in text and "down" in text or "updown" in text)

    def _candidate_events(self, w_start: int, w_end: int) -> list[dict]:
        events: list[dict] = []
        iso = lambda t: datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        sid = self._series_id()
        attempts = []
        if sid is not None:
            attempts.append(lambda: self.client.events.list({
                "seriesId": [sid], "closed": False, "limit": 20,
                "endDateMin": iso(w_end - 120), "endDateMax": iso(w_end + 120)}))
            attempts.append(lambda: self.client.events.list({
                "seriesId": [sid], "active": True, "closed": False, "limit": 50}))
        attempts.append(lambda: self.client.events.list({
            "categories": ["crypto"], "active": True, "closed": False, "limit": 100}))
        attempts.append(lambda: self.client.search.query({
            "query": "Bitcoin Up or Down 15", "status": "active", "limit": 50}))
        if sid is not None:
            attempts = attempts[:1]          # the series query is exact; fallbacks only cost requests
        for fn in attempts:
            try:
                r = fn()
                evs = [e for e in (r or {}).get("events") or [] if isinstance(e, dict)]
                evs = [e for e in evs if self._is_btc15(e)]
                if evs:
                    events.extend(evs)
                    if any(self._matches(e, w_start, w_end) for e in evs):
                        break
            except Exception as e:
                if self._hit(e):
                    break
                log(f"discovery call failed: {err_text(e)}")
        return events

    @staticmethod
    def _matches(ev: dict, w_start: int, w_end: int) -> bool:
        end = parse_time(ev.get("endTime") or ev.get("endDate"))
        start = parse_time(ev.get("startTime") or ev.get("startDate"))
        if end is not None and abs(end - w_end) <= 90:
            return True
        if end is None and start is not None and abs(start - w_start) <= 90:
            return True
        return False

    @staticmethod
    def _pick_up_market(ev: dict) -> Optional[dict]:
        mkts = [m for m in ev.get("markets") or [] if isinstance(m, dict) and m.get("slug")]
        if not mkts:
            return None
        for m in mkts:
            o = f"{m.get('outcome', '')} {m.get('title', '')}".lower()
            if "up" in o.split() or o.startswith("up"):
                return m
        return mkts[0]

    def discover(self, w_start: int, w_end: int) -> Optional[dict]:
        """Return {'slug', 'event', 'market', 'strike'} for the current window, or None."""
        if self.cooling():
            return None
        override = os.environ.get("PM_MARKET_SLUG")
        if override:
            detail = self.market_detail(override)
            return {"slug": override, "event": {}, "market": detail or {},
                    "strike": extract_strike(detail)}
        for ev in self._candidate_events(w_start, w_end):
            if not self._matches(ev, w_start, w_end):
                continue
            m = self._pick_up_market(ev)
            if not m:
                continue
            strike = extract_strike(m) or extract_strike(ev)    # events already carry priceToBeat
            detail = m if strike else (self.market_detail(m["slug"]) or m)
            strike = strike or extract_strike(detail)
            return {"slug": m["slug"], "event": ev, "market": detail, "strike": strike}
        return None

    def market_detail(self, slug: str) -> Optional[dict]:
        if self.cooling():
            return None
        try:
            r = self.client.markets.retrieve_by_slug(slug)
            return (r or {}).get("market") or r
        except Exception as e:
            if self._hit(e):
                return None
            log(f"market detail {slug} failed: {err_text(e)}")
            return None

    def refresh_strike(self, slug: str, event_slug: Optional[str]) -> Optional[float]:
        s = extract_strike(self.market_detail(slug))
        if s is None and event_slug:
            try:
                s = extract_strike(self.client.events.retrieve_by_slug(event_slug))
            except Exception:
                pass
        return s

    # ---- order book ----
    def book_from_marketdata(self, md: dict) -> Book:
        return book_from_marketdata(md)

    def book(self, slug: str) -> Optional[Book]:
        if self.cooling():
            return None
        try:
            r = self.client.markets.book(slug)
            self._ok()
        except Exception as e:
            if self._hit(e):
                return None
            if "NotFound" in type(e).__name__ or getattr(e, "status_code", None) == 404:
                return None                  # listed a moment before its order book exists
            log(f"book {slug} failed: {err_text(e)}")
            return None
        md = dget(r, "marketData", default=r) or {}
        b = book_from_marketdata(md)
        return b

    def official_settlement(self, slug: str) -> Optional[float]:
        if self.cooling():
            return None
        try:
            r = self.client.markets.settlement(slug)
            return to_float((r or {}).get("settlement"))
        except Exception as e:
            self._hit(e)
            return None

    # ---- orders (live mode only) ----
    def place_limit(self, slug: str, direction: str, price: float, qty: float) -> Optional[str]:
        """Buy at `price` or better right now; whatever can't fill is cancelled (IOC)."""
        buy_long = (direction == "UP") == LONG_IS_UP
        # Polymarket US order docs: price.value is always the YES price, also when buying NO
        send_px = price if buy_long else 1.0 - price
        params = {
            "marketSlug": slug,
            "intent": "ORDER_INTENT_BUY_LONG" if buy_long else "ORDER_INTENT_BUY_SHORT",
            "type": "ORDER_TYPE_LIMIT",
            "price": {"value": f"{send_px:.2f}", "currency": "USD"},
            "quantity": round(qty, 2),
            "tif": "TIME_IN_FORCE_IMMEDIATE_OR_CANCEL",
            "manualOrderIndicator": "MANUAL_ORDER_INDICATOR_AUTOMATIC",
        }
        r = self.client.orders.create(params)
        return (r or {}).get("id")

    def order_fill(self, order_id: str) -> tuple[float, Optional[float], str]:
        try:
            o = dget(self.client.orders.retrieve(order_id), "order", default={}) or {}
            return to_float(o.get("cumQuantity")) or 0.0, to_float(o.get("avgPx")), str(o.get("state") or "")
        except Exception:
            return 0, None, ""

    def cancel(self, order_id: str, slug: str) -> None:
        try:
            self.client.orders.cancel(order_id, {"marketSlug": slug})
        except Exception as e:
            log(f"cancel {order_id} failed: {err_text(e)}")


# =============================================================================
# ROUND STATE, MODEL, DECISIONS
# =============================================================================
@dataclass
class Round:
    w_start: int
    w_end: int
    slug: Optional[str] = None
    event_slug: Optional[str] = None
    strike: Optional[float] = None
    strike_type: str = "UNKNOWN"         # OFFICIAL / ESTIMATED / UNKNOWN
    book: Optional[Book] = None
    last_discovery: float = 0.0
    last_book: float = 0.0
    # latest evaluation snapshot
    state: str = "WAITING"
    skip_reason: str = ""
    p_win: Optional[float] = None
    z: Optional[float] = None
    sigma_1m: Optional[float] = None
    signals: str = ""
    # locked call
    call_dir: Optional[str] = None        # UP / DOWN
    call_kind: str = ""                   # STRONG / PRICED_IN
    call_snapshot: dict = field(default_factory=dict)
    advisor: str = ""
    trades: int = 0
    order_id: Optional[str] = None
    order_ts: float = 0.0
    fill_checked: float = 0.0
    live_sent: bool = False
    fill_qty: float = 0.0
    fill_px: Optional[float] = None
    finalized: bool = False
    disc_task: Any = None
    waiting_logged: bool = False
    book_live: bool = False
    cps: list = field(default_factory=list)       # research snapshots at checkpoints
    cp_done: set = field(default_factory=set)
    hu_dir_since: dict = field(default_factory=dict)   # direction -> time it became favored
    hu_sent: set = field(default_factory=set)
    headsup: str = ""
    last_window_reason: str = ""                          # final skip reason seen while calls were open
    window_reasons: dict = field(default_factory=dict)    # how often each skip reason held
    book_task: Any = None


class Stats:
    def __init__(self) -> None:
        self.wins = 0
        self.losses = 0
        self.paper_pnl = 0.0
        self.day = datetime.now().date()      # this computer's day, like the 5M bot and paper trading
        self.day_pnl = 0.0          # paper
        self.live_day = 0.0         # real trades only, for the daily loss stop

    def roll_day(self) -> None:
        d = datetime.now().date()
        if d != self.day:
            self.day, self.day_pnl, self.live_day = d, 0.0, 0.0

    @property
    def win_rate(self) -> Optional[float]:
        n = self.wins + self.losses
        return self.wins / n if n else None


def compute_sigma_1m(feeds: SpotFeeds, price: float) -> Optional[float]:
    """1-minute realized vol in USD from 15s returns over the last 10 min."""
    bars = feeds.bars(VOL_BAR_SEC, VOL_LOOKBACK_SEC)
    if len(bars) < 10:
        return None
    diffs = [b - a for a, b in zip(bars, bars[1:])]
    var = sum(d * d for d in diffs) / len(diffs)          # zero-mean realized variance
    sigma = math.sqrt(var) * math.sqrt(60.0 / VOL_BAR_SEC)
    return max(sigma, price * SIGMA_FLOOR_BPS / 1e4)


def win_prob(spot: float, strike: float, sigma_1m: float, sec_left: float) -> tuple[float, float, int]:
    """Returns (P(UP), Z, direction +1/-1) for the evaluation window (sec_left > 60)."""
    mins = max(sec_left / 60.0, 1e-6)
    if Z_MODEL == "averaged" and mins > 1.0:
        eff = mins - 2.0 / 3.0
    else:
        eff = mins
    z = (spot - strike) / (sigma_1m * math.sqrt(eff))
    return phi(z), z, (1 if spot >= strike else -1)


def settlement_prob_live(feeds: SpotFeeds, strike: float, w_end: int, spot: float,
                         sigma_1m: float) -> tuple[Optional[float], Optional[float]]:
    """During the final 60s: P(settlement avg >= strike) using already-observed seconds."""
    t = int(now())
    t0 = w_end - 60
    observed = feeds.range_prices(t0, min(t + 1, w_end))
    k = len(observed)
    m = max(0, 60 - k)
    sigma_s = sigma_1m / math.sqrt(60.0)
    mean = (sum(observed) + m * spot) / 60.0
    var = sigma_s ** 2 * (m * (m + 1) * (2 * m + 1) / 6.0) / 3600.0
    if var <= 0:
        return (1.0 if mean >= strike else 0.0), mean
    return phi((mean - strike) / math.sqrt(var)), mean


def count_strike_crosses(feeds: SpotFeeds, strike: float) -> int:
    bars = feeds.bars(15, 300)
    sides = [1 if b >= strike else -1 for b in bars]
    return sum(1 for a, b in zip(sides, sides[1:]) if a != b)


def max_recent_jump_sigmas(feeds: SpotFeeds, sigma_1m: float) -> float:
    bars = feeds.bars(15, 180)
    if len(bars) < 2 or sigma_1m <= 0:
        return 0.0
    sigma_15 = sigma_1m / 2.0
    return max(abs(b - a) for a, b in zip(bars, bars[1:])) / sigma_15


def evaluate(rd: Round, feeds: SpotFeeds, sec_left: float) -> None:
    """Fill rd.state / skip_reason / p_win etc. Locks a call when all gates pass."""
    _evaluate(rd, feeds, sec_left)
    if (not rd.call_dir and rd.skip_reason and EVAL_MIN_SEC_LEFT <= sec_left <= EVAL_MAX_SEC_LEFT
            and not rd.skip_reason.startswith("OUTSIDE_TIMING")):
        rd.window_reasons[rd.skip_reason.split("(")[0]] = rd.window_reasons.get(
            rd.skip_reason.split("(")[0], 0) + 1
        rd.last_window_reason = rd.skip_reason


def _evaluate(rd: Round, feeds: SpotFeeds, sec_left: float) -> None:
    spot = feeds.composite()
    avg60 = feeds.rolling60()
    rd.skip_reason = ""
    if spot is None:
        rd.state, rd.skip_reason = "SKIP", "NO_SPOT_FEED"
        return
    sigma = compute_sigma_1m(feeds, spot) if feeds.coverage(VOL_LOOKBACK_SEC) >= MIN_VOL_SAMPLES_SEC else None
    rd.sigma_1m = sigma
    if rd.strike is not None and sigma is not None:
        p_up, z, _ = win_prob(spot, rd.strike, sigma, sec_left)
        rd.z = z
        rd.p_win = max(p_up, 1 - p_up)

    if rd.call_dir:          # already locked this round
        return
    if not (EVAL_MIN_SEC_LEFT <= sec_left <= EVAL_MAX_SEC_LEFT):
        rd.state = "WAITING" if sec_left > EVAL_MAX_SEC_LEFT else "SKIP"
        rd.skip_reason = "OUTSIDE_TIMING_WINDOW"
        return
    if rd.slug is None:
        rd.state, rd.skip_reason = "SKIP", "NO_MARKET_FOUND"
        return
    if rd.strike is None:
        rd.state, rd.skip_reason = "SKIP", "NO_STRIKE"
        return
    if sigma is None:
        rd.state, rd.skip_reason = "SKIP", "INSUFFICIENT_HISTORY"
        return

    # Gate 2: volatility / chop
    sigma_bps = sigma / spot * 1e4
    crosses = count_strike_crosses(feeds, rd.strike)
    jump = max_recent_jump_sigmas(feeds, sigma)
    if sigma_bps > MAX_SIGMA_1M_BPS or crosses > MAX_STRIKE_CROSSES_5M or jump > MAX_JUMP_15S_SIGMAS:
        rd.state, rd.skip_reason = "SKIP", (f"HIGH_VOLATILITY(sigma={sigma_bps:.1f}bps,"
                                            f"crosses={crosses},jump={jump:.1f}x)")
        return

    # Gate 3: Z distance + cushion
    p_up, z, d = win_prob(spot, rd.strike, sigma, sec_left)
    direction = "UP" if d > 0 else "DOWN"
    p_win = p_up if d > 0 else 1 - p_up
    estimated = rd.strike_type != "OFFICIAL"
    need_p = MIN_P_WIN + (ESTIMATED_STRIKE_EXTRA_P if estimated else 0.0)
    need_cush = MIN_CUSHION_ESTIMATED if estimated else MIN_CUSHION_OFFICIAL
    cushion = abs(spot - rd.strike)
    if p_win < need_p or cushion < need_cush:
        rd.state, rd.skip_reason = "SKIP", (f"TOO_CLOSE_TO_CALL(p={p_win:.3f}<{need_p:.2f}"
                                            if p_win < need_p else
                                            f"TOO_CLOSE_TO_CALL(cushion=${cushion:.0f}<${need_cush:.0f}") + ")"
        return

    # Gate 4: 4-signal confirmation
    sgn = 1 if direction == "UP" else -1
    s1 = avg60 is not None and sgn * (spot - rd.strike) > 0 and sgn * (avg60 - rd.strike) > 0
    hist = feeds.range_prices(int(now()) - 60, int(now()) + 1)
    move60 = (hist[-1] - hist[0]) if len(hist) >= 30 else 0.0
    s2 = sgn * move60 > -MOMENTUM_REVERSAL_SIGMAS * sigma
    bars = feeds.bars(EMA_BAR_SEC, VOL_LOOKBACK_SEC)
    ef, es = ema(bars, EMA_FAST), ema(bars, EMA_SLOW)
    s3 = ef is not None and es is not None and sgn * (ef - es) > 0
    bk = rd.book
    if bk and (bk.bid_vol + bk.ask_vol) > 0:
        imb = sgn * bk.imbalance
        if direction == "UP":   # need Up bids, no giant Up-offer wall
            wall = bk.avg_bid_lvl > 0 and bk.max_ask_lvl > BOOK_WALL_MULT * bk.avg_bid_lvl
        else:                   # need Up offers (= Down bids), no giant Up-bid wall
            wall = bk.avg_ask_lvl > 0 and bk.max_bid_lvl > BOOK_WALL_MULT * bk.avg_ask_lvl
        s4 = imb >= BOOK_MIN_IMBALANCE and not wall
    else:
        s4 = False
    sig = [s1, s2, s3, s4]
    rd.signals = "".join("Y" if s else "n" for s in sig) + f" ({sum(sig)}/4)"
    if sum(sig) < MIN_SIGNALS:
        rd.state, rd.skip_reason = "SKIP", f"SIGNALS_NOT_ALIGNED[{rd.signals}]"
        return

    # Gate 5: fee-adjusted edge
    ask = (bk.up_ask() if direction == "UP" else bk.down_ask()) if bk else None
    if ask is None or not (0.0 < ask < 1.0):
        has_book = bk is not None and (bk.best_bid is not None or bk.best_ask is not None)
        if has_book:   # the favored side has no sellers: market already ~$0.99, nothing to buy
            rd.state, rd.skip_reason = "SKIP", f"PRICE_TOO_HIGH({direction} no sellers, market ~0.99)"
        else:
            rd.state, rd.skip_reason = "SKIP", "NO_ORDER_BOOK"
        return
    if ask > MAX_ENTRY_PRICE + 1e-9:
        rd.state, rd.skip_reason = "SKIP", (f"PRICE_TOO_HIGH({direction} ask {ask:.2f} > "
                                            f"{MAX_ENTRY_PRICE:.2f}, p={p_win:.2f})")
        return
    fee = taker_fee(ask)
    net_edge = p_win - ask - fee
    kind = "STRONG" if net_edge >= MIN_NET_EDGE else "PRICED_IN"
    rd.call_dir, rd.call_kind = direction, kind
    rd.state = f"CALL {direction}"
    rd.call_snapshot = {
        "timestamp": utc_str(now()), "spot_at_call": round(spot, 2),
        "seconds_left": int(sec_left), "model_prob": round(p_win, 4),
        "ask_price": round(ask, 4), "net_edge": round(net_edge, 4),
        "decision": ("STRONG BUY CALL " + direction) if kind == "STRONG" else
                    f"HIGH-PROBABILITY CALL {direction} (MARKET PRICED IN - MAKER ONLY / NO TAKER EDGE)",
        "signals": rd.signals, "z": round(z, 3), "fee": round(fee, 4),
        "bid_at_call": (bk.up_bid() if direction == "UP" else bk.down_bid()), "call_ts": now(),
    }
    log(f">>> {rd.call_snapshot['decision']} | p={p_win:.3f} ask={ask:.2f} fee={fee:.3f} "
        f"edge={net_edge:+.3f} | spot={spot:,.2f} strike={rd.strike:,.2f} [{rd.strike_type}] "
        f"| {int(sec_left)}s left | {rd.signals}")
    if not GUI_MODE:
        print("\a", end="", flush=True)  # terminal bell
    notify("call_strong" if kind == "STRONG" else "call_pricedin",
           f"{'STRONG BUY' if kind == 'STRONG' else 'LIKELY'} {direction}",
           f"Buy at {cents(ask)}. Bot's odds: {p_win:.0%}."
           + ("" if kind == "STRONG" else " Little value at this price.") + "\n"
           f"BTC {spot:,.0f}, price to beat {rd.strike:,.0f}. {clock(sec_left)} left.")


def heads_up(rd: Round, feeds: SpotFeeds, sec_left: float) -> None:
    """Early warning: a call looks likely soon. Fires once per round per direction."""
    rd.headsup = ""
    if rd.call_dir or rd.strike is None or rd.slug is None:
        return
    if not (EVAL_MIN_SEC_LEFT < sec_left <= EVAL_MAX_SEC_LEFT + HEADS_UP_LEAD_SEC):
        return
    spot = feeds.composite()
    if spot is None or feeds.coverage(VOL_LOOKBACK_SEC) < MIN_VOL_SAMPLES_SEC:
        return
    sigma = compute_sigma_1m(feeds, spot)
    if sigma is None or sigma / spot * 1e4 > MAX_SIGMA_1M_BPS \
            or count_strike_crosses(feeds, rd.strike) > MAX_STRIKE_CROSSES_5M:
        rd.hu_dir_since.clear()
        return
    # judge at the moment the call window opens (or now, if already inside it)
    judge_left = min(sec_left, EVAL_MAX_SEC_LEFT)
    p_up, _, d = win_prob(spot, rd.strike, sigma, judge_left)
    direction = "UP" if d > 0 else "DOWN"
    p = p_up if d > 0 else 1 - p_up
    need_cush = MIN_CUSHION_OFFICIAL if rd.strike_type == "OFFICIAL" else MIN_CUSHION_ESTIMATED
    if p < HEADS_UP_MIN_P or abs(spot - rd.strike) < 0.6 * need_cush:
        rd.hu_dir_since.clear()
        return
    t = now()
    since = rd.hu_dir_since.setdefault(direction, t)
    for other in [k for k in rd.hu_dir_since if k != direction]:
        del rd.hu_dir_since[other]
    eta = max(0, int(sec_left - EVAL_MAX_SEC_LEFT))
    bk = rd.book
    ask = (bk.up_ask() if direction == "UP" else bk.down_ask()) if bk else None
    if ask is not None and ask > MAX_ENTRY_PRICE + 1e-9:
        rd.headsup = ""
        return                      # too expensive to be a call: no heads-up
    when = f"calls open in {clock(eta)}" if eta > 0 else "calls are open"
    rd.headsup = (f"{direction} looks likely ({p:.0%}). BTC is ${abs(spot - rd.strike):,.0f} "
                  f"{'above' if direction == 'UP' else 'below'} the price to beat, and {when}."
                  + (f" {direction} costs {cents(ask)}." if ask is not None else ""))
    if t - since >= HEADS_UP_STABLE_SEC and direction not in rd.hu_sent:
        rd.hu_sent.add(direction)
        log(f"HEADS-UP: {rd.headsup}")
        notify("headsup", f"Heads-up: {direction} call likely",
               rd.headsup + f"\n{clock(sec_left)} left in the round")


def advise(rd: Round, feeds: SpotFeeds, sec_left: float) -> None:
    if not rd.call_dir or rd.strike is None or rd.sigma_1m is None:
        return
    spot = feeds.composite()
    if spot is None:
        return
    if sec_left > 60:
        p_up, _, _ = win_prob(spot, rd.strike, rd.sigma_1m, sec_left)
        mean = None
    else:
        p_up, mean = settlement_prob_live(feeds, rd.strike, rd.w_end, spot, rd.sigma_1m)
        if p_up is None:
            return
    p = p_up if rd.call_dir == "UP" else 1 - p_up
    bk = rd.book
    bid = (bk.up_bid() if rd.call_dir == "UP" else bk.down_bid()) if bk else None
    if sec_left <= 60 and (p < EXIT_IF_P_BELOW or (bid is not None and bid - p >= EXIT_IF_BID_ABOVE_P)):
        verdict = "EXIT EARLY"
        if bid is not None and "exit_bid" not in rd.call_snapshot:   # first exit signal: the paper exit price
            rd.call_snapshot["exit_bid"] = round(bid, 4)
            rd.call_snapshot["exit_sec_left"] = int(sec_left)
    else:
        verdict = "HOLD TO SETTLEMENT"
    proj = f" proj_avg={mean:,.2f}" if mean is not None else ""
    new = f"{verdict} (live p={p:.3f}, bid={bid if bid is not None else 'n/a'}{proj})"
    if verdict != rd.advisor.split(" (")[0] and sec_left <= 60:
        log(f"ADVISOR [{rd.call_dir}]: {new}")
        if verdict == "EXIT EARLY":
            notify("exit", f"SELL EARLY: {rd.call_dir} call",
                   f"Bot's odds are down to {p:.0%}." + (f" You could sell at {cents(bid)}." if bid is not None else ""))
    rd.advisor = new


# =============================================================================
# RESEARCH DATA  (research/ folder next to the .exe)
#   rounds_YYYY-MM-DD.csv  one row per round per checkpoint: every model input + outcome
#   prices_YYYY-MM-DD.csv  1-second prices: composite + each exchange
#   accuracy.csv           own BRTI estimate vs Polymarket's official strike / settlement
# =============================================================================
RESEARCH_DIR = os.path.join(SCRIPT_DIR, "research")

CP_FIELDS = [
    "round_start_utc", "slug", "checkpoint_s", "sec_left", "ts_utc", "weekday", "hour_utc",
    "strike", "strike_type", "spot", "avg60", "dist", "dist_bps", "sigma_1m", "sigma_bps",
    "z_spec", "p_up_spec", "z_avg", "p_up_avg", "crosses_5m", "jump_15s_sigmas",
    "move_60s", "move_180s", "move_since_open", "ema_fast", "ema_slow", "ema_diff",
    "n_feeds", "feed_spread", "coinbase", "kraken", "bitstamp",
    "book_live", "bid", "ask", "spread", "bid_vol5", "ask_vol5", "imbalance",
    "max_bid_lvl", "max_ask_lvl", "state", "skip_reason", "gates", "signals",
    "call_dir", "call_kind", "call_ask", "call_p", "call_edge",
    # filled at resolution
    "outcome", "outcome_source", "settle_avg_own", "settle_official", "strike_own_est",
]
ACC_FIELDS = ["round_start_utc", "slug", "strike_official", "strike_own_est", "strike_diff",
              "settle_official", "settle_own_est", "settle_diff", "outcome", "outcome_source",
              "own_outcome_matches"]


def _append_rows(path: str, fields: list, rows: list) -> None:
    if not rows:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        new = not os.path.exists(path)
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            if new:
                w.writeheader()
            w.writerows(rows)
    except OSError as e:
        log(f"research write failed: {e}")


def _r(v, n=4):
    try:
        return round(float(v), n) if v is not None else ""
    except (TypeError, ValueError):
        return ""


def research_snapshot(rd: "Round", feeds: SpotFeeds, sec_left: float, cp: int) -> dict:
    """All model inputs at one moment, computed the same way regardless of current settings."""
    t = now()
    spot = feeds.composite()
    row: dict = {"round_start_utc": utc_str(rd.w_start), "slug": rd.slug or "", "checkpoint_s": cp,
                 "sec_left": round(sec_left, 1), "ts_utc": utc_str(t),
                 "weekday": datetime.fromtimestamp(t, tz=timezone.utc).strftime("%a"),
                 "hour_utc": datetime.fromtimestamp(t, tz=timezone.utc).hour,
                 "strike": _r(rd.strike, 2), "strike_type": rd.strike_type,
                 "spot": _r(spot, 2), "state": rd.state, "skip_reason": rd.skip_reason,
                 "gates": "".join(g[0] for g in gate_status(rd)), "signals": rd.signals,
                 "call_dir": rd.call_dir or "", "call_kind": rd.call_kind or "",
                 "call_ask": rd.call_snapshot.get("ask_price", ""),
                 "call_p": rd.call_snapshot.get("model_prob", ""),
                 "call_edge": rd.call_snapshot.get("net_edge", ""), "book_live": int(rd.book_live)}
    try:
        tn = time.time()
        fresh = {n: p for n, (p, ts) in feeds.last.items() if tn - ts <= SPOT_STALE_SEC}
        row.update({"n_feeds": len(fresh),
                    "feed_spread": _r(max(fresh.values()) - min(fresh.values()), 2) if fresh else "",
                    "coinbase": _r(fresh.get("coinbase"), 2), "kraken": _r(fresh.get("kraken"), 2),
                    "bitstamp": _r(fresh.get("bitstamp"), 2)})
        avg60 = feeds.rolling60()
        row["avg60"] = _r(avg60, 2)
        if spot is None:
            return row
        sigma = compute_sigma_1m(feeds, spot) if feeds.coverage(VOL_LOOKBACK_SEC) >= 120 else None
        row["sigma_1m"], row["sigma_bps"] = _r(sigma, 3), _r(sigma / spot * 1e4 if sigma else None, 3)
        hist = feeds.range_prices(int(t) - 180, int(t) + 1)
        if len(hist) >= 30:
            row["move_180s"] = _r(hist[-1] - hist[0], 2)
            h60 = hist[-60:]
            row["move_60s"] = _r(h60[-1] - h60[0], 2)
        open_avg = feeds.avg(rd.w_start - 60, rd.w_start, min_n=30)
        if open_avg is not None:
            row["move_since_open"] = _r(spot - open_avg, 2)
        bars = feeds.bars(EMA_BAR_SEC, VOL_LOOKBACK_SEC)
        ef, es = ema(bars, EMA_FAST), ema(bars, EMA_SLOW)
        row.update({"ema_fast": _r(ef, 2), "ema_slow": _r(es, 2),
                    "ema_diff": _r(ef - es if ef is not None and es is not None else None, 3)})
        if rd.strike is not None:
            dist = spot - rd.strike
            row["dist"], row["dist_bps"] = _r(dist, 2), _r(dist / spot * 1e4, 3)
            row["crosses_5m"] = count_strike_crosses(feeds, rd.strike)
            if sigma:
                mins = max(sec_left / 60.0, 1e-6)
                z1 = dist / (sigma * math.sqrt(mins))
                z2 = dist / (sigma * math.sqrt(max(mins - 2.0 / 3.0, 1e-6))) if mins > 1 else z1
                row.update({"z_spec": _r(z1), "p_up_spec": _r(phi(z1)), "z_avg": _r(z2),
                            "p_up_avg": _r(phi(z2)),
                            "jump_15s_sigmas": _r(max_recent_jump_sigmas(feeds, sigma), 3)})
        bk = rd.book
        if bk:
            row.update({"bid": _r(bk.best_bid), "ask": _r(bk.best_ask), "spread": _r(bk.spread),
                        "bid_vol5": _r(bk.bid_vol, 2), "ask_vol5": _r(bk.ask_vol, 2),
                        "imbalance": _r(bk.imbalance), "max_bid_lvl": _r(bk.max_bid_lvl, 2),
                        "max_ask_lvl": _r(bk.max_ask_lvl, 2)})
    except Exception:
        log_exception("research snapshot")
    return row


def research_checkpoints(rd: "Round", feeds: SpotFeeds, sec_left: float) -> None:
    if not RESEARCH_LOG:
        return
    for cp in RESEARCH_CHECKPOINTS:
        if cp not in rd.cp_done and cp - 3 < sec_left <= cp:
            rd.cp_done.add(cp)
            rd.cps.append(research_snapshot(rd, feeds, sec_left, cp))


def research_finish(rd: "Round", outcome: Optional[str], source: str, settle_own: Optional[float],
                    settle_official: Optional[float], strike_own: Optional[float]) -> None:
    if not RESEARCH_LOG:
        return
    day = datetime.fromtimestamp(rd.w_start, tz=timezone.utc).strftime("%Y-%m-%d")
    for row in rd.cps:
        row.update({"outcome": outcome or "", "outcome_source": source,
                    "settle_avg_own": _r(settle_own, 2), "settle_official": _r(settle_official, 2),
                    "strike_own_est": _r(strike_own, 2)})
    _append_rows(os.path.join(RESEARCH_DIR, f"rounds_{day}.csv"), CP_FIELDS, rd.cps)
    official_strike = rd.strike if rd.strike_type == "OFFICIAL" else None
    own_out = ""
    if settle_own is not None and rd.strike is not None and outcome:
        own_out = int(("UP" if settle_own >= rd.strike else "DOWN") == outcome)
    _append_rows(os.path.join(RESEARCH_DIR, "accuracy.csv"), ACC_FIELDS, [{
        "round_start_utc": utc_str(rd.w_start), "slug": rd.slug or "",
        "strike_official": _r(official_strike, 2), "strike_own_est": _r(strike_own, 2),
        "strike_diff": _r(strike_own - official_strike if strike_own is not None and official_strike else None, 2),
        "settle_official": _r(settle_official, 2), "settle_own_est": _r(settle_own, 2),
        "settle_diff": _r(settle_own - settle_official if settle_own is not None and settle_official else None, 2),
        "outcome": outcome or "", "outcome_source": source, "own_outcome_matches": own_out}])


class PriceRecorder:
    """1-second prices (composite + each exchange) to research/prices_YYYY-MM-DD.csv."""
    FIELDS = ["unix_s", "utc", "composite", "coinbase", "kraken", "bitstamp"]

    def __init__(self) -> None:
        self.buf: list = []
        self.last_flush = now()

    def record(self, feeds: SpotFeeds) -> None:
        if not RESEARCH_LOG or not feeds.history:
            return
        sec, comp = feeds.history[-1]
        if self.buf and self.buf[-1]["unix_s"] == sec:
            return
        tn = time.time()
        row = {"unix_s": sec, "utc": utc_str(sec), "composite": round(comp, 2)}
        for n in ("coinbase", "kraken", "bitstamp"):
            p, ts = feeds.last.get(n, (None, 0))
            row[n] = round(p, 2) if p and tn - ts <= SPOT_STALE_SEC else ""
        self.buf.append(row)
        if now() - self.last_flush >= 15:
            self.flush()

    def flush(self) -> None:
        if not self.buf:
            return
        by_day: dict = {}
        for r in self.buf:
            by_day.setdefault(r["utc"][:10], []).append(r)
        for day, rows in by_day.items():
            _append_rows(os.path.join(RESEARCH_DIR, f"prices_{day}.csv"), self.FIELDS, rows)
        self.buf, self.last_flush = [], now()


PRICE_REC = PriceRecorder()


# =============================================================================
# CSV + RESOLUTION
# =============================================================================
def ensure_csv() -> None:
    os.makedirs(os.path.dirname(CSV_PATH) or SCRIPT_DIR, exist_ok=True)
    header = ",".join(CSV_FIELDS)
    try:
        with open(CSV_PATH, "r", encoding="utf-8", newline="") as f:
            body = f.read()
    except OSError:
        body = None
    if body is None or not body.strip():
        with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=CSV_FIELDS).writeheader()
    elif not body.lstrip("\ufeff").startswith(header.split(",")[0] + ","):
        with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:   # header was missing
            f.write(header + "\r\n" + body)
    else:
        first, _, rest = body.lstrip("\ufeff").partition("\n")
        if first.strip() != header:                                    # new columns added: upgrade header
            with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
                f.write(header + "\r\n" + rest)


def write_csv(row: dict) -> None:
    try:
        with open(CSV_PATH, "a", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore").writerow(row)
    except OSError as e:
        log(f"CSV write failed: {e}")


def skip_summary(rd: "Round") -> str:
    """Why a round got no call: the last in-window reason plus the share of time each held."""
    if not rd.window_reasons:
        return rd.last_window_reason or rd.skip_reason
    tot = sum(rd.window_reasons.values())
    mix = ", ".join(f"{k} {v / tot:.0%}" for k, v in
                    sorted(rd.window_reasons.items(), key=lambda kv: -kv[1]))
    return f"{rd.last_window_reason} | {mix}"


async def resolve_round(rd: Round, feeds: SpotFeeds, pm: PolyUS, stats: Stats) -> None:
    """After close: determine outcome (official if available, else synthetic) and log the row."""
    await asyncio.sleep(3)
    synth_avg = feeds.avg(rd.w_end - 60, rd.w_end, min_n=45)
    own_settle = synth_avg
    own_strike = feeds.avg(rd.w_start - 60, rd.w_start, min_n=45)
    official_settle = None
    outcome, source = None, ""
    deadline = now() + OFFICIAL_SETTLEMENT_WAIT_SEC
    while rd.slug and now() < deadline:
        if outcome is None:
            val = await asyncio.to_thread(pm.official_settlement, rd.slug)
            if val is not None:
                if val in (0.0, 1.0):
                    up_won = (val == 1.0) == LONG_IS_UP
                    outcome, source = ("UP" if up_won else "DOWN"), "OFFICIAL"
                elif val > 1000 and rd.strike is not None:
                    official_settle = val
        if official_settle is None and RESEARCH_LOG:
            # official BRTI settlement average, published on the market after close
            detail = await asyncio.to_thread(pm.market_detail, rd.slug)
            terms = find_key(detail, {"assetpriceterms"}) if detail else None
            sp = to_float(find_key(terms, {"settlementprice"})) if terms else None
            if sp is not None and sp > 1000:
                official_settle = sp
        if official_settle is not None and outcome is None and rd.strike is not None:
            outcome, source = ("UP" if round(official_settle, 2) >= rd.strike else "DOWN"), "OFFICIAL_PRICE"
        if official_settle is not None:
            synth_avg = official_settle
        if outcome and (official_settle is not None or not RESEARCH_LOG):
            break
        if outcome and now() > deadline - OFFICIAL_SETTLEMENT_WAIT_SEC + 240:
            break                       # have the result; stop waiting for the price after ~4 min
        if not rd.call_dir and not RESEARCH_LOG:
            break
        await asyncio.sleep(30)
    if outcome is None and synth_avg is not None and rd.strike is not None:
        outcome, source = ("UP" if synth_avg >= rd.strike else "DOWN"), "SYNTHETIC"

    if rd.order_id:
        await check_fill(rd, pm, cancel_rest=True)              # last chance to confirm the fill
    result, pnl, live_pnl = "", 0.0, 0.0
    if rd.call_dir and outcome:
        won = rd.call_dir == outcome
        result = "WIN" if won else "LOSS"
        stats.wins += won
        stats.losses += (not won)
        ask = rd.call_snapshot.get("ask_price") or 0.0
        q = live_check.size_for(ask, MAX_RISK_PER_TRADE) if ask > 0 else 0.0
        pnl = (q if won else 0.0) - q * ask - taker_fee(ask, q)
        if rd.fill_qty > 0 and rd.fill_px is not None:                 # real fill
            q, px = rd.fill_qty, rd.fill_px
            live_pnl = (q if won else 0.0) - q * px - taker_fee(px, q)
        stats.paper_pnl += pnl
        stats.roll_day()
        stats.day_pnl += pnl
        stats.live_day += live_pnl
        real = "" if not rd.live_sent else (f"  |  real {live_pnl:+.2f}" if rd.fill_qty > 0 else "  |  real order didn't fill")
        wr = stats.win_rate or 0.0
        log(f"RESULT {rd.slug}: called {rd.call_dir}, settled {outcome} [{source}] -> {result} "
            f"paper {pnl:+.2f}{real}  winrate={wr:.1%}")
        notify("result", f"{result}: {rd.call_dir} call settled {outcome}",
               f"Paper {pnl:+.2f}{real}  |  W/L {stats.wins}/{stats.losses}  ({wr:.0%})")

    snap = rd.call_snapshot
    row = {
        "timestamp": snap.get("timestamp", utc_str(rd.w_end)), "slug": rd.slug or "",
        "strike": rd.strike if rd.strike is not None else "", "strike_type": rd.strike_type,
        "spot_at_call": snap.get("spot_at_call", ""), "seconds_left": snap.get("seconds_left", ""),
        "model_prob": snap.get("model_prob", round(rd.p_win, 4) if rd.p_win else ""),
        "ask_price": snap.get("ask_price", ""), "net_edge": snap.get("net_edge", ""),
        "decision": snap.get("decision", "SKIP"), "direction": rd.call_dir or "",
        "signals": snap.get("signals", rd.signals), "skip_reason": "" if rd.call_dir else skip_summary(rd),
        "settlement_avg": synth_avg if synth_avg is not None else "",
        "actual_outcome": outcome or "", "outcome_source": source, "result": result,
        "paper_pnl": round(pnl, 4) if result else "",
        "rolling_win_rate": f"{stats.win_rate:.4f}" if stats.win_rate is not None else "",
        "call_kind": rd.call_kind or "", "bid_at_call": snap.get("bid_at_call", ""),
        "exit_bid": snap.get("exit_bid", ""), "exit_sec_left": snap.get("exit_sec_left", ""),
        "auto_levels": snap.get("auto_levels", ""), "live_sent": "1" if rd.live_sent else "",
        "live_qty": rd.fill_qty if rd.live_sent else "",
        "live_px": rd.fill_px if rd.fill_qty > 0 and rd.fill_px is not None else "",
        "live_pnl": round(live_pnl, 4) if rd.live_sent and result else "",
    }
    write_csv(row)
    HISTORY.append(row)
    research_finish(rd, outcome, source, own_settle, official_settle, own_strike)


# =============================================================================
# LIVE EXECUTION
# =============================================================================
def check_auto_fill(rd: Round) -> None:
    """One second after a call: what was really for sale at our price (live test run)."""
    snap, bk = rd.call_snapshot, rd.book
    if "auto_levels" in snap or bk is None or not snap.get("call_ts"):
        return
    age = now() - snap["call_ts"]
    if age < live_check.ORDER_DELAY_SEC:
        return
    if age > 10:
        snap["auto_levels"] = ""           # no fresh book in time: leave this call unmeasured
    elif rd.book_live or bk.ts >= snap["call_ts"] + live_check.ORDER_DELAY_SEC:
        side = bk.asks if rd.call_dir == "UP" else [(round(1 - p, 4), q) for p, q in bk.bids]
        snap["auto_levels"] = live_check.levels_text(side, snap["ask_price"])


HANDED_OVER = False     # a newer version of the app has taken over: this one must not place orders


async def maybe_trade(rd: Round, pm: PolyUS, stats: Stats) -> None:
    if HANDED_OVER or DRY_RUN or not LIVE_EXECUTION or not rd.call_dir or rd.trades >= MAX_TRADES_PER_ROUND:
        return
    if not pm.authed:
        log("LIVE: PM_US_KEY / PM_US_SECRET not set - not trading")
        rd.trades = MAX_TRADES_PER_ROUND
        return
    stats.roll_day()
    if live_check.at_limit(stats.live_day, MAX_RISK_PER_TRADE, MAX_DAILY_LOSS):
        log(f"LIVE: daily loss limit hit ({stats.live_day:.2f}) - no new trades today")
        rd.trades = MAX_TRADES_PER_ROUND
        return
    snap = rd.call_snapshot
    if LIVE_STRONG_ONLY and rd.call_kind != "STRONG":
        rd.trades = MAX_TRADES_PER_ROUND
        return
    px = snap.get("ask_price")
    if px is None or not (0.01 <= px <= 0.99):
        log("LIVE: no valid price for order")
        rd.trades = MAX_TRADES_PER_ROUND
        return
    qty = live_check.size_for(px, MAX_RISK_PER_TRADE)
    rd.trades += 1
    if qty < 0.01:
        log(f"LIVE: ${MAX_RISK_PER_TRADE:.2f} is too little at {px:.2f} - skipped")
        return
    rd.live_sent, rd.order_ts = True, now()
    try:
        oid = await asyncio.to_thread(pm.place_limit, rd.slug, rd.call_dir, px, qty)
        rd.order_id = oid
        log(f"LIVE ORDER BUY {rd.call_dir} {qty:g} @ {px:.2f} id={oid}")
    except Exception as e:
        log(f"LIVE ORDER FAILED: {type(e).__name__}: {str(e)[:120]}")


def fill_price(direction: str, raw: Optional[float], limit: float) -> float:
    """Average fill as a price for our side. avgPx isn't documented for NO orders, so accept
    whichever reading fits a buy that can never cost more than its limit."""
    if raw is None:
        return limit
    if (direction == "UP") == LONG_IS_UP:
        return raw
    ok = [p for p in (1.0 - raw, raw) if p <= limit + 0.0051]
    return min(ok, key=lambda p: limit - p) if ok else limit


async def check_fill(rd: Round, pm: PolyUS, cancel_rest: bool) -> None:
    if not rd.order_id:
        return
    oid, rd.fill_checked = rd.order_id, now()
    q, px, state = await asyncio.to_thread(pm.order_fill, oid)
    if q:
        rd.fill_qty, rd.fill_px = q, fill_price(rd.call_dir, px, rd.call_snapshot.get("ask_price"))
    if state in ("ORDER_STATE_FILLED", "ORDER_STATE_CANCELED", "ORDER_STATE_EXPIRED", "ORDER_STATE_REJECTED"):
        log(f"LIVE: bought {q:g} {rd.call_dir} @ {rd.fill_px:.2f} (avgPx {px})" if q
            else f"LIVE: order didn't fill ({state[12:].lower()})")
        rd.order_id = None
        return
    if cancel_rest and state in ("ORDER_STATE_NEW", "ORDER_STATE_PARTIALLY_FILLED"):
        await asyncio.to_thread(pm.cancel, rd.order_id, rd.slug)
        log(f"LIVE: cancelled unfilled remainder of {rd.order_id} (filled {q})")
        rd.order_id = None


# =============================================================================
# DASHBOARD
# =============================================================================
GATES = ["TIMING", "VOLATILITY", "DISTANCE", "SIGNALS", "EDGE"]


def gate_status(rd: Round) -> list[str]:
    """Per gate: 'pass' / 'fail' / 'wait' derived from the latest evaluation."""
    if rd.call_dir:
        st = ["pass"] * 5
        if rd.call_kind != "STRONG":
            st[4] = "warn"
        return st
    r = rd.skip_reason or ""
    order = [("OUTSIDE_TIMING", 0), ("NO_MARKET", 0), ("NO_STRIKE", 0), ("INSUFFICIENT", 1),
             ("NO_SPOT", 0), ("HIGH_VOL", 1), ("TOO_CLOSE", 2), ("SIGNALS", 3), ("NO_ASK", 4), ("NO_ORDER_BOOK", 4), ("PRICE_TOO_HIGH", 4)]
    fail_at = next((i for key, i in order if r.startswith(key)), None)
    if fail_at is None:
        return ["wait"] * 5
    return ["pass"] * fail_at + ["fail"] + ["wait"] * (4 - fail_at)


def build_snapshot(rd: Round, feeds: SpotFeeds, stats: Stats, sec_left: float) -> dict:
    bk = rd.book
    spot = feeds.composite()
    return {
        "ts": now(), "version": BOT_VERSION, "w_start": rd.w_start, "w_end": rd.w_end,
        "sec_left": sec_left, "slug": rd.slug, "strike": rd.strike, "strike_type": rd.strike_type,
        "spot": spot, "avg60": feeds.rolling60(), "feeds": feeds.sources(),
        "volatility": read_volatility(compute_sigma_1m(feeds, spot) if spot and feeds.coverage(VOL_LOOKBACK_SEC)
                                      >= MIN_VOL_SAMPLES_SEC else None, spot),
        "sigma_1m": rd.sigma_1m, "z": rd.z, "p_win": rd.p_win, "signals": rd.signals,
        "book": None if not bk else {"bid": bk.best_bid, "ask": bk.best_ask, "spread": bk.spread,
                                     "imbalance": bk.imbalance, "state": bk.state,
                                     "age": now() - bk.ts if bk.ts else None},
        "book_live": rd.book_live,
        "state": rd.state, "skip_reason": rd.skip_reason, "gates": gate_status(rd),
        "call_dir": rd.call_dir, "call_kind": rd.call_kind, "call": dict(rd.call_snapshot),
        "advisor": rd.advisor, "headsup": rd.headsup, "wins": stats.wins, "losses": stats.losses,
        "win_rate": stats.win_rate, "paper_pnl": stats.paper_pnl, "day_pnl": stats.day_pnl,
        "live": (not DRY_RUN) and LIVE_EXECUTION, "authed": PM_AUTHED,
        "csv": CSV_PATH, "events": list(EVENTS)[-60:],
        "series": [(sec, px) for sec, px in list(feeds.history)[-1100:] if sec >= rd.w_start - 120],
        "feed_list": feed_list(feeds),
        "drivers": drivers(rd, feeds),
        "eval_max": EVAL_MAX_SEC_LEFT, "eval_min": EVAL_MIN_SEC_LEFT, "min_p": MIN_P_WIN,
        "min_edge": MIN_NET_EDGE,
    }


def feed_list(feeds: SpotFeeds) -> list:
    tn = time.time()
    out = []
    for n in ("coinbase", "kraken", "bitstamp"):
        p, ts = feeds.last.get(n, (None, 0))
        age = tn - ts if ts else None
        out.append({"name": n.capitalize(), "price": p, "age": age,
                    "healthy": age is not None and age <= SPOT_STALE_SEC})
    return out


def drivers(rd: "Round", feeds: SpotFeeds) -> dict:
    d: dict = {}
    try:
        t = int(now())
        h = feeds.range_prices(t - 60, t + 1)
        d["mom"] = (h[-1] - h[0]) if len(h) >= 30 else None
        bars = feeds.bars(EMA_BAR_SEC, VOL_LOOKBACK_SEC)
        ef, es = ema(bars, EMA_FAST), ema(bars, EMA_SLOW)
        d["ema"] = (ef - es) if ef is not None and es is not None else None
        d["imb"] = rd.book.imbalance if rd.book else None
        d["crosses"] = count_strike_crosses(feeds, rd.strike) if rd.strike else None
    except Exception:
        pass
    return d


PM_AUTHED = False


def dashboard(rd: Round, feeds: SpotFeeds, stats: Stats, sec_left: float) -> None:
    spot, avg60 = feeds.composite(), feeds.rolling60()
    bk = rd.book
    f2 = lambda v, fmt="{:,.2f}": fmt.format(v) if v is not None else "n/a"
    mode = "DRY RUN (signals only)" if DRY_RUN or not LIVE_EXECUTION else "LIVE EXECUTION"
    lines = [
        "=" * 78,
        f" POLYMARKET US  BTC 15m CALLER v{BOT_VERSION}  {utc_str(now())} UTC  mode: {mode}",
        "=" * 78,
        f" Round   : {utc_str(rd.w_start)[11:16]}-{utc_str(rd.w_end)[11:16]} UTC   "
        f"{int(sec_left)//60}:{int(sec_left)%60:02d} left   slug: {rd.slug or 'searching...'}",
        f" Strike  : {f2(rd.strike)} [{rd.strike_type}]",
        f" Spot    : {f2(spot)}   60s avg: {f2(avg60)}   dist: "
        f"{f2((spot - rd.strike) if spot and rd.strike else None, '{:+,.2f}')}   feeds: {feeds.sources()}",
        f" Model   : sigma_1m={f2(rd.sigma_1m)}  Z={f2(rd.z, '{:+.2f}')}  "
        f"P_win={f2(rd.p_win, '{:.1%}')}  signals={rd.signals or '-'}",
        f" Book UP : bid {f2(bk.best_bid if bk else None, '{:.2f}')} / ask "
        f"{f2(bk.best_ask if bk else None, '{:.2f}')}  spread {f2(bk.spread if bk else None, '{:.2f}')}  "
        f"imb {f2(bk.imbalance if bk else None, '{:+.2f}')}  {bk.state if bk else ''}",
        "-" * 78,
        f" STATE   : {rd.state}" + (f"   ({rd.skip_reason})" if rd.skip_reason and not rd.call_dir else ""),
    ]
    if rd.call_dir:
        s = rd.call_snapshot
        lines += [f" CALL    : {s.get('decision')}",
                  f"           p={s.get('model_prob')} ask={s.get('ask_price')} edge={s.get('net_edge')} "
                  f"at {s.get('seconds_left')}s left",
                  f" ADVISOR : {rd.advisor or '-'}"]
    wr = stats.win_rate
    lines += ["-" * 78,
              f" Calls W/L {stats.wins}/{stats.losses}  win rate {f2(wr, '{:.1%}')}  "
              f"paper P&L ${stats.paper_pnl:+.2f}  today ${stats.day_pnl:+.2f}",
              f" Log     : {CSV_PATH}", "-" * 78]
    lines += [" " + e for e in list(EVENTS)[-8:]]
    os.system("cls" if os.name == "nt" else "clear")
    print("\n".join(lines), flush=True)


# =============================================================================
# MAIN LOOP
# =============================================================================
async def sampler(feeds: SpotFeeds) -> None:
    while True:
        feeds.sample()
        try:
            PRICE_REC.record(feeds)
        except Exception:
            log_exception("price recorder")
        await asyncio.sleep(1.0 - (now() % 1.0) + 0.01)


# =============================================================================
# LIVE ORDER BOOK (Polymarket US market-data WebSocket; needs an API key, read-only use)
# =============================================================================
BOOK_WS_URL = "wss://api.polymarket.us"
BOOK_WS_PATH = "/v1/ws/markets"


class BookStream:
    def __init__(self) -> None:
        self.want: Optional[str] = None      # slug the engine wants
        self.slug: Optional[str] = None      # slug currently subscribed
        self.book: Optional[Book] = None
        self.ts = 0.0
        self.connected = False
        self.updates = 0
        self.connected_at = self.dropped_at = 0.0
        self.hist: deque = deque(maxlen=3000)    # (time, Book), to look back at an exact moment

    def book_at(self, slug: str, t: float) -> Optional[Book]:
        """The book exactly as it stood at time t, or None if we weren't watching this market then."""
        if not self.connected or self.slug != slug:
            return None
        return next((b for ts, b in reversed(self.hist.copy()) if ts <= t), None)

    def fresh_for(self, slug: Optional[str], max_age: float = 600.0) -> Optional[Book]:
        """The stream only sends when the book changes, so a quiet book is still current
        as long as the connection is up and subscribed to this market."""
        if self.connected and self.book is not None and slug and self.slug == slug \
                and now() - self.ts <= max_age:
            return self.book
        return None


BOOK_5M = BookStream()                   # the 5-minute market's book, for the 5M bot and its live test run


async def book_stream_loop(bs: BookStream, pm: PolyUS, main: Optional[BookStream] = None) -> None:
    """main: the 15M stream, when bs is only the extra 5M one. The 15M stream always comes first: the 5M one
    waits for it, and backs off for an hour if the 15M one drops right after the 5M one connects."""
    tag = "5M live order book" if main else "live order book"
    if not pm.authed:
        if main:
            return
        log("Live order book needs a Polymarket US API key - polling the book instead")
        return
    try:
        from websockets.asyncio.client import connect as ws_connect
        from polymarket_us.auth import create_auth_headers
    except Exception as e:
        log(f"Live order book unavailable ({err_text(e)}) - polling instead")
        return
    backoff, n = 2.0, 0
    while True:
        if not bs.want or (main and not main.connected):
            await asyncio.sleep(1)
            continue
        try:
            headers = create_auth_headers(pm.key, pm.secret, "GET", BOOK_WS_PATH)
            async with ws_connect(BOOK_WS_URL + BOOK_WS_PATH, additional_headers=headers,
                                  ping_interval=20, ping_timeout=20, open_timeout=15,
                                  max_size=2**22) as ws:
                bs.connected, bs.slug, backoff, bs.connected_at = True, None, 2.0, now()
                log(f"Polymarket {tag}: connected (instant updates)")
                rid = None
                while True:
                    if main and 0 <= main.dropped_at - bs.connected_at < 30:
                        raise ConnectionAbortedError("15M order book dropped")
                    if bs.want != bs.slug:
                        if rid:
                            await ws.send(json.dumps({"unsubscribe": {"requestId": rid}}))
                            rid = None
                        if not bs.want:              # new round, market not listed yet: wait
                            bs.slug, bs.book = None, None
                            bs.hist.clear()
                            continue
                        n += 1
                        rid = f"book-{n}"
                        await ws.send(json.dumps({"subscribe": {
                            "requestId": rid, "subscriptionType": "SUBSCRIPTION_TYPE_MARKET_DATA",
                            "marketSlugs": [bs.want]}}))
                        bs.slug, bs.book = bs.want, None
                        bs.hist.clear()
                    try:
                        raw = await asyncio.wait_for(ws.recv(), 1.0)
                    except asyncio.TimeoutError:
                        continue
                    try:
                        msg = json.loads(raw)
                    except (ValueError, TypeError):
                        continue
                    md = msg.get("marketData") if isinstance(msg, dict) else None
                    if isinstance(md, dict):
                        if (md.get("marketSlug") or bs.slug) == bs.slug:
                            bs.book, bs.ts = book_from_marketdata(md), now()
                            bs.updates += 1
                            bs.hist.append((bs.ts, bs.book))
                    elif isinstance(msg, dict) and msg.get("error"):
                        log(f"{tag} error: {str(msg.get('error'))[:120]}")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            msg = err_text(e)
            if "401" in msg or "403" in msg:
                bs.dropped_at = now()
                log(f"{tag} refused ({msg}) - check your API key; polling instead for 5 min")
                bs.connected = False
                await asyncio.sleep(300)
                continue
            if isinstance(e, ConnectionAbortedError) and main:
                backoff = 3600.0
            log(f"{tag} disconnected ({msg}); reconnecting in {backoff:.0f}s")
        bs.connected, bs.dropped_at = False, now()
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, 60.0)


async def discover_task(rd: Round, pm: PolyUS, feeds: SpotFeeds) -> None:
    try:
        if rd.slug is None:
            info = await asyncio.wait_for(asyncio.to_thread(pm.discover, rd.w_start, rd.w_end), 60)
            if info:
                rd.slug = info["slug"]
                rd.event_slug = (info.get("event") or {}).get("slug")
                if info.get("strike"):
                    rd.strike, rd.strike_type = round(info["strike"], 2), "OFFICIAL"
                log(f"Market: {rd.slug}  strike={rd.strike} [{rd.strike_type}]")
            elif not rd.waiting_logged:
                rd.waiting_logged = True
                log("Waiting for Polymarket to list this round (usually ~40s after it opens)")
        elif rd.strike_type != "OFFICIAL":
            st = await asyncio.wait_for(asyncio.to_thread(pm.refresh_strike, rd.slug, rd.event_slug), 30)
            if st:
                rd.strike, rd.strike_type = round(st, 2), "OFFICIAL"
                log(f"Official strike received: {rd.strike}")
        if rd.strike_type != "OFFICIAL" and now() >= rd.w_start + 2:
            est = feeds.avg(rd.w_start - 60, rd.w_start, min_n=50)
            if est is not None and rd.strike_type != "ESTIMATED":
                rd.strike, rd.strike_type = est, "ESTIMATED"
                log(f"Strike ESTIMATED from own 60s average: {est}")
    except asyncio.TimeoutError:
        log("Polymarket lookup timed out - retrying")
    except Exception as e:
        log(f"discovery error: {type(e).__name__}: {e}")
        log_exception("discovery")


async def book_task(rd: Round, pm: PolyUS) -> None:
    try:
        b = await asyncio.wait_for(asyncio.to_thread(pm.book, rd.slug), 20)
        if b:
            rd.book = b
    except Exception as e:
        log(f"order book error: {type(e).__name__}: {e}")


async def engine(feeds: SpotFeeds, pm: PolyUS, stats: Stats, bs: Optional[BookStream] = None) -> None:
    global DASHBOARD_ACTIVE, SNAPSHOT
    w_start, w_end = window_bounds(now())
    rd = Round(w_start, w_end)
    last_dash = 0.0
    while True:
        try:
            t = now()
            ws_, we_ = window_bounds(t)
            if ws_ != rd.w_start:                            # new round
                if rd.order_id:
                    await check_fill(rd, pm, cancel_rest=True)
                asyncio.create_task(resolve_round(rd, feeds, pm, stats))
                rd = Round(ws_, we_)
                log(f"New round {utc_str(ws_)[11:16]}-{utc_str(we_)[11:16]} UTC")
            sec_left = rd.w_end - t

            # discovery / strike and order book run as background tasks so a slow or
            # failing network call can never freeze the loop (or the app window)
            need_disc = rd.slug is None or rd.strike_type != "OFFICIAL"
            if need_disc and (rd.disc_task is None or rd.disc_task.done()) \
                    and t - rd.last_discovery >= DISCOVERY_RETRY_SEC:
                rd.last_discovery = t
                rd.disc_task = asyncio.create_task(discover_task(rd, pm, feeds))
            live = None
            if bs is not None:
                bs.want = rd.slug
                live = bs.fresh_for(rd.slug)
            if live is not None:
                rd.book = live
                rd.book_live = True
            else:
                rd.book_live = False
            poll = BOOK_POLL_FAST_SEC if (sec_left <= EVAL_MAX_SEC_LEFT + 30 or rd.call_dir) \
                else BOOK_POLL_SLOW_SEC
            if live is None and rd.slug and (rd.book_task is None or rd.book_task.done()) \
                    and t - rd.last_book >= poll and not pm.cooling():
                rd.last_book = t
                rd.book_task = asyncio.create_task(book_task(rd, pm))

            try:
                evaluate(rd, feeds, sec_left)
                research_checkpoints(rd, feeds, sec_left)
                heads_up(rd, feeds, sec_left)
                if rd.call_dir:
                    advise(rd, feeds, sec_left)
                    await maybe_trade(rd, pm, stats)
                    check_auto_fill(rd)
                    if rd.order_id and now() - rd.order_ts >= 1 and now() - rd.fill_checked >= 3:
                        await check_fill(rd, pm, cancel_rest=sec_left <= 60)
            finally:
                try:
                    SNAPSHOT = build_snapshot(rd, feeds, stats, rd.w_end - now())
                except Exception:
                    log_exception("snapshot")
            if not GUI_MODE and t - last_dash >= DASHBOARD_SEC:
                last_dash = t
                DASHBOARD_ACTIVE = True
                dashboard(rd, feeds, stats, sec_left)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log(f"engine error: {type(e).__name__}: {e}")
            log_exception("engine loop")
            if not GUI_MODE:
                traceback.print_exc()
        await asyncio.sleep(0.5)


def load_history() -> None:
    try:
        with open(CSV_PATH, "r", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        HISTORY.clear()
        HISTORY.extend(rows[-HISTORY.maxlen:])
    except OSError:
        pass


def restore_stats(stats: "Stats") -> None:
    """Carry win/loss and P&L across restarts (and app updates) from the CSV log."""
    today = datetime.now().date()

    def is_today(ts) -> bool:
        try:
            return datetime.fromisoformat(str(ts)[:19]).replace(tzinfo=timezone.utc).astimezone().date() == today
        except ValueError:
            return False
    for r in HISTORY:
        if r.get("result") in ("WIN", "LOSS"):
            stats.wins += r["result"] == "WIN"
            stats.losses += r["result"] == "LOSS"
            pnl = to_float(r.get("paper_pnl")) or 0.0
            stats.paper_pnl += pnl
            if is_today(r.get("timestamp", "")):
                stats.day_pnl += pnl
                stats.live_day += to_float(r.get("live_pnl")) or 0.0


# Cash in the Polymarket account, read only while a bot is live (the app sets WANT_BALANCE).
WANT_BALANCE = False
ACCOUNT: dict = {"cash": None, "ts": 0.0}


async def balance_loop(pm: PolyUS) -> None:
    said = False
    while True:
        wait = 2.0
        if WANT_BALANCE and pm.authed and not pm.cooling():
            wait = 30.0
            try:
                r = await asyncio.to_thread(pm.client.account.balances)
                rows = (r or {}).get("balances") or []
                row = next((b for b in rows if b.get("currency") in (None, "", "USD")), None)
                cash = to_float((row or {}).get("currentBalance"))
                if cash is not None:
                    ACCOUNT.update(cash=cash, ts=now())
                    said = False
            except Exception as e:
                pm._hit(e)
                if not said:
                    said = True
                    log(f"Couldn't read the Polymarket balance ({err_text(e)}) - will keep trying")
        await asyncio.sleep(wait)


# Polymarket's own 60-second average of Bitcoin, one print a second. The print just before a round opens is its
# price to beat, and the last print of the round decides it. Shown in the app; calls don't use it.
AVG60: dict[int, float] = {}


def avg_line(since: float) -> list:
    """The official average from `since` on, as (second, price)."""
    return sorted((s, v) for s, v in list(AVG60.items()) if s >= since)


def avg_now() -> Optional[float]:
    """The newest official average, or None when it is more than 15 seconds old."""
    last = max(list(AVG60), default=0)
    return AVG60.get(last) if now() - last < 15 else None


async def avg_loop(pm: PolyUS) -> None:
    said = False
    while True:
        if not pm.cooling():
            t = int(now())
            last = max(AVG60, default=0)
            try:
                r = await asyncio.to_thread(pm.client.get, "/v1/asset-prices/history", query={
                    "assets": ["crypto:btc"], "from": max(last - 5, t - 1100), "to": 0,
                    "bucket": "ASSET_PRICE_BUCKET_1S"})
                for s in (r or {}).get("series") or []:
                    for c in s.get("candles") or []:
                        sec, px = int(to_float(c.get("timestamp")) or 0), to_float(c.get("close"))
                        if sec and px:
                            AVG60[sec] = px
                for k in [k for k in AVG60 if k < t - 1300]:
                    del AVG60[k]
                said = False
            except Exception as e:
                pm._hit(e)
                if not said:
                    said = True
                    log(f"Couldn't read Polymarket's 60-second average ({err_text(e)}) - will keep trying")
        await asyncio.sleep(3.0 if not said else 10.0)


async def main() -> None:
    global PM_AUTHED
    ensure_csv()
    load_history()
    if not GUI_MODE:
        print(__doc__.split("HOW IT DECIDES")[0])
        print(f"Version {BOT_VERSION} | settings: {SETTINGS_PATH}")
    for n in SETTINGS_NOTES:
        log(n)
    if not DRY_RUN and LIVE_EXECUTION and not GUI_MODE:
        print("*** LIVE EXECUTION ENABLED: real orders, max "
              f"${MAX_RISK_PER_TRADE:.2f}/trade, daily stop -${MAX_DAILY_LOSS:.2f} ***")
    feeds = SpotFeeds()
    pm = PolyUS()
    PM_AUTHED = pm.authed
    stats = Stats()
    restore_stats(stats)
    tasks = [asyncio.create_task(ws_loop(n, u, s, p, feeds)) for n, u, s, p in FEEDS_CFG]
    tasks.append(asyncio.create_task(sampler(feeds)))
    tasks.append(asyncio.create_task(balance_loop(pm)))
    tasks.append(asyncio.create_task(avg_loop(pm)))
    bs = BookStream()
    tasks.append(asyncio.create_task(book_stream_loop(bs, pm)))
    tasks.append(asyncio.create_task(book_stream_loop(BOOK_5M, pm, main=bs)))
    tasks.append(asyncio.create_task(engine(feeds, pm, stats, bs)))
    await asyncio.gather(*tasks)


def run_in_background():
    """Start the engine on a daemon thread (used by the desktop app)."""
    import threading
    global GUI_MODE
    GUI_MODE = True

    def go():
        while True:
            try:
                asyncio.run(main())
            except Exception as e:  # keep the engine alive no matter what
                log(f"engine crashed: {type(e).__name__}: {e} - restarting in 5s")
                log_exception("engine crashed")
                time.sleep(5)
    t = threading.Thread(target=go, name="btc-engine", daemon=True)
    t.start()
    return t


if __name__ == "__main__":
    if sys.platform == "win32":
        os.system("")  # enable ANSI on Windows terminals
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nStopped. Log:", CSV_PATH)
