# =============================================================================
#  caller_app.py  -  BTC 15m Caller desktop app (Polymarket US 15-minute BTC Up/Down)
# -----------------------------------------------------------------------------
#  Window around btc_engine.py: live chart vs. strike, the call banner, the five
#  gates, order book, stats, history, settings, phone alerts (ntfy) and
#  self-update from GitHub Releases. Built into BTC15mCaller.exe by GitHub Actions.
# =============================================================================

import os
import secrets
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

IS_MAC = sys.platform == "darwin"
if IS_MAC:
    import mac_support
    mac_support.run_engine_if_asked()     # this same program also runs the 5M bot, as its own process
else:
    import one_app
    one_app.run_engine_if_asked()         # the same on Windows
    one_app.open_new_home_if_moved()

APP_NAME = "Ironwood"
APP_VERSION = "2.37.0"                    # stamped from the git tag by the release build
UPDATE_REPO_DEFAULT = "hottemper13-design/Polymarket-AI"
UPDATE_CHECK_MINUTES = 30


def _self_test():
    """`BTC15mCaller.exe --self-test`: import everything the app needs, exit 0 if OK.
    Used by the release build and by the updater before it swaps in a new version."""
    import tempfile
    import traceback
    report = os.path.join(tempfile.gettempdir(), "btc15m_selftest.txt")
    try:
        import importlib
        os.environ["BTC_CALLER_DATA_DIR"] = tempfile.mkdtemp(prefix="btc15m_selftest_")
        for mod in ("PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6.QtNetwork", "requests", "segno", "phone_server", "five_m", "live_check", "tape_backtest", "look_font", "look_wood", "sounds", "sound_data",
                    "websockets", "httpx", "nacl.signing", "polymarket_us", "btc_engine", "updater"):
            importlib.import_module(mod)
        if getattr(sys, "frozen", False) and not IS_MAC:
            assert one_app.mac_support.bot_version(os.path.join(sys._MEIPASS, "five_m_bot", one_app.mac_support.BOT5)) > 0
        if IS_MAC:
            import ssl
            mac_support.fix_certificates()
            assert ssl.create_default_context().cert_store_stats()["x509_ca"] > 50, "no root certificates"
            importlib.import_module("Foundation")
            if mac_support.FROZEN:
                assert mac_support.bot_version(os.path.join(sys._MEIPASS, "five_m_bot", mac_support.BOT5)) > 0
        eng_mod = sys.modules["btc_engine"]
        assert abs(eng_mod.phi(0.0) - 0.5) < 1e-9
        assert eng_mod.extract_strike({"assetPriceTerms": {"priceToBeat": "90000.5"}}) == 90000.5
        with open(report, "w", encoding="utf-8") as fh:
            fh.write("OK\n")
        os._exit(0)
    except BaseException:  # noqa: BLE001
        try:
            with open(report, "w", encoding="utf-8") as fh:
                fh.write(traceback.format_exc())
        except OSError:
            pass
        os._exit(3)


if "--self-test" in sys.argv:
    _self_test()

if IS_MAC:
    mac_support.before_imports()

import re                                                       # noqa: E402
import base64                                                   # noqa: E402
import json                                                     # noqa: E402

import requests                                                 # noqa: E402
from PySide6.QtCore import QByteArray, QEvent, QObject, QPointF, QRectF, Qt, QTimer, QUrl, Signal, Slot  # noqa: E402
from PySide6.QtNetwork import QLocalServer, QLocalSocket                       # noqa: E402
from PySide6.QtGui import (QAction, QBrush, QColor, QDesktopServices, QFont, QFontDatabase, QIcon, QLinearGradient,  # noqa: E402
                           QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,  # noqa: E402
                               QDialogButtonBox, QDoubleSpinBox, QFormLayout, QFrame,
                               QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMainWindow, QMenu, QMessageBox, QPlainTextEdit,
                               QPushButton, QSpinBox, QSystemTrayIcon, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

import btc_engine as eng                                        # noqa: E402
import updater as upd                                           # noqa: E402
import segno                                                    # noqa: E402
import phone_server as phone                                    # noqa: E402
import live_check                                               # noqa: E402
import look_font                                                # noqa: E402
import look_wood                                                # noqa: E402
import sounds                                                   # noqa: E402
import tape_backtest                                            # noqa: E402
import five_m                                                   # noqa: E402
import one_app                                                  # noqa: E402

DATA_DIR = Path(eng.SCRIPT_DIR)
ERROR_LOG = DATA_DIR / "app_errors.log"
MOVE_NOW = os.environ.get("IRONWOOD_MOVE_NOW") == "1"      # build test: don't wait for a quiet moment

# ---------------------------------------------------------------- colors (same palette as 5M Poly AI)
BG = "#0f0b08"
PANEL = "#1a1714"
PANEL2 = "#2c2722"
LINE = "#443b31"
TEXT = "#f5eee1"
DIM = "#b3a897"
UP = "#45b85f"
DOWN = "#e8434a"
WARN = "#ffc233"
LIVE = "#8ab4cf"              # steel blue: heads-up, calls open, open trade
ACCENT = TEXT                 # neutral: color is kept for up/down and what needs attention
IRON = "#f07c1e"              # burnt orange: the selected tab and the plate edge, nothing else
LOGBG = "#120f0d"
HEAD = "font-family:'PolyHead','Bahnschrift Condensed','Arial Narrow';font-weight:400;"    # built-in heavy condensed
# older names used elsewhere in this file
CARD, CARD_EDGE, MINT, PINK, GOLD, BLUE, GREY = PANEL, LINE, UP, DOWN, WARN, LIVE, "#5f5142"

QSS = f"""
QMainWindow, QDialog {{ background: {BG}; }}
QWidget {{ color: {TEXT}; font-family: 'Segoe UI', system-ui, sans-serif; font-size: 10.5pt; }}
QFrame#header {{ background: transparent; border: none; }}
QFrame#header QPushButton {{ color: #dccfb8; }}
QFrame#header QPushButton:hover, QFrame#header QPushButton:checked {{ color: {TEXT}; background: rgba(15,11,8,0.62); }}
QFrame#header QPushButton#updateReady {{ background: {IRON}; color: #14100c; }}
QFrame#card, QFrame#box, QFrame#side {{ background: transparent; border: none; }}
QLabel#cardTitle {{ {HEAD} font-size: 21px; }}
QLabel#brand {{ {HEAD} font-size: 26px; }}
QLabel#dim {{ color: {DIM}; }}
QLabel#small {{ color: {DIM}; font-size: 8.5pt; }}
QPushButton {{ background: transparent; color: {DIM}; border: none; border-radius: 0;
               padding: 6px 12px; {HEAD} font-size: 18px; }}
QPushButton:hover {{ color: {TEXT}; background: {PANEL2}; }}
QPushButton:checked {{ color: {TEXT}; background: {PANEL2}; }}
QPushButton:disabled {{ color: #7d7263; }}
QPushButton:focus {{ outline: none; border-bottom: 2px solid {DIM}; padding-bottom: 4px; }}
QPushButton#tab {{ padding: 10px 14px 8px 14px; border-bottom: 4px solid transparent; font-size: 21px; }}
QPushButton#tab:checked {{ background: transparent; border-bottom: 4px solid {IRON}; }}
QDialog QPushButton, QPushButton#solid {{ background: {PANEL2}; color: {TEXT}; border: 1px solid #5f5142; }}
QDialog QPushButton:hover, QPushButton#solid:hover {{ background: {LINE}; }}
QPushButton#updateReady {{ background: {IRON}; color: #14100c; }}
QPlainTextEdit#log {{ background: {LOGBG}; border: none; border-radius: 0; padding: 8px;
                      font-family: Consolas, 'Cascadia Mono', monospace; font-size: 9pt; }}
QTableWidget {{ background: transparent; border: none; font-size: 10.5pt; font-weight: 600; }}
QTableWidget::item {{ border-bottom: 1px solid #312b25; padding: 4px 6px; }}
QHeaderView {{ background: transparent; border: none; }}
QHeaderView::section {{ background: {PANEL2}; color: {DIM}; border: none; padding: 5px 6px; {HEAD} font-size: 15px; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ background: {LOGBG}; border: 1px solid #5f5142;
                        border-radius: 0; padding: 4px; }}
QTabWidget::pane {{ border: 1px solid {LINE}; border-radius: 0; }}
QTabBar::tab {{ background: {PANEL}; padding: 7px 14px; margin-right: 2px; color: {DIM}; {HEAD} font-size: 17px;
               border-bottom: 3px solid transparent; }}
QTabBar::tab:selected {{ background: {PANEL2}; color: {TEXT}; border-bottom: 3px solid {IRON}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: #5f5142; border-radius: 0; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: #5f5142; border-radius: 0; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QCheckBox::indicator {{ width: 16px; height: 16px; }}
"""


def load_font():
    """The heavy condensed lettering, from inside the program. Falls back to a system font."""
    QFontDatabase.addApplicationFontFromData(QByteArray(base64.b64decode(look_font.TTF)))


def head_font(px):
    f = QFont("PolyHead")
    f.setPixelSize(px)
    return f


def caps(text):
    """Capitals for headings, leaving symbols like σ alone."""
    return "".join(c.upper() if c.isascii() else c for c in str(text))


# ---------------------------------------------------------------- app settings (in settings.json)
APP_DEFAULTS = {
    "NTFY_ENABLED": False, "NTFY_SERVER": "https://ntfy.sh", "NTFY_TOPIC": "",
    "ALERT_HEADSUP": True, "ALERT_STRONG": True, "ALERT_PRICED_IN": True, "ALERT_EXIT": True, "ALERT_RESULTS": False,
    "SOUND": True, "SOUND_VOLUME": 70, "MUTED": False, "CHECK_UPDATES": True, "AUTO_INSTALL_UPDATES": True, "UPDATE_REPO": "",
    "KEEP_IN_TRAY": True, "SHOW_DETAILS": True, "SKIPPED_UPDATE": "",
    "PAPER_BANKROLL": 500.0, "PAPER_STAKE": 10.0, "PAPER_TAKE": "all calls",
    "PAPER_EXITS": "hold to settlement", "PAPER_START": "",
    "PHONE_ENABLED": True, "PHONE_PORT": 8792, "PHONE_TOKEN": "",
    "FIVE_M_ENABLED": True, "FIVE_M_DIR": "", "FIVE_M_AUTOSTART": True, "ALERT_5M": True,
    "PAPER5_BANKROLL": 500.0, "PAPER5_STAKE": 10.0, "PAPER5_START": "", "LIVE5_DAILY_LOSS": 100.0, "LIVE5_SLIP": 3,
}


def read_settings() -> dict:
    try:
        with open(eng.SETTINGS_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
            d = d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        d = {}
    changed = False
    for k, v in APP_DEFAULTS.items():
        if k not in d:
            d[k] = v
            changed = True
    if int(d.get("SETTINGS_REV") or 0) < 2:      # v2.3: alert on every call by default
        d["ALERT_PRICED_IN"] = True
        d["ALERT_HEADSUP"] = True
        d["SETTINGS_REV"] = 2
        changed = True
    if int(d.get("SETTINGS_REV") or 0) < 3:      # v2.9.1: back to Sunday's rules - no price cap
        d["MAX_ENTRY_PRICE"] = 0.99
        d["SETTINGS_REV"] = 3
        changed = True
    if int(d.get("SETTINGS_REV") or 0) < 4:      # v2.14: live copies paper's calls and amount, so ask again first
        d["DRY_RUN"], d["LIVE_EXECUTION"] = True, False
        d["SETTINGS_REV"] = 4
        changed = True
    if int(d.get("SETTINGS_REV") or 0) < 5:      # v2.21: no 15-minute calls above 90c (wins too small there)
        d["MAX_ENTRY_PRICE"] = min(float(d.get("MAX_ENTRY_PRICE") or 0.90), 0.90)
        d["SETTINGS_REV"] = 5
        changed = True
    if int(d.get("SETTINGS_REV") or 0) < 6:      # v2.31: fresh start for both markets - $500, $10 a trade, $100 a day
        t = datetime.now(timezone.utc)
        d.update(PAPER_START=t.strftime("%Y-%m-%d %H:%M:%S"), PAPER5_START=t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                 PAPER_BANKROLL=500.0, PAPER5_BANKROLL=500.0, PAPER_STAKE=10.0, PAPER5_STAKE=10.0,
                 MAX_DAILY_LOSS=100.0, LIVE5_DAILY_LOSS=100.0)
        d["SETTINGS_REV"] = 6
        changed = True
    if not d.get("PHONE_TOKEN"):
        d["PHONE_TOKEN"] = secrets.token_urlsafe(9)
        changed = True
    if not d.get("NTFY_TOPIC"):
        d["NTFY_TOPIC"] = "btc15m-" + secrets.token_hex(5)
        changed = True
    for k in eng.SETTING_KEYS:
        if k not in d:
            d[k] = getattr(eng, k)
            changed = True
    if copy_paper(dict(d)) != d:
        changed = True
    if changed:
        write_settings(d)
    return d


def copy_paper(d: dict) -> dict:
    """Live trading uses paper's amount and paper's choice of calls."""
    d["MAX_RISK_PER_TRADE"] = float(d.get("PAPER_STAKE") or 10)
    d["LIVE_STRONG_ONLY"] = str(d.get("PAPER_TAKE", "")).startswith("STRONG")
    return d


def write_settings(d: dict) -> None:
    copy_paper(d)
    tmp = eng.SETTINGS_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)
    os.replace(tmp, eng.SETTINGS_PATH)
    eng.load_settings()                  # engine picks up new values immediately


def log_error(msg: str) -> None:
    try:
        with open(ERROR_LOG, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}\n")
    except OSError:
        pass


_PUSH = requests.Session()               # keep-alive: no new TLS handshake per alert
_PUSH_POOL = None


def _pool():
    global _PUSH_POOL
    if _PUSH_POOL is None:
        from concurrent.futures import ThreadPoolExecutor
        _PUSH_POOL = ThreadPoolExecutor(max_workers=3, thread_name_prefix="push")
    return _PUSH_POOL


def warm_push(server):
    """Keep the connection to the ntfy server open so the next alert goes out instantly."""
    def go():
        try:
            _PUSH.head(server.rstrip("/") + "/v1/health", timeout=5)
        except Exception:  # noqa: BLE001
            pass
    _pool().submit(go)


def send_push(server, topic, title, body, tags="chart_with_upwards_trend", priority="high",
              blocking=False, click=""):
    def go():
        try:
            r = _PUSH.post(f"{server.rstrip('/')}/{topic}", data=body.encode("utf-8"),
                              headers={"Title": title.encode("latin-1", "replace").decode("latin-1"),
                                       "Priority": priority, "Tags": tags,
                                       **({"Click": click} if click else {})}, timeout=10)
            r.raise_for_status()
            return True, "sent"
        except Exception as exc:  # noqa: BLE001
            log_error(f"push failed: {exc}")
            return False, str(exc)
    if blocking:
        return go()
    _pool().submit(go)
    return True, "queued"


def play_sound():
    if IS_MAC:
        try:
            return mac_support.beep()
        except OSError:
            pass
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:  # noqa: BLE001
        QApplication.beep()


def make_icon(size: int = 64) -> QIcon:
    ico = os.path.join(getattr(sys, "_MEIPASS", _HERE), "app.ico")
    if os.path.exists(ico):
        return QIcon(ico)
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(GOLD))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(2, 2, size - 4, size - 4)
    p.setPen(QColor("#1a1a1a"))
    p.setFont(QFont("Segoe UI", int(size * 0.45), QFont.Weight.Bold))
    p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "15")
    p.end()
    return QIcon(pm)


def fmt(v, spec="{:,.2f}", none="—"):
    try:
        return spec.format(v) if v is not None else none
    except (ValueError, TypeError):
        return none


# =============================================================================
#  PAPER TRADING  (recomputed from the call log, so settings changes apply to all past calls)
# =============================================================================
STOPPED = f"<span style='color:{WARN}'>Daily loss stop reached. Paper trading counts again after midnight.</span>"


class DayStop:
    """The daily loss stop: no trade starts if losing it would take the day past the limit."""
    def __init__(self, limit, amount):
        self.limit, self.amount, self.day, self.pnl = float(limit or 1e12), amount, None, 0.0

    def hit(self, day):
        if day != self.day:
            self.day, self.pnl = day, 0.0
        return live_check.at_limit(self.pnl, self.amount, self.limit)


def paper_results(rows, st, open_call=None, open_bid=None):
    bank = float(st.get("PAPER_BANKROLL") or 100.0)
    stake = float(st.get("PAPER_STAKE") or 10.0)
    strong_only = str(st.get("PAPER_TAKE", "")).startswith("STRONG")
    follow_exits = str(st.get("PAPER_EXITS", "")).startswith("follow")
    since = str(st.get("PAPER_START") or "")
    bal, peak, max_dd = bank, bank, 0.0
    equity, trades = [bank], []
    stop = DayStop(st.get("MAX_DAILY_LOSS"), stake)
    for r in rows:
        if r.get("result") not in ("WIN", "LOSS") or not r.get("direction"):
            continue
        if since and str(r.get("timestamp", "")) < since:
            continue
        kind = r.get("call_kind") or ("STRONG" if "STRONG" in str(r.get("decision", "")) else "PRICED_IN")
        if strong_only and kind != "STRONG":
            continue
        ask = eng.to_float(r.get("ask_price"))
        if not ask or not 0 < ask < 1 or ask > eng.MAX_ENTRY_PRICE + 1e-9:
            continue
        if stop.hit(local_day(r.get("timestamp", ""))):
            continue
        spend = min(stake, bal)
        if spend < 1.0:
            break                                    # busted
        unit = ask + eng.taker_fee(ask)              # taker at the ask, fee included
        qty = int(spend / unit * 100) / 100          # Polymarket US allows 0.01 contracts
        if qty <= 0:
            continue
        cost = qty * unit
        won = r["result"] == "WIN"
        xb = eng.to_float(r.get("exit_bid"))
        if follow_exits and xb is not None and 0 < xb < 1:
            proceeds = qty * (xb - eng.taker_fee(xb))
            how = f"exit {xb:.2f}"
        else:
            proceeds = qty * 1.0 if won else 0.0
            how = "settled"
        pnl = proceeds - cost
        stop.pnl += pnl
        bal += pnl
        peak = max(peak, bal)
        max_dd = max(max_dd, peak - bal)
        equity.append(bal)
        trades.append({"t": r.get("timestamp", ""), "dir": r["direction"], "qty": qty, "ask": ask,
                       "result_won": won, "levels": r.get("auto_levels") or "",
                       "real": (eng.to_float(r.get("live_qty")) or 0.0, eng.to_float(r.get("live_pnl")) or 0.0)
                       if r.get("live_sent") == "1" else None,
                       "cost": cost, "pnl": pnl, "how": how, "won": pnl > 0})
    wins = [t["pnl"] for t in trades if t["pnl"] > 0]
    losses = [t["pnl"] for t in trades if t["pnl"] <= 0]
    out = {"start": bank, "balance": bal, "pnl": bal - bank, "roi": (bal - bank) / bank if bank else 0,
           "n": len(trades), "wins": len(wins), "losses": len(losses),
           "avg_win": sum(wins) / len(wins) if wins else None,
           "avg_loss": sum(losses) / len(losses) if losses else None,
           "max_dd": max_dd, "equity": equity, "trades": trades, "open": None, "stopped": stop.hit(datetime.now().date())}
    if not out["stopped"] and open_call and open_call.get("ask_price") and float(open_call["ask_price"]) <= eng.MAX_ENTRY_PRICE + 1e-9:
        kind = open_call.get("kind")
        if not (strong_only and kind != "STRONG"):
            ask = float(open_call["ask_price"])
            unit = ask + eng.taker_fee(ask)
            qty = int(min(stake, bal) / unit * 100) / 100
            if qty > 0:
                mark = open_bid if open_bid is not None else ask
                out["open"] = {"dir": open_call["dir"], "qty": qty, "ask": ask, "cost": qty * unit,
                               "mark": mark, "unreal": qty * mark - qty * unit,
                               "if_win": qty * 1.0 - qty * unit}
    return out


def paper5_results(settles, st, open_call=None, open_bid=None):
    """5M paper trading: each settled 5M call at the chosen amount, bought at the ask and held to the end."""
    bank = float(st.get("PAPER5_BANKROLL") or 100.0)
    stake = float(st.get("PAPER5_STAKE") or 10.0)
    since = str(st.get("PAPER5_START") or "")
    bal, peak, max_dd, equity, trades = bank, bank, 0.0, [bank], []
    stop = DayStop(st.get("LIVE5_DAILY_LOSS"), stake)
    for r in settles:
        if since and str(r.get("ts_utc", "")) < since:
            continue
        entry = eng.to_float(r.get("entry_ask"))
        pnl1 = eng.to_float(r.get("pnl"))
        q0 = eng.to_float(r.get("qty")) or 1.0
        if not entry or not 0 < entry < 1 or pnl1 is None or q0 <= 0:
            continue
        if stop.hit(local_day(r.get("ts_utc", ""))):
            continue
        spend = min(stake, bal)
        if spend < 1.0:
            break
        qty = int(spend / (entry + eng.taker_fee(entry)) * 100) / 100
        if qty <= 0:
            continue
        win = str(r.get("win")) == "1"
        pnl = qty * ((1.0 if win else 0.0) - entry - eng.taker_fee(entry))       # Polymarket's real fee
        mode = r.get("mode")
        real = (q0, pnl1) if mode == "LIVE_TRADE" else (0.0, 0.0) if mode == "LIVE_SKIPPED" else None
        stop.pnl += pnl
        bal += pnl
        peak = max(peak, bal)
        max_dd = max(max_dd, peak - bal)
        equity.append(bal)
        trades.append({"t": r.get("ts_utc", ""), "dir": r.get("side", ""), "pnl": pnl, "won": win,
                       "id": r.get("call_id"), "ask": entry, "real": real})
    wins = [t["pnl"] for t in trades if t["won"]]
    losses = [t["pnl"] for t in trades if not t["won"]]
    out = {"start": bank, "balance": bal, "pnl": bal - bank, "roi": (bal - bank) / bank if bank else 0,
           "n": len(trades), "wins": len(wins), "losses": len(losses),
           "avg_win": sum(wins) / len(wins) if wins else None,
           "avg_loss": sum(losses) / len(losses) if losses else None,
           "max_dd": max_dd, "equity": equity, "trades": trades, "open": None, "stopped": stop.hit(datetime.now().date())}
    if not out["stopped"] and open_call and open_call.get("entry"):
        entry = float(open_call["entry"])
        unit = entry + eng.taker_fee(entry)
        qty = int(min(stake, bal) / unit * 100) / 100
        if qty > 0:
            mark = open_bid if open_bid is not None else entry
            out["open"] = {"dir": open_call.get("side"), "qty": qty, "ask": entry, "cost": qty * unit,
                           "mark": mark, "unreal": qty * mark - qty * unit, "if_win": qty * 1.0 - qty * unit}
    return out


def signed_money(x):
    return "--" if x is None else f"{'+' if x >= 0 else '-'}${abs(x):,.2f}"


def paper_profits(result):
    """Profit of every call the paper balance counts, by call: the column adds up to the balance."""
    return {t.get("id") or t["t"]: t["pnl"] for t in (result or {}).get("trades") or []}


def real_profits(kind, rows):
    """Real-money profit by call. 0 contracts filled -> None (the order went in but nothing was bought)."""
    if kind == 15:
        return {r.get("timestamp"): (eng.to_float(r.get("live_pnl")) or 0.0) if eng.to_float(r.get("live_qty")) else None
                for r in rows if r.get("live_sent") == "1" and r.get("result") in ("WIN", "LOSS")}
    return {r.get("call_id"): eng.to_float(r.get("pnl")) if r.get("mode") == "LIVE_TRADE" else None
            for r in rows if r.get("mode") in ("LIVE_TRADE", "LIVE_SKIPPED")}


def fill_profit(table, i, key, settled, paper, real):
    """The PROFIT cell (paper) and, once real orders exist, the REAL cell."""
    pnl = paper.get(key)
    cells = [(7, signed_money(pnl), pnl, "" if pnl is not None or not settled else
              "Not counted: before your last reset, after a daily loss stop, or outside your paper settings.")]
    r = real.get(key)
    cells.append((8, signed_money(r) if r is not None else "Not filled" if key in real else "--", r, ""))
    for j, text, v, tip in cells:
        it = QTableWidgetItem(text)
        it.setForeground(QBrush(QColor(DIM if v is None else UP if v >= 0 else DOWN)))
        it.setToolTip(tip)
        table.setItem(i, j, it)


# =============================================================================
#  WIDGETS (5M Poly AI style)
# =============================================================================
def lbl(text="", name=None, css=None, wrap=False):
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    if css:
        w.setStyleSheet(css)
    w.setWordWrap(wrap)
    return w


def nice(text):
    """'STRONG BUY UP' -> 'Strong buy UP' (the call direction stays in capitals)."""
    words = [w if w in ("UP", "DOWN") else w.lower() for w in str(text).split()]
    out = " ".join(words)
    return out[:1].upper() + out[1:]


def qr_pixmap(text, box=6):
    """A QR code for `text`: black on white with the blank border cameras need."""
    rows = [list(r) for r in segno.make(text, error="m", micro=False).matrix_iter(border=4)]
    pm = QPixmap(len(rows) * box, len(rows) * box)
    pm.fill(QColor("#ffffff"))
    p = QPainter(pm)
    for y, row in enumerate(rows):
        for x, dark in enumerate(row):
            if dark:
                p.fillRect(x * box, y * box, box, box, QColor("#000000"))
    p.end()
    return pm


class Wood(QWidget):
    """The window's backdrop: dark walnut planks, with a brighter rail behind the top bar."""
    RAIL = 58

    def __init__(self):
        super().__init__()
        self.tile = QPixmap()
        self.tile.loadFromData(base64.b64decode(look_wood.DESK))

    def paintEvent(self, _):
        p = QPainter(self)
        w, h, r = self.width(), self.height(), self.RAIL
        p.fillRect(self.rect(), QColor(BG))
        p.drawTiledPixmap(0, r, w, h - r, self.tile)
        p.fillRect(0, r, w, h - r, QColor(12, 8, 5, 70))
        p.drawTiledPixmap(0, 0, w, r, self.tile, 0, 146)
        shade = QLinearGradient(0, r, 0, r + 14)              # the rail throws a shadow on the planks
        shade.setColorAt(0, QColor(0, 0, 0, 170))
        shade.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(0, r, w, 14, shade)
        p.fillRect(0, r - 2, w, 2, QColor("#94774a"))


class Card(QFrame):
    def __init__(self, title: str = ""):
        super().__init__()
        self.setObjectName("card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(20, 18, 20, 18)
        self.lay.setSpacing(9)
        if title:
            self.lay.addWidget(lbl(caps(title), "cardTitle"))

    def paintEvent(self, _):
        """A steel plate: two corners cut off, a lit top edge, a thin rim."""
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h, c = self.width() - 1.0, self.height() - 1.0, 16.0
        plate = QPainterPath(QPointF(c, 0.5))
        for x, y in ((w, 0.5), (w, h - c), (w - c, h), (0.5, h), (0.5, c)):
            plate.lineTo(x, y)
        plate.closeSubpath()
        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0, QColor("#27221d"))
        g.setColorAt(min(1.0, 120 / max(h, 1)), QColor(PANEL))
        p.setBrush(g)
        p.setPen(QPen(QColor(LINE), 1))
        p.drawPath(plate)
        p.setPen(QPen(QColor("#94774a"), 2))
        p.drawLine(QPointF(c + 1, 1.5), QPointF(w - 1, 1.5))


class Toast(Wood):
    """A note in the bottom-right corner: click it to open the app. Goes away by itself."""
    RAIL = 0

    def __init__(self, win, title, body, sec):
        super().__init__()
        self.win = win
        self.setWindowFlags(Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedWidth(400)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(9, 9, 9, 9)
        card = Card()
        words = caps(title).replace(":", " ").split()
        col = UP if "WIN" in words else DOWN if "LOSS" in words else UP if "UP" in words else DOWN if "DOWN" in words else TEXT
        card.lay.addWidget(lbl(caps(title), css=f"{HEAD}font-size:25px;color:{col};", wrap=True))
        if body:
            card.lay.addWidget(lbl(body, wrap=True))
        lay.addWidget(card)
        self.adjustSize()
        area = (win.screen() or QApplication.primaryScreen()).availableGeometry()
        self.move(area.right() - self.width() - 16, area.bottom() - self.height() - 16)
        QTimer.singleShot(sec * 1000, self.close)

    def mousePressEvent(self, _):
        self.close()
        self.win.show_normal()


class StatBox(QFrame):
    """Dim caption over a number."""
    def __init__(self, caption, big=16):
        super().__init__()
        self.setObjectName("box")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 2, 0, 2)
        v.setSpacing(2)
        self.cap = lbl(caps(caption), css=f"color:{DIM};{HEAD}font-size:15px;")
        self.val = lbl("--", css=f"{HEAD}font-size:{self.scale(big)}px;")
        v.addWidget(self.cap)
        v.addWidget(self.val)

    def set(self, text, color=None, big=None):
        self.val.setText(text)
        self.val.setStyleSheet(f"{HEAD}font-size:{self.scale(big or 16)}px;" + (f"color:{color};" if color else ""))


    @staticmethod
    def scale(px):
        return round(px * 1.5)                    # condensed letters are narrow, so they can be tall


class ProbBar(QWidget):
    """Gauge of 50 blocks: the green part is the chance of UP, the red part the chance of DOWN."""
    def __init__(self):
        super().__init__()
        self.setFixedHeight(18)
        self.p = None

    def set(self, p):
        self.p = p
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        n, step = 50, self.width() / 50
        up = None if self.p is None else round(max(0.0, min(1.0, self.p)) * n)
        for i in range(n):
            col = LINE if up is None else (UP if i < up else DOWN)
            a, b = round(i * step), round((i + 1) * step) - 3
            p.fillRect(a, 0, max(1, b - a), self.height(), QColor(col))


class SideCard(QFrame):
    """UP / DOWN side: colored top edge, ask, edge vs model, small table."""
    def __init__(self, side):
        super().__init__()
        self.side = side
        self.setObjectName("side")
        col = UP if side == "UP" else DOWN
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        top = QHBoxLayout()
        top.addWidget(lbl(side, css=f"{HEAD}font-size:28px;color:{col};"))
        top.addStretch()
        self.ask_lbl = lbl("--", css=f"{HEAD}font-size:34px;")
        top.addWidget(self.ask_lbl)
        v.addLayout(top)
        self.edge = lbl("--", css=f"color:{DIM};")
        self.edge.setAlignment(Qt.AlignmentFlag.AlignRight)
        v.addWidget(self.edge)
        self.rows = {}
        self.more = QWidget()                     # shown with Details
        grid = QGridLayout(self.more)
        grid.setContentsMargins(0, 4, 0, 0)
        grid.setVerticalSpacing(2)
        for i, k in enumerate(["Bot's odds", "Could sell at", "Fee", "Edge after fee"]):
            a = lbl(k, css=f"color:{DIM};font-size:9.5pt;")
            b = lbl("--", css="font-size:9.5pt;")
            b.setAlignment(Qt.AlignmentFlag.AlignRight)
            grid.addWidget(a, i, 0)
            grid.addWidget(b, i, 1)
            self.rows[k] = b
        v.addWidget(self.more)

    def set(self, ask, bid, p, fee=None):
        self.ask_lbl.setText(fmt(ask, "${:.2f}", "--"))
        if ask is None or p is None:
            self.edge.setText("no price yet")
            self.edge.setStyleSheet(f"color:{DIM};")
            for k in self.rows:
                self.rows[k].setText("--")
            if p is not None:
                self.rows["Bot's odds"].setText(f"{p:.0%}")
            return
        fee = eng.taker_fee(ask) if fee is None else fee
        net = p - ask - fee
        col = UP
        self.edge.setText(f"edge {signed_cents(net)}")
        self.edge.setStyleSheet(f"color:{col if net > 0 else DIM};")
        self.rows["Bot's odds"].setText(f"{p:.0%}")
        self.rows["Could sell at"].setText(eng.cents(bid))
        self.rows["Fee"].setText(eng.cents(fee))
        self.rows["Edge after fee"].setText(signed_cents(net))


class PriceChart(QWidget):
    """BTC for the current round vs. the price to beat, with call and settlement windows."""
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(190)
        self.snap = {}

    def update_snap(self, snap):
        self.snap = snap
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(4, 6, -64, -20)
        s = self.snap
        series = s.get("series") or []
        w0, w1 = s.get("w_start"), s.get("w_end")
        strike = s.get("strike")
        if not series or not w0:
            p.setPen(QColor(DIM))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Waiting for price feeds…")
            return
        emax, emin = s.get("eval_max", 240), s.get("eval_min", 65)
        t0, t1 = w0 - 120, w1
        avg = [q for q in eng.avg_line(t0) if q[0] <= t1]
        ys = [px for _, px in series + avg] + ([strike] if strike else [])
        lo, hi = min(ys), max(ys)
        pad = max((hi - lo) * 0.12, 15.0)
        lo, hi = lo - pad, hi + pad
        X = lambda t: r.left() + (t - t0) / (t1 - t0) * r.width()
        Y = lambda v: r.bottom() - (v - lo) / (hi - lo) * r.height()
        p.fillRect(QRectF(QPointF(X(w1 - emax), r.top()), QPointF(X(w1 - emin), r.bottom())),
                   QColor(255, 255, 255, 9))
        p.fillRect(QRectF(QPointF(X(w1 - 60), r.top()), QPointF(X(w1), r.bottom())), QColor(255, 255, 255, 16))
        p.setFont(head_font(14))
        for i in range(3):
            v = lo + (hi - lo) * i / 2
            y = Y(v)
            p.setPen(QColor(DIM))
            p.drawText(QPointF(r.right() + 6, y + 4), f"{v:,.0f}")
        for k, name in ((w0, "OPEN"), (w1 - emax, "CALLS OPEN"), (w1 - 60, "SETTLES")):
            p.drawText(QPointF(X(k) + 3, r.bottom() + 14), name)
        if strike:
            p.setPen(QPen(QColor("#b3a897"), 1.6, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(r.left(), Y(strike)), QPointF(r.right(), Y(strike)))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if len(avg) > 1:                           # the official 60-second average, which decides the round
            path = QPainterPath(QPointF(X(avg[0][0]), Y(avg[0][1])))
            for t, v in avg[1:]:
                path.lineTo(X(t), Y(v))
            p.setPen(QPen(QColor(LIVE), 2.2))
            p.drawPath(path)
        last = series[-1][1]
        col = QColor(UP if (strike is None or last >= strike) else DOWN)
        path = QPainterPath(QPointF(X(series[0][0]), Y(series[0][1])))
        for t, v in series[1:]:
            path.lineTo(X(t), Y(v))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(col, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.BevelJoin))
        p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawRect(QRectF(X(series[-1][0]) - 5, Y(last) - 5, 10, 10))
        x = r.right() - 4                          # what the two lines are
        for name, c in (("60-SEC AVG", QColor(LIVE)), ("PRICE", col)):
            x -= p.fontMetrics().horizontalAdvance(name)
            p.setPen(c)
            p.drawText(QPointF(x, r.top() + 14), name)
            x -= 14
        if strike:                                 # drawn last, on its own backing, so the line can't cross it
            tag = f"PRICE TO BEAT {strike:,.2f}"
            box = QRectF(r.left(), Y(strike) - 23, p.fontMetrics().horizontalAdvance(tag) + 14, 19)
            p.fillRect(box, QColor(15, 11, 8, 215))
            p.setPen(QColor(TEXT))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, tag)


def rgba(hex_color, alpha):
    """'#2fbf71', 0.12 -> 'rgba(47,191,113,0.12)' (Qt reads 8-digit hex as #AARRGGBB)."""
    h = hex_color.lstrip("#")
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{alpha})"


def pill(text, color, filled=False):
    """Colored word for the calls tables."""
    w = QLabel(caps(text))
    w.setStyleSheet(f"QLabel {{ color:{color}; padding:0 3px; {HEAD} font-size:19px; background:transparent; }}")
    return w


def show_avg(box, target):
    """Polymarket's 60-second average, green above the price to beat and red below."""
    v = eng.avg_now()
    box.set(fmt(v, "{:,.2f}", "--"), (UP if v >= target else DOWN) if v and target else None)


def avg_box():
    b = StatBox("60-sec average")
    b.setToolTip("Polymarket's own average of the last 60 seconds. Its value when the round ends decides the winner.")
    return b


def cushion(z):
    """1.35 -> '1.4x': how many typical moves (for the time left) away from the price to beat."""
    return "--" if z is None else f"{abs(z):.1f}× a typical move"


def cushion_box():
    b = StatBox("Cushion")
    b.setToolTip("How far Bitcoin is from the price to beat, compared with how far it usually moves in the time left.\n"
                 "Under 1× can easily flip. Over 2× rarely does.")
    return b


VOL_COLOR = {"Low": LIVE, "Normal": None, "High": WARN, "Extreme": DOWN}


class MarketRow(QWidget):
    """How wild Bitcoin is and who is pushing it, the same on both tabs."""
    def __init__(self):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(16)
        self.vol = StatBox("Volatility")
        self.vol.setToolTip("How much Bitcoin typically moves in one minute, from the last 10 minutes.\n"
                            "Low and High are the calmest and wildest quarter of past rounds. At Extreme the 15-minute bot doesn't call.")
        h.addWidget(self.vol, 2)
        side = QWidget()
        side.setToolTip("Bitcoin bought against sold at market in the last 60 seconds on Coinbase, Kraken and Bitstamp.\n"
                        "It shows who is pushing now, not where the price will finish.")
        v = QVBoxLayout(side)
        v.setContentsMargins(0, 2, 0, 2)
        v.setSpacing(5)
        top = QHBoxLayout()
        self.buy = lbl("", css=f"color:{UP};{HEAD}font-size:17px;")
        self.sell = lbl("", css=f"color:{DOWN};{HEAD}font-size:17px;")
        cap = lbl(caps("Pressure, 60 sec"), css=f"color:{DIM};{HEAD}font-size:15px;")
        top.addWidget(self.buy)
        top.addStretch()
        top.addWidget(cap)
        top.addStretch()
        top.addWidget(self.sell)
        v.addLayout(top)
        self.bar = ProbBar()
        self.bar.setFixedHeight(12)
        v.addWidget(self.bar)
        h.addWidget(side, 3)
        self.refresh(None)

    def refresh(self, vol):
        if vol:
            self.vol.set(f"{caps(vol['level'])}  ·  ${vol['usd']:,.0f} / MIN", VOL_COLOR.get(vol["level"]))
        else:
            self.vol.set("--")
        p = eng.PRESSURE.read()
        self.bar.set(p["buy"] if p else None)
        self.buy.setText(f"BUYERS {p['buy']:.0%}" if p else "BUYERS --")
        self.sell.setText(f"SELLERS {1 - p['buy']:.0%}" if p else "SELLERS --")


class Clock(QLabel):
    """Time left, as plain large text. setStyleSheet('color:#hex;') sets the color."""
    def __init__(self):
        super().__init__("--:--")
        self.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.setStyleSheet(f"color:{TEXT};")

    def setStyleSheet(self, css):
        super().setStyleSheet(css + HEAD + "font-size:64px;")


class GateRow(QWidget):
    """The five entry checks as stamped plates with a tick, cross or dot."""
    LABELS = ["Timing", "Volatility", "Distance", "Signals", "Edge"]
    STYLE = {"pass": (UP, "✓"), "fail": (DOWN, "✕"), "warn": (WARN, "!"), "wait": (DIM, "·")}

    def __init__(self):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 2, 0, 0)
        h.setSpacing(6)
        self.items = []
        for name in self.LABELS:
            b = QLabel(name)
            b.setAlignment(Qt.AlignmentFlag.AlignCenter)
            h.addWidget(b, 1)
            self.items.append((b, name))
        self.set(["wait"] * 5)

    def set(self, states):
        for (b, name), st in zip(self.items, states):
            col, icon = self.STYLE.get(st, self.STYLE["wait"])
            on = st != "wait"
            b.setText(f"{icon}  {caps(name)}")
            b.setStyleSheet(f"QLabel {{ color:{col if on else DIM}; background:{PANEL2}; padding:6px 2px; {HEAD} font-size:16px; "
                            f"border-bottom:3px solid {col if on else LINE}; }}")


class StakeBox(QDoubleSpinBox):
    """'$10 per trade' box on a paper card: saves the amount and recalculates right away."""
    def __init__(self, win, key):
        super().__init__()
        self.win, self.key = win, key
        self.setRange(1, 100_000)
        self.setDecimals(0)
        self.setSingleStep(5)
        self.setPrefix("$")
        self.setSuffix(" per trade")
        self.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.setKeyboardTracking(False)           # apply when you stop typing / press Enter
        self.setToolTip("How much each paper and live trade uses (fee included). Changes recalculate all past calls.")
        self.setStyleSheet(f"QDoubleSpinBox {{ background:{LOGBG}; border:1px solid #5f5142; border-radius:0; "
                           f"padding:4px 8px; {HEAD} font-size:18px; min-width:108px; }}")
        self.setValue(float(win.settings.get(key) or 10))
        self.valueChanged.connect(self.save)

    def save(self, v):
        st = self.win.settings
        if abs(float(st.get(self.key) or 0) - v) < 1e-9:
            return
        five = self.key == "PAPER5_STAKE"
        live = self.win.live5() if five else self.win.live15()
        if live:
            loss = float(st.get("LIVE5_DAILY_LOSS" if five else "MAX_DAILY_LOSS") or 10)
            if not real_money_ok(self.win, v, loss, "5-minute" if five else "15-minute"):
                self.clearFocus()
                self.sync()
                return
        st[self.key] = float(v)
        try:
            write_settings(st)
        except OSError as e:
            log_error(f"stake save: {e}")
        if five:
            self.win.sync_5m_amount(confirm=live)

    def sync(self):
        v = float(self.win.settings.get(self.key) or 10)
        if not self.hasFocus() and abs(self.value() - v) > 1e-9:
            self.blockSignals(True)
            self.setValue(v)
            self.blockSignals(False)


class Sparkline(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(54)
        self.vals = []

    def set(self, vals):
        self.vals = list(vals)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 4, -2, -4)
        v = self.vals
        if len(v) < 2:
            p.setPen(QColor(DIM))
            p.setFont(head_font(15))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Your balance chart starts after the first settled call")
            return
        lo, hi = min(v), max(v)
        if hi - lo < 1e-9:
            hi, lo = hi + 1, lo - 1
        X = lambda i: r.left() + i / (len(v) - 1) * r.width()
        Y = lambda x: r.bottom() - (x - lo) / (hi - lo) * r.height()
        p.setPen(QPen(QColor("#94774a"), 1, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(r.left(), Y(v[0])), QPointF(r.right(), Y(v[0])))
        col = QColor(UP if v[-1] >= v[0] else DOWN)
        path = QPainterPath(QPointF(X(0), Y(v[0])))
        for i, x in enumerate(v[1:], 1):
            path.lineTo(X(i), Y(x))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(col, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.MiterJoin))
        p.drawPath(path)


# Why there is no call, in the same plain words on both tabs: (start of the bot's own reason, text, check)
REASONS = (
    ("NO_SPOT", "Waiting for BTC price feeds", None), ("feeds", "Waiting for BTC price feeds", None),
    ("NO_MARKET", "Waiting for Polymarket to list this round", None), ("no market", "Waiting for Polymarket to list this round", None),
    ("order book not open", "Waiting for Polymarket to open this round", None),
    ("NO_STRIKE", "Waiting for the price to beat", None), ("no price to beat", "Waiting for the price to beat", None),
    ("PTB not", "Waiting for the official price to beat", None),
    ("NO_ORDER_BOOK", "Waiting for Polymarket prices", 4), ("no order book", "Waiting for Polymarket prices", None),
    ("Polymarket rate limit", "Polymarket asked us to slow down for a moment", None), ("market ", "Polymarket has paused this market", None),
    ("INSUFFICIENT", "Gathering price history", 1),
    ("HIGH_VOL", "Price is too choppy", 1), ("chop", "Price is too choppy", 1), ("ATR", "Price is barely moving", 1),
    ("TOO_CLOSE", "Too close to the price to beat", 2), ("dead-zone", "Too close to the price to beat", 2),
    ("SIGNALS", "Signals don't agree yet", 3), ("edge persisting", "Checking that the edge holds", 3),
    ("PRICE_TOO_HIGH", "Price is outside our range", 4), ("ask ", "Price is outside our range", 4),
    ("edge ", "Not enough edge at this price", 4), ("no priced side", "Waiting for Polymarket prices", 4),
    ("thin book", "Not enough for sale at this price", 4), ("spread", "Gap between buy and sell price is too wide", 4),
    ("no bid", "Gap between buy and sell price is too wide", 4),
    ("loss-streak", "Pausing after losses in a row", None), ("already called", "Already called this round", None),
)


def plain_reason(raw):
    return next((t for k, t, _ in REASONS if raw.startswith(k)), raw.split("(")[0].replace("_", " ").lower().capitalize())


def opens_at(emax, sec_left):
    return f"Calls open at {emax // 60}:{emax % 60:02d} left (in {int(sec_left - emax)}s)"


def entry_line(ask, model):
    return f"Buy at {eng.cents(ask)}  ·  bot's odds {fmt(model, '{:.0%}')}"


def call_details(edge, sec_left):
    left = eng.to_float(sec_left)
    return f"  ·  edge {signed_cents(edge)}" + (f"  ·  called with {eng.clock(left)} left" if left is not None else "")


def signed_cents(v):
    """What the bot thinks a $1 contract is worth above its price and fee."""
    return "--" if v is None else ("+" if v >= 0 else "-") + eng.cents(abs(v))


PLAN_WORDS = (
    (r"HOLD TO SETTLEMENT \(cushion (-?[\d.]+) sd\)", r"Hold to the end  ·  cushion \1× a typical move"),
    (r"EARLY EXIT at TP or bid \(cushion only (-?[\d.]+) sd\)", r"Sell early  ·  cushion only \1× a typical move"),
    (r"HOLD, exit at bid if cushion < ([\d.]+) sd", r"Hold, but sell if the cushion drops under \1×"),
    (r"At T-1:00: HOLD if BTC is >= (\$[\d,]+) on our side of the strike \(now ([+-])([\d,]+)\); otherwise EARLY EXIT at TP/bid",
     r"At 1:00 left: hold if BTC is at least \1 on our side of the price to beat (now \2$\3), otherwise sell"),
)


def plain_advice(raw):
    """'HOLD TO SETTLEMENT (live p=0.880, bid=0.74)' -> "Hold to the end  ·  odds now 88%  ·  could sell at 74¢"."""
    for pat, new in PLAN_WORDS:                       # the 5M bot's hold / sell plans
        if re.match(pat, raw or ""):
            return re.sub(pat, new, raw)
    m = re.match(r"(EXIT EARLY|HOLD TO SETTLEMENT) \(live p=([\d.]+), bid=([\d.]+|n/a)", raw or "")
    if not m:
        return (raw or "").replace("HOLD TO SETTLEMENT", "Hold to the end").replace("EXIT EARLY", "Sell early")
    bid = eng.to_float(m[3])
    return (("Sell early" if m[1] == "EXIT EARLY" else "Hold to the end") + f"  ·  odds now {float(m[2]):.0%}"
            + (f"  ·  could sell at {eng.cents(bid)}" if bid is not None else ""))


def advice(text):
    text = plain_advice(text)
    col = DOWN if text.upper().startswith(("SELL", "EXIT", "EARLY EXIT")) else UP
    return f"<span style='color:{col};font-weight:700'>{text}</span>" if text else ""


def five_headline(s, left, details=False):
    """5M bot's state in the app's words: (headline, color, reason, hold/exit plan, the five checks).
    Shared by the 5-minute tab and the phone page."""
    cfg, live, calls = s.get("settings") or {}, s.get("live") or {}, s.get("calls") or []
    emax, emin = int(cfg.get("TAU_MAX", 150)), int(cfg.get("TAU_MIN", 20))
    cur = calls[0] if calls and calls[0].get("slug") == (live.get("window") or {}).get("slug") else None
    raw = live.get("reason") or ""
    if cur:
        sub = entry_line(cur.get("entry"), cur.get("p"))
        if details:
            sub += call_details(cur.get("edge"), cur.get("tau"))
        return (f"BUY {cur.get('side')}", UP if cur.get("side") == "UP" else DOWN, sub,
                plain_advice(cur.get("plan") or ""), ["pass"] * 5)
    if left > emax:
        return "WAITING", DIM, opens_at(emax, left), "", ["fail"] + ["wait"] * 4
    if left < emin:
        return "NO CALL", DIM, "Call window closed for this round", "", ["fail"] + ["wait"] * 4
    check = next((g for k, _, g in REASONS if raw.startswith(k)), None)
    gates = ["pass"] + ["wait"] * 4 if check is not None else ["wait"] * 5
    if check is not None:
        gates[check] = "fail"
        if check == 2:                    # the 5M bot checks choppiness before distance
            gates[1] = gates[3] = "pass"
        elif check == 1:
            gates[3] = "pass"
    side = (live.get("verdict") or "").split(" ")[-1]
    if raw.startswith("edge persisting") and side in ("UP", "DOWN"):
        return f"HEADS-UP {side}", LIVE, plain_reason(raw), "", gates
    return "NO CALL", DIM, plain_reason(raw), "", gates


def show_time(card, sec_left, w0, w1, emax, emin):
    t = lambda ts: datetime.fromtimestamp(ts).strftime("%I:%M %p").lstrip("0")
    is_open = emin <= sec_left <= emax
    card.clock.setText(f"{int(sec_left)//60}:{int(sec_left)%60:02d}")
    card.clock.setStyleSheet("color:" + (LIVE if is_open else (WARN if sec_left <= 60 else ACCENT)) + ";")
    card.window.setText(f"{t(w0)} – {t(w1)}" + ("  ·  calls open" if is_open else ""))


def show_call(card, head, color, sub, extra=""):
    card.verdict.setText(caps(head))
    card.verdict.setStyleSheet(f"{HEAD}font-size:{54 if len(str(head)) < 13 else 42}px;color:{color};")
    card.sub.setText(sub)
    card.extra.setText(extra)


def hero_card(boxes):
    """Call on the left, time left on the right, then the odds bar and a few numbers."""
    card = Card()
    card.lay.setSpacing(12)
    top = QHBoxLayout()
    vr, cl = QVBoxLayout(), QVBoxLayout()
    vr.setSpacing(4)
    cl.setSpacing(2)
    card.verdict = lbl("--", css=f"{HEAD}font-size:54px;color:{DIM};")
    card.sub = lbl("", css=f"color:{DIM};", wrap=True)
    card.extra = lbl("", wrap=True)
    for w in (card.verdict, card.sub, card.extra):
        vr.addWidget(w)
    vr.addStretch()
    card.clock = Clock()
    card.window = lbl("", css=f"color:{DIM};font-size:9pt;")
    card.window.setAlignment(Qt.AlignmentFlag.AlignRight)
    cl.addWidget(card.clock)
    cl.addWidget(card.window)
    cl.addStretch()
    top.addLayout(vr, 1)
    top.addLayout(cl)
    card.lay.addLayout(top)
    card.pbar = ProbBar()
    card.lay.addWidget(card.pbar)
    row = QHBoxLayout()
    card.pup, card.pdown = lbl("UP --", css=f"color:{UP};{HEAD}font-size:19px;"), lbl("DOWN --", css=f"color:{DOWN};{HEAD}font-size:19px;")
    row.addWidget(card.pup)
    row.addStretch()
    row.addWidget(card.pdown)
    card.lay.addLayout(row)
    kv = QHBoxLayout()
    kv.setSpacing(16)
    for b in boxes:
        kv.addWidget(b, 1)
    card.lay.addLayout(kv)
    card.market = MarketRow()
    card.lay.addWidget(card.market)
    card.gates = GateRow()
    card.lay.addWidget(card.gates)
    return card


def set_odds(card, p):
    card.pbar.set(p)
    card.pup.setText(f"UP {p:.0%}" if p is not None else "UP --")
    card.pdown.setText(f"DOWN {1 - p:.0%}" if p is not None else "DOWN --")


def sides_card(a, b):
    card = Card()
    row = QHBoxLayout()
    row.setSpacing(40)
    row.addWidget(a, 1)
    row.addWidget(b, 1)
    card.lay.addLayout(row)
    return card


def calls_table():
    t = QTableWidget(0, 9)
    t.setHorizontalHeaderLabels(["TIME", "CALL", "PRICE", "ODDS", "EDGE", "LEFT", "RESULT", "PROFIT", "REAL"])
    t.setColumnHidden(8, True)                    # shown once there are real orders
    t.horizontalHeaderItem(7).setToolTip("Paper profit at your amount per trade, after the fee")
    t.horizontalHeaderItem(8).setToolTip("Profit on the real order")
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    t.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    t.verticalHeader().hide()
    t.setShowGrid(False)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
    t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    t.setMinimumHeight(150)
    t.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    t.verticalHeader().setDefaultSectionSize(34)
    return t


def empty_calls(t):
    t.setRowCount(1)
    it = QTableWidgetItem("No calls yet. A call only comes when every check passes.")
    it.setForeground(QBrush(QColor(DIM)))
    t.setItem(0, 0, it)
    t.setSpan(0, 0, 1, 9)


def simple_columns(table, details):
    """Time, call, price, result; Details adds the model %. History has every column."""
    for c in (3, 4, 5):                       # model, edge, seconds left
        table.setColumnHidden(c, c != 3 or not details)


def paper_card(page, stake, on_reset, title):
    """Paper balance. Sets p_bal, p_pnl, ... on `page`; returns the card and its Details-only parts."""
    card = Card()
    head = QHBoxLayout()
    head.addWidget(lbl(caps(title), "cardTitle"))
    head.addStretch()
    head.addWidget(stake)
    card.lay.addLayout(head)
    page.p_bal, page.p_pnl, page.p_n = StatBox("Balance", 26), StatBox("Profit / loss", 18), StatBox("Won / lost", 18)
    page.p_roi, page.p_avg, page.p_dd = StatBox("Return", 14), StatBox("Avg win / loss", 14), StatBox("Max drawdown", 14)
    row = QHBoxLayout()
    row.setSpacing(16)
    for b in (page.p_bal, page.p_pnl, page.p_n):
        row.addWidget(b, 1, Qt.AlignmentFlag.AlignBottom)
    card.lay.addLayout(row)
    page.p_spark = Sparkline()
    card.lay.addWidget(page.p_spark)
    page.p_open = lbl("", css="font-size:9.5pt;", wrap=True)
    card.lay.addWidget(page.p_open)
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet(f"background:{LINE};")
    card.lay.addWidget(line)
    h4 = QHBoxLayout()
    h4.addWidget(lbl("LIVE TRADING", "cardTitle"))
    h4.addStretch()
    page.l_tag = lbl("TEST RUN", css=f"color:{DIM};{HEAD}font-size:17px;")
    h4.addWidget(page.l_tag)
    page.live_row = h4
    card.lay.addLayout(h4)
    page.l_bal, page.l_pnl = StatBox("Balance", 18), StatBox("Profit / loss", 18)
    page.l_n, page.l_miss = StatBox("Won / lost", 18), StatBox("Not filled", 18)
    r4 = QHBoxLayout()
    r4.setSpacing(10)
    for b in (page.l_bal, page.l_pnl, page.l_n, page.l_miss):
        r4.addWidget(b, 1)
    card.lay.addLayout(r4)
    page.l_note = lbl("", css=f"color:{DIM};font-size:9pt;", wrap=True)
    card.lay.addWidget(page.l_note)
    more = QWidget()
    mv = QVBoxLayout(more)
    mv.setContentsMargins(0, 4, 0, 0)
    r2 = QHBoxLayout()
    for b in (page.p_roi, page.p_avg, page.p_dd):
        b.setMinimumHeight(42)
        r2.addWidget(b, 1)
    mv.addLayout(r2)
    r3 = QHBoxLayout()
    page.p_cfg = lbl("", css=f"color:{DIM};font-size:9pt;")
    r3.addWidget(page.p_cfg, 1)
    rb = QPushButton("RESET")
    rb.setObjectName("solid")
    rb.setToolTip("Start counting from now with the starting balance")
    rb.clicked.connect(on_reset)
    r3.addWidget(rb)
    mv.addLayout(r3)
    card.lay.addWidget(more)
    return card, [more]


def live_note(c):
    cash = "Balance is the cash in your Polymarket account, not counting open trades. Both bots share it."
    if c["real"]:
        if not c["n"]:
            return "Live trading is on. Real results show up after the first trade settles. " + cash
        return "Real trades: same calls and amount as paper. " + cash
    if not c["n"] and "left" in c:
        return "Live trading is off: a test run with no real money. Checking past calls against Polymarket's trade records."
    if not c["n"]:
        return "Live trading is off, so this is a test run with no real money. It starts with the next call."
    note = f"Live trading is off: a test run with no real money, over {c['n']} call{'s' if c['n'] != 1 else ''}."
    if c["partial"]:
        note += f" {c['partial']} filled only partly."
    if c["past"] and c["now"]:
        note += f" Newest {c['now']}: quick estimate, confirmed each evening."
    if c["past"]:
        note += (" Rebuilt from Polymarket's trade records"
                 + (f"; {c['close']} were too close to be sure." if c["close"] else "."))
    if c.get("left"):
        note += f" Checking {c['left']} more."
    elif c["past"] and c["unknown"]:
        note += f" {c['unknown']} more calls get added after Polymarket posts that day's trades, each evening."
    return note


def live_balance(c, bankroll):
    """Live on: the cash in the Polymarket account. Live off: paper's starting balance plus the test run."""
    if not c["real"]:
        return float(bankroll or 0) + c["pnl"]
    return eng.ACCOUNT["cash"] if time.time() - eng.ACCOUNT["ts"] < 600 else None


def show_live(page, c):
    page.l_bal.set(fmt(c.get("balance"), "${:,.2f}", "--"), None, 18)
    page.l_pnl.set(f"{'+' if c['pnl'] >= 0 else '-'}${abs(c['pnl']):,.2f}" if c["n"] else "--",
                   (UP if c["pnl"] >= 0 else DOWN) if c["n"] else None, 18)
    page.l_n.set(f"{c['wins']} / {c['losses']}" if c["n"] else "--", None, 18)
    page.l_miss.set(str(c["missed"]) if c["n"] else "--", None, 18)
    page.l_tag.setText("REAL MONEY" if c["real"] else "TEST RUN")
    page.l_tag.setStyleSheet(f"color:{DOWN if c['real'] else DIM};{HEAD}font-size:17px;")
    page.l_note.setText(live_note(c))


def live_results(kind, rows, st, is_live, checks=None, tape=None):
    """Live trading's own profit: real trades while live is on, otherwise the test run."""
    if kind == 15:
        tr = [{**t, "won": t["result_won"]} for t in paper_results(rows, {**st, "PAPER_BANKROLL": 1e9, "MAX_DAILY_LOSS": None})["trades"]]
        stake = float(st.get("PAPER_STAKE") or 10)
    else:
        tr = paper5_results(rows, {**st, "PAPER5_BANKROLL": 1e9, "LIVE5_DAILY_LOSS": None})["trades"]
        for t in tr:
            t.update({k: ((checks or {}).get(t["id"]) or {}).get(k) for k in ("levels", "close", "past")})
        stake = float(st.get("PAPER5_STAKE") or 10)
    for t in tr:
        t["day"] = local_day(t["t"])
    if is_live:
        out = live_check.real_run([{**t, "got": t["real"][0], "pnl": t["real"][1]} for t in tr if t["real"]])
        out["balance"] = live_balance(out, None)
        return out
    out = live_check.test_run(tr, stake, float(st.get("MAX_DAILY_LOSS" if kind == 15 else "LIVE5_DAILY_LOSS") or 10))
    if tape:
        out.update(left=tape.left, tape_status=tape.status)
    out["balance"] = live_balance(out, st.get("PAPER_BANKROLL" if kind == 15 else "PAPER5_BANKROLL") or 100.0)
    return out


def local_day(ts):
    """'2026-12-25 04:00:00' or '2026-12-25T04:00:00Z' (UTC) -> this computer's date."""
    try:
        return datetime.fromisoformat(str(ts)[:19].replace("T", " ")).replace(tzinfo=timezone.utc).astimezone().date()
    except ValueError:
        return None


def real_money_ok(parent, amount, loss, what="15-minute"):
    """Ask before a change that makes real orders bigger."""
    return QMessageBox.question(
        parent, APP_NAME, f"Live trading is ON for the {what} bot.\n\nEach real order will use up to ${amount:,.2f}. "
        f"It stops for the day once real losses reach ${loss:,.2f}, so one trade can lose more than that if the "
        "amount is bigger.\n\nUse this amount with real money?") == QMessageBox.StandardButton.Yes


def log_box():
    t = QPlainTextEdit()
    t.setObjectName("log")
    t.setReadOnly(True)
    t.setMaximumBlockCount(600)
    return t


def two_columns(page):
    root = QHBoxLayout(page)
    root.setContentsMargins(26, 24, 26, 26)
    root.setSpacing(22)
    left, right = QVBoxLayout(), QVBoxLayout()
    for lay, stretch in ((left, 135), (right, 100)):
        lay.setSpacing(20)
        root.addLayout(lay, stretch)
    return left, right


class LogDialog(QDialog):
    """Settings -> App -> Activity log: what each bot has been doing, for troubleshooting."""
    def __init__(self, parent, logs):
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} - Activity log")
        self.resize(820, 560)
        tabs = QTabWidget()
        for name, box in logs:
            tabs.addTab(box, name)
        QVBoxLayout(self).addWidget(tabs)


def compare_note(c):
    """The line under the old-against-new test, for the window and the phone."""
    a, b = c["rules"]
    if min(a["n"], b["n"]) >= c["target"]:
        first = f"Both have {c['target']} calls: enough to judge."
    else:
        first = f"{a['n']} and {b['n']} of {c['target']} calls."
    return (f"{first} Paper only, ${c['stake']:.0f} a trade. Market expected = wins the prices paid point to; "
            "rules with real skill win clearly more than that.")


class CompareCard(Card):
    """Old and new 5M rules on the same rounds."""
    def __init__(self):
        super().__init__("Old rules vs new rules")
        g = QGridLayout()
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(6)
        for j, t in enumerate(("", "Won / lost", "Market expected", "Profit", "If real")):
            g.addWidget(lbl(t, css=f"color:{DIM};font-size:9pt;"), 0, j)
            g.setColumnStretch(j, 1)
        self.cells = [[lbl("--", css="font-size:11pt;font-weight:600;") for _ in range(5)] for _ in range(2)]
        for i, row in enumerate(self.cells):
            for j, w in enumerate(row):
                g.addWidget(w, i + 1, j)
        self.lay.addLayout(g)
        self.note = lbl("", css=f"color:{DIM};font-size:9pt;", wrap=True)
        self.lay.addWidget(self.note)
        self.hide()

    def show_result(self, c):
        self.setVisible(bool(c))
        if not c:
            return
        for row, r in zip(self.cells, c["rules"]):
            n = r["n"]
            row[0].setText(r["name"])
            row[1].setText(f"{r['wins']} / {r['losses']}" + (" +1 open" if r["open"] else ""))
            row[2].setText(f"{r['expected']:.0f} / {n - r['expected']:.0f}" if n else "--")
            for w, v in ((row[3], r["paper"]), (row[4], r["live"])):
                w.setText(f"{'+' if v >= 0 else '-'}${abs(v):,.2f}" if n else "--")
                w.setStyleSheet("font-size:11pt;font-weight:600;" + (f"color:{UP if v >= 0 else DOWN};" if n else ""))
        self.note.setText(compare_note(c))


class FiveMPanel(QWidget):
    """Live view of the 5M Poly AI engine (it keeps running as its own program)."""
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.events_seen = 0.0
        self.calls_sig = None
        self.details = False
        left, right = two_columns(self)

        # only shown when something needs attention: engine down, update ready, daily stop
        self.banner = Card()
        bh = QHBoxLayout()
        self.status = lbl("Starting the 5M engine…", css=f"color:{DIM};", wrap=True)
        bh.addWidget(self.status, 1)
        self.b_start, self.b_ready = QPushButton("Start 5M"), QPushButton("Update 5M")
        self.b_start.clicked.connect(self.start_engine)
        self.b_ready.clicked.connect(self.update_engine)
        self.b_ready.hide()
        for b in (self.b_start, self.b_ready):
            b.setObjectName("solid")
            bh.addWidget(b)
        self.banner.lay.addLayout(bh)
        left.addWidget(self.banner)

        self.t_spot, self.t_ptb, self.t_dist = StatBox("BTC price"), StatBox("Price to beat"), StatBox("Distance")
        self.t_sig = cushion_box()
        self.t_avg = avg_box()
        self.hero = hero_card((self.t_spot, self.t_avg, self.t_ptb, self.t_dist, self.t_sig))
        left.addWidget(self.hero)

        self.s_up, self.s_down = SideCard("UP"), SideCard("DOWN")
        bc = sides_card(self.s_up, self.s_down)
        left.addWidget(bc)

        cc = Card()
        self.chart = PriceChart()
        cc.lay.addWidget(self.chart)
        left.addWidget(cc, 1)

        self.stake = StakeBox(win, "PAPER5_STAKE")
        pc, more = paper_card(self, self.stake, self.reset_paper, "Paper trading")
        self.b_live = QPushButton("TURN ON")
        self.b_live.setObjectName("solid")
        self.b_live.clicked.connect(self.toggle_live)
        self.live_row.addWidget(self.b_live)
        right.addWidget(pc)
        self.cmp = CompareCard()
        right.addWidget(self.cmp)
        kc = Card("Recent calls")
        self.tbl = calls_table()
        kc.lay.addWidget(self.tbl)
        right.addWidget(kc, 1)

        # ---- details column
        self.log = log_box()                      # shown in Settings -> App -> Activity log
        self.detail_widgets = [self.t_sig, self.hero.gates, self.s_up.more, self.s_down.more, *more]

    def set_details(self, on):
        self.details = on
        for w in self.detail_widgets:
            w.setVisible(on)
        simple_columns(self.tbl, on)

    def toggle_live(self):
        """Switch the 5-minute bot between calls only and real orders."""
        f, st = self.win.five, self.win.settings
        say = lambda msg: QMessageBox.information(self, APP_NAME, msg)
        if not f.ok:
            return say("The 5-minute bot isn't running, so live trading can't be changed right now.")
        if self.win.live5():
            return say(f.ask("/api/mode", {"mode": "CALL_ONLY"}).get("msg") or "Done.")
        if f.version() < 4:
            return say("Update the 5-minute bot first: Settings → 5M → Check for 5M update. "
                       "The older version works from prices that can be 30 seconds old.")
        if not eng.PM_AUTHED:
            return say("No Polymarket API key was found (PM_US_KEY and PM_US_SECRET), so live trading can't be turned on.")
        stake, loss = float(st.get("PAPER5_STAKE") or 10), float(st.get("LIVE5_DAILY_LOSS") or 10)
        box = QMessageBox(QMessageBox.Icon.Warning, APP_NAME,
                          "Turn on LIVE trading for the 5-minute bot?\n\n"
                          f"It will place real orders on Polymarket US: up to ${stake:,.2f} on every call, bought at "
                          f"the call price or up to {st.get('LIVE5_SLIP', 3)}¢ more, else skipped, and held to the end.\n\n"
                          f"It stops for the day once real losses reach ${loss:,.2f}. One trade can lose more than that "
                          "if the amount is bigger. This is separate from the 15-minute bot's stop.\n\n"
                          "Past results don't show how it will do. $1 per trade is the safest way to start.",
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, self)
        box.setDefaultButton(QMessageBox.StandardButton.Cancel)
        box.button(QMessageBox.StandardButton.Yes).setText(f"Turn on, ${stake:,.0f} per trade")
        if box.exec() != QMessageBox.StandardButton.Yes:
            return
        r = f.ask("/api/stake", {"stake": stake, "daily_loss": loss, "slip": float(st.get("LIVE5_SLIP", 3)) / 100})      # the amount first, then live
        if r.get("ok"):
            r = f.ask("/api/mode", {"mode": "LIVE_TRADE", "confirm": "LIVE"})
        say("Live trading is on for the 5-minute bot. It restarts now and is ready in a few seconds. "
            "Keep this app open: it sends the bot its live prices." if r.get("ok")
            else f"Live trading was not turned on. {r.get('msg') or ''}")

    def reset_paper(self):
        if QMessageBox.question(self, APP_NAME, "Reset 5M paper trading to the starting balance and count only "
                                "5M calls from now on?\n(The 5M call log is kept.)") != QMessageBox.StandardButton.Yes:
            return
        self.win.settings["PAPER5_START"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        write_settings(self.win.settings)

    def refresh_paper(self, s, calls, window_slug, sides):
        st = self.win.settings
        open_call, bid = None, None
        if calls and calls[0].get("slug") == window_slug and calls[0].get("status") == "called":
            open_call = calls[0]
            bid = (sides.get(open_call.get("side")) or {}).get("bid")
        r = paper5_results(self.win.five.settles(), st, open_call, bid)
        self.last = r
        show_live(self, live_results(5, self.win.five.settles(), st, self.win.live5(), self.win.live5_checks(), self.win.tape5))
        self.b_live.setText("TURN OFF" if self.win.live5() else "TURN ON")
        self.b_live.setEnabled(self.win.five.ok)
        if self.win.live5() and not s.get("feed"):
            self.l_note.setText("Live trading is on, but there are no live prices right now, so no orders are placed.")
        self.win.sync_5m_amount()
        money = lambda x: f"{'+' if x >= 0 else '-'}${abs(x):,.2f}"
        self.p_bal.set(f"${r['balance']:,.2f}", None, 26)
        self.p_pnl.set(money(r["pnl"]), UP if r["pnl"] >= 0 else DOWN, 18)
        self.p_roi.set(f"{r['roi']:+.1%}", UP if r["roi"] >= 0 else DOWN, 14)
        self.p_n.set(f"{r['wins']} / {r['losses']}", None, 18)
        aw, al = r["avg_win"], r["avg_loss"]
        self.p_avg.set(f"{money(aw) if aw is not None else '--'} / {money(al) if al is not None else '--'}", None, 14)
        self.p_dd.set(f"-${r['max_dd']:,.2f}" if r["max_dd"] else "$0.00", DOWN if r["max_dd"] else None, 14)
        self.p_spark.set(r["equity"])
        since = st.get("PAPER5_START")
        self.stake.sync()
        self.p_cfg.setText("all calls · hold"
                           + (f" · since {since[5:16].replace('T', ' ')}" if since else ""))
        o = r["open"]
        if o:
            col = UP if o["unreal"] >= 0 else DOWN
            self.p_open.setText(
                f"<b>Open:</b> <span style='color:{UP if o['dir'] == 'UP' else DOWN};font-weight:700'>{o['dir']}</span> "
                f"at ${o['ask']:.2f} · now "
                f"<span style='color:{col}'>{money(o['unreal'])}</span> · {money(o['if_win'])} if it wins")
        elif r["stopped"]:
            self.p_open.setText(STOPPED)
        elif not r["trades"]:
            self.p_open.setText(f"<span style='color:{DIM}'>Each call buys ${float(st.get('PAPER5_STAKE') or 0):,.0f} "
                                "at the ask plus fee. Change it in Settings → 5M.</span>")
        else:
            last = r["trades"][-1] if r["trades"] else None
            self.p_open.setText(f"<span style='color:{DIM}'>Last: {last['dir']} {money(last['pnl'])}</span>" if last
                                else "")

    def toast(self, msg):
        self.last_toast = msg
        self.log.appendHtml(f"<span style='color:{LIVE}'>» {msg}</span>")

    def start_engine(self):
        self.toast(self.win.five.launch())

    def update_engine(self):
        st = self.win.five.state or {}
        if not (st.get("update") or {}).get("ready"):
            self.toast(self.win.five.post("/api/check"))
            return
        if st.get("open_trade"):
            self.toast("A 5M trade is open - update after it closes.")
            return
        self.toast(self.win.five.post("/api/update"))

    # ---- refresh (called by the main window every 0.5s) ----
    def refresh(self):
        f = self.win.five
        s = f.state or {}
        live = s.get("live") or {}
        if not f.ok:
            age = time.time() - f.last_ok if f.last_ok else None
            if not f.installed():
                msg = f"5M Poly AI not found in {f.folder}. Set its folder in Settings → 5M."
            elif age is None:
                msg = "5M engine not running. It starts automatically, or press Start 5M."
            else:
                msg = f"Lost contact with the 5M engine {int(age)}s ago - it may be restarting."
            self.status.setText(f"<span style='color:{WARN}'>&#9679;</span> {msg}")
            self.b_start.show()
            self.b_ready.hide()
            self.banner.show()
            show_call(self.hero, "Starting" if age is None and time.time() - self.win.started_at < 60 else "Offline", DIM, "")
            return
        ready = (s.get("update") or {}).get("ready")
        self.b_start.hide()
        self.b_ready.setVisible(bool(ready))
        self.b_ready.setText(f"Update 5M to {ready}")
        self.status.setText(f"<span style='color:{DOWN}'>&#9679;</span> The 5M bot hit its daily loss stop." if s.get("breaker")
                            else f"5M update {ready} is ready"
                            + (". It installs by itself between calls." if self.win.settings.get("AUTO_INSTALL_UPDATES") else "."))
        self.banner.setVisible(bool(ready or s.get("breaker")))

        cfg, w, m = s.get("settings") or {}, live.get("window") or {}, live.get("model") or {}
        emax, emin = int(cfg.get("TAU_MAX", 150)), int(cfg.get("TAU_MIN", 20))
        left = max(0.0, (w.get("end") or 0) - (time.time() + (s.get("clock_offset") or 0.0)))
        if w.get("end"):
            show_time(self.hero, left, w["start"], w["end"], emax, emin)

        # the call, in the same words as the 15-minute tab
        calls = s.get("calls") or []
        head, col, sub, extra, gates = five_headline(s, left, self.details)
        show_call(self.hero, head, col, sub, advice(extra))
        self.hero.gates.set(gates)

        # odds, prices, chart
        set_odds(self.hero, m.get("p_up"))
        spot, ptb = live.get("spot"), w.get("ptb")
        est = ptb and w.get("ptb_source") not in ("official", "")
        self.t_spot.set(fmt(spot, "{:,.2f}", "--"))
        self.t_ptb.set(fmt(ptb, "{:,.2f}", "--") + ("  est." if est else ""), WARN if est else None)
        show_avg(self.t_avg, ptb)
        self.hero.market.refresh((eng.SNAPSHOT or {}).get("volatility"))
        d = (spot - ptb) if spot and ptb else None
        self.t_dist.set(fmt(d, "{:+,.2f}", "--"), (UP if d >= 0 else DOWN) if d is not None else None)
        self.t_sig.set(cushion(m.get("z")))
        t0 = (w.get("start") or 0) - 120
        self.chart.update_snap({"series": [q for q in list(f.prices) if q[0] >= t0], "w_start": w.get("start"),
                                "w_end": w.get("end"), "strike": ptb, "eval_max": emax, "eval_min": max(60, emin)})
        sides = live.get("sides") or {}
        for box, x in ((self.s_up, sides.get("UP") or {}), (self.s_down, sides.get("DOWN") or {})):
            box.set(x.get("ask"), x.get("bid"), x.get("p"), x.get("fee"))
        self.cmp.show_result(s.get("compare"))
        self.fill_log(s.get("events") or [])
        try:
            self.refresh_paper(s, calls, w.get("slug"), sides)
        except Exception as exc:  # noqa: BLE001
            log_error(f"5M paper: {exc}")
        self.fill_calls(f.recent_calls())          # after the paper balance, whose profits it lists

    def fill_calls(self, calls):
        paper, real = paper_profits(getattr(self, "last", None)), real_profits(5, self.win.five.settles())
        sig = tuple((c.get("id"), c.get("status"), paper.get(c.get("id")), real.get(c.get("id"))) for c in calls)
        if sig == self.calls_sig:
            return
        self.calls_sig = sig
        self.tbl.clearSpans()
        self.tbl.setRowCount(len(calls))
        self.tbl.setColumnHidden(8, not any(c.get("id") in real for c in calls))
        for i, c in enumerate(calls):
            res = c.get("status") or ""
            vals = [datetime.fromtimestamp(c.get("t", 0)).strftime("%I:%M %p").lstrip("0"), c.get("side", ""),
                    fmt(c.get("entry"), "${:.2f}", "--"), fmt(c.get("p"), "{:.0%}", "--"),
                    signed_cents(c.get("edge")), eng.clock(c.get("tau") or 0),
                    "Open" if res == "called" else res]
            for j, val in enumerate(vals):
                self.tbl.removeCellWidget(i, j)
                if j == 1:
                    self.tbl.setItem(i, j, QTableWidgetItem(""))
                    self.tbl.setCellWidget(i, j, pill(str(val), UP if c.get("side") == "UP" else DOWN))
                elif j == 6:
                    self.tbl.setItem(i, j, QTableWidgetItem(""))
                    win_ = res.startswith("WIN")
                    loss_ = res.startswith("LOSS")
                    rc = UP if win_ else (DOWN if loss_ else (DIM if res == "No result" else LIVE))
                    self.tbl.setCellWidget(i, j, pill(nice(val), rc))
                else:
                    self.tbl.setItem(i, j, QTableWidgetItem(str(val)))
            fill_profit(self.tbl, i, c.get("id"), res != "called", paper, real)

        if not calls:
            empty_calls(self.tbl)

    def fill_log(self, events):
        import html as _html
        cmap = {"call": LIVE, "win": UP, "loss": DOWN, "warn": WARN, "error": DOWN, "live": ACCENT}
        for e in events:
            t = e.get("t") or 0
            if t <= self.events_seen:
                continue
            self.events_seen = t
            col = cmap.get(e.get("kind"), TEXT)
            self.log.appendHtml(f"<span style='color:#566170'>{datetime.fromtimestamp(t).strftime('%H:%M:%S')}</span> "
                                f"<span style='color:{col}'>{_html.escape(e.get('text', ''))}</span>")


# =============================================================================
#  SETTINGS
# =============================================================================
SPEC = {
    "Strategy": [
        ("MIN_P_WIN", "Minimum model win probability", "float", (0.5, 0.99, 0.01, 2)),
        ("MIN_CUSHION_OFFICIAL", "Min $ distance from strike (official strike)", "float", (0, 1000, 5, 0)),
        ("MIN_CUSHION_ESTIMATED", "Min $ distance from strike (estimated strike)", "float", (0, 1000, 5, 0)),
        ("MAX_SIGMA_1M_BPS", "Skip if 1-min volatility above (bps)", "float", (1, 100, 0.5, 1)),
        ("MAX_STRIKE_CROSSES_5M", "Skip if price crossed strike more than (times / 5 min)", "int", (0, 50)),
        ("MIN_SIGNALS", "Signals that must agree (of 4)", "int", (1, 4)),
        ("MIN_NET_EDGE", "Edge needed for STRONG BUY (after fees)", "float", (0, 0.5, 0.01, 2)),
        ("MAX_ENTRY_PRICE", "Highest price to pay for a call ($)", "float", (0.05, 0.99, 0.01, 2)),
        ("EVAL_MAX_SEC_LEFT", "Start calling at (seconds left)", "int", (66, 840)),
        ("EVAL_MIN_SEC_LEFT", "Stop calling at (seconds left)", "int", (60, 600)),
        ("Z_MODEL", "Probability model", "choice", ["spec", "averaged"]),
    ],
    "Trading": [
        ("DRY_RUN", "Dry run - signals only, never trade", "bool", None),
        ("LIVE_EXECUTION", "Live execution - place real orders", "bool", None),
        ("MAX_DAILY_LOSS", "Daily loss stop, paper and live ($)", "float", (1, 100_000, 5, 2)),
        ("LONG_IS_UP", "Yes (long) contract = Up", "bool", None),
    ],
    "Alerts": [
        ("NTFY_ENABLED", "Send push notifications to my phone (ntfy)", "bool", None),
        ("NTFY_TOPIC", "ntfy topic", "str", None),
        ("NTFY_SERVER", "ntfy server", "str", None),
        ("ALERT_HEADSUP", "Heads-up alert when a call is likely soon", "bool", None),
        ("HEADS_UP_MIN_P", "Heads-up when model win chance reaches", "float", (0.55, 0.95, 0.01, 2)),
        ("HEADS_UP_LEAD_SEC", "Start heads-up watching (seconds before call window)", "int", (0, 600)),
        ("ALERT_STRONG", "Alert on STRONG BUY calls", "bool", None),
        ("ALERT_PRICED_IN", "Alert on priced-in (maker only) calls", "bool", None),
        ("ALERT_EXIT", "Alert when it's better to sell early", "bool", None),
        ("ALERT_RESULTS", "Alert with each call's result", "bool", None),
        ("SOUND", "Play a sound on alerts", "bool", None),
        ("SOUND_VOLUME", "Sound volume (%)", "int", (0, 100)),
    ],
    "Paper": [
        ("PAPER_BANKROLL", "Starting balance ($)", "float", (1, 1_000_000, 50, 2)),
        ("PAPER_STAKE", "Amount per call, paper and live ($, includes fee)", "float", (1, 100_000, 5, 2)),
        ("PAPER_TAKE", "Which calls to take", "choice", ["all calls", "STRONG only"]),
        ("PAPER_EXITS", "How to exit", "choice", ["hold to settlement", "follow EXIT EARLY advice"]),
    ],
    "Phone": [
        ("PHONE_ENABLED", "Phone dashboard (view-only page served from this PC)", "bool", None),
        ("PHONE_PORT", "Port", "int", (1024, 65535)),
    ],
    "5M": [
        ("FIVE_M_ENABLED", "Show the 5-minute market in this app", "bool", None),
        ("FIVE_M_AUTOSTART", "Start the 5M engine automatically if it isn't running", "bool", None),
        ("ALERT_5M", f"Alert on 5M calls (sound, {'Mac' if IS_MAC else 'Windows'}, phone)", "bool", None),
        ("PAPER5_BANKROLL", "5M paper: starting balance ($)", "float", (1, 1_000_000, 50, 2)),
        ("PAPER5_STAKE", "5M amount per call, paper and live ($, includes fee)", "float", (1, 100_000, 5, 2)),
        ("LIVE5_DAILY_LOSS", "5M daily loss stop, paper and live ($)", "float", (1, 100_000, 5, 2)),
        ("LIVE5_SLIP", "5M live: may pay up to this much over the call price (cents)", "int", (0, 5)),
    ],
    "App": [
        ("CHECK_UPDATES", "Check GitHub for updates", "bool", None),
        ("AUTO_INSTALL_UPDATES", "Install app and 5M updates automatically (between calls)", "bool", None),
        ("UPDATE_REPO", "Update source (owner/repo; blank = built-in)", "str", None),
        ("KEEP_IN_TRAY", f"Keep running in the {'menu bar' if IS_MAC else 'system tray'} when closed", "bool", None),
        ("RESEARCH_LOG", "Save research data so the strategy can be improved (recommended)", "bool", None),
    ],
}


class SettingsDialog(QDialog):
    def __init__(self, parent, settings: dict):
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} - Settings")
        self.setMinimumWidth(600)
        self.settings = dict(settings)
        self.widgets = {}
        lay = QVBoxLayout(self)
        tabs = self.tabs = QTabWidget()
        for tab, rows in SPEC.items():
            w = QWidget()
            form = QFormLayout(w)
            form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
            for key, label, kind, extra in rows:
                val = self.settings.get(key)
                if kind == "bool":
                    ed = QCheckBox()
                    ed.setChecked(bool(val))
                elif kind == "int":
                    ed = QSpinBox()
                    ed.setRange(*extra)
                    ed.setValue(int(val or 0))
                elif kind == "float":
                    ed = QDoubleSpinBox()
                    ed.setRange(extra[0], extra[1])
                    ed.setSingleStep(extra[2])
                    ed.setDecimals(extra[3])
                    ed.setValue(float(val or 0))
                elif kind == "choice":
                    ed = QComboBox()
                    ed.addItems(extra)
                    ed.setCurrentText(str(val))
                else:
                    ed = QLineEdit(str(val or ""))
                self.widgets[key] = (kind, ed)
                form.addRow(label, ed)
            if tab == "Trading":
                note = QLabel(f"API key (PM_US_KEY + PM_US_SECRET {'in the Mac Keychain, see the README' if IS_MAC else 'Windows environment variables'}, "
                              "from polymarket.us/developer) gives an instant live order book. "
                              f"Key found: {'YES' if eng.PM_AUTHED else 'no'}. Keys are never stored "
                              "in settings. Trading still needs 'Dry run' off AND 'Live execution' on. "
                              "Live trades copy paper: same calls and amount (Paper tab), bought at the "
                              "call price or skipped, held to the end.")
                note.setWordWrap(True)
                note.setObjectName("dim")
                form.addRow(note)
            if tab == "Alerts":
                note = QLabel("<b>Phone setup:</b> install the free <b>ntfy</b> app, tap +, enter the "
                              "topic above, Subscribe. Then tick the box and press Send test.")
                note.setWordWrap(True)
                note.setMinimumHeight(44)
                form.addRow(note)
                row = QHBoxLayout()
                for text, name in (("Heads-up", "headsup"), ("Up", "up"), ("Down", "down"), ("Win", "win"),
                                   ("Loss", "loss"), ("Exit", "exit")):
                    b = QPushButton(text)
                    b.setMinimumHeight(34)
                    b.clicked.connect(lambda _=False, n=name: sounds.play(n))
                    row.addWidget(b)
                form.addRow(lbl("Hear each sound (at the saved volume):", "dim"))
                form.addRow(row)
                test = QPushButton("Send test notification")
                test.clicked.connect(self.send_test)
                form.addRow(test)
            if tab == "Phone":
                links = self.parent().phone_links() if self.parent() else []
                self.add_phone_code(form, links)
                txt = ("<br>".join(f"<b>{n}:</b> <a style='color:{LIVE}' href='{u}'>{u}</a>" for n, u in links)
                       or "No network address found.")
                ll = QLabel(txt)
                ll.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
                ll.setOpenExternalLinks(True)
                ll.setWordWrap(True)
                form.addRow(ll)
                how = QLabel("<b>From work (anywhere):</b> install free <b>Tailscale</b> on this computer and your phone "
                             "and sign in to the same account on both. Then use the Tailscale code or link.<br>"
                             "Keep the code and link private: anyone who has them and can reach this computer can see the page. "
                             + ("If your Mac asks to allow incoming connections, choose <b>Allow</b>." if IS_MAC else
                                "If Windows asks to allow network access, choose <b>Private networks</b>."))
                how.setWordWrap(True)
                how.setObjectName("dim")
                form.addRow(how)
                send = QPushButton("Send link to my phone (ntfy)")
                send.clicked.connect(self.send_phone_link)
                form.addRow(send)
                copyb = QPushButton("Copy link")
                copyb.clicked.connect(lambda: QApplication.clipboard().setText(self.qr_pick.currentData()) if links else None)
                form.addRow(copyb)
            if tab == "5M" and self.parent():
                panel = self.parent().five_panel
                row = QHBoxLayout()
                for text, fn in (("Check for 5M update", panel.update_engine),
                                 ("Restart 5M", lambda: panel.toast(panel.win.five.post("/api/restart"))),
                                 ("Full 5M dashboard", lambda: QDesktopServices.openUrl(QUrl(panel.win.five.base())))):
                    b = QPushButton(text)
                    b.clicked.connect(lambda _=False, f=fn: self.run_5m(panel, f))
                    row.addWidget(b)
                form.addRow(row)
                lv = QPushButton("Turn live trading off" if self.parent().live5() else "Turn live trading on")
                lv.clicked.connect(lambda: (self.reject(), QTimer.singleShot(0, panel.toggle_live)))
                form.addRow("Live trading (real money)", lv)
                self.note5 = lbl("", "dim", wrap=True)
                form.addRow(self.note5)
            if tab == "App":
                info = QLabel(f"Version {APP_VERSION} (engine {eng.BOT_VERSION})<br>"
                              f"Data folder: {DATA_DIR}")
                info.setObjectName("dim")
                info.setWordWrap(True)
                form.addRow(info)
                logb = QPushButton("Activity log")
                logb.clicked.connect(self.show_log)
                form.addRow(logb)
                openf = QPushButton("Open data folder")
                openf.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(DATA_DIR))))
                form.addRow(openf)
                rdir = Path(eng.RESEARCH_DIR)
                size = sum(f.stat().st_size for f in rdir.glob("*.csv")) if rdir.exists() else 0
                nround = 0
                for f in rdir.glob("accuracy.csv") if rdir.exists() else []:
                    try:
                        nround = max(0, sum(1 for _ in open(f, encoding="utf-8")) - 1)
                    except OSError:
                        pass
                rinfo = QLabel(f"Research data: {nround} rounds recorded, {size/1e6:.1f} MB")
                rinfo.setObjectName("dim")
                form.addRow(rinfo)
                openr = QPushButton("Open research folder")
                openr.clicked.connect(lambda: (rdir.mkdir(parents=True, exist_ok=True),
                                               QDesktopServices.openUrl(QUrl.fromLocalFile(str(rdir)))))
                form.addRow(openr)
            tabs.addTab(w, tab)
        lay.addWidget(tabs)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept_if_valid)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def show_log(self):
        win = self.parent()
        if win:
            win.log_dialog.exec()

    def run_5m(self, panel, action):
        panel.last_toast = ""
        action()
        self.note5.setText(panel.last_toast)

    def values(self) -> dict:
        out = {}
        for key, (kind, ed) in self.widgets.items():
            if kind == "bool":
                out[key] = ed.isChecked()
            elif kind == "int":
                out[key] = int(ed.value())
            elif kind == "float":
                out[key] = float(ed.value())
            elif kind == "choice":
                out[key] = ed.currentText()
            else:
                out[key] = ed.text().strip()
        return out

    def showEvent(self, e):
        """Tall enough for the longest tab: wrapped text and the QR code would overlap otherwise."""
        super().showEvent(e)
        pages = [self.tabs.widget(i) for i in range(self.tabs.count())]
        width = self.tabs.width() - 4
        need = max(p.layout().totalHeightForWidth(width) if p.layout().hasHeightForWidth() else p.sizeHint().height()
                   for p in pages)
        extra = self.height() - self.tabs.currentWidget().height()
        room = self.screen().availableGeometry().height() - 40
        self.setMinimumHeight(min(need + extra, room))

    def add_phone_code(self, form, links):
        """The QR code to point the phone's camera at, with a choice when there is more than one link."""
        self.qr_pick, self.qr, self.qr_note = QComboBox(), QLabel(), lbl("", wrap=True)
        for name, url in links:
            self.qr_pick.addItem(name, url)
        self.qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_note.setAlignment(Qt.AlignmentFlag.AlignCenter)

        def show():
            url = self.qr_pick.currentData()
            on = bool(url and self.parent() and self.parent().phone)
            self.qr.setVisible(on)
            if not on:
                self.qr_note.setText("No network address found. Connect this computer to your network, then open Settings again." if not url
                                     else "Turn on the phone dashboard above and save. Then open Settings again for the code.")
                return
            pm = qr_pixmap(url, 5 if QApplication.primaryScreen().availableGeometry().height() > 760 else 4)
            self.qr.setPixmap(pm)
            self.qr.setMinimumSize(pm.size())                # never cut off: a clipped code can't be read
            self.qr_note.setText("<b>Point your phone's camera at the code and tap the link.</b><br>" +
                                 ("Your phone needs Tailscale on, signed in to the same account as this computer."
                                  if "Tailscale" in self.qr_pick.currentText() else
                                  "Your phone must be on the same Wi-Fi as this computer."))
        self.qr_pick.currentIndexChanged.connect(lambda _: show())
        self.qr_pick.setMinimumWidth(180)
        if len(links) > 1:
            form.addRow("Connect by", self.qr_pick)
        form.addRow(self.qr)
        form.addRow(self.qr_note)
        show()

    def send_phone_link(self):
        v = self.values()
        links = self.parent().phone_links() if self.parent() else []
        if not links:
            QMessageBox.warning(self, "Phone", "No network address found for this PC.")
            return
        body = "\n".join(f"{n}: {u}" for n, u in links)
        ok, msg = send_push(v["NTFY_SERVER"], v["NTFY_TOPIC"], f"{APP_NAME} - phone dashboard link",
                            body, "iphone", "default", blocking=True, click=links[0][1])
        (QMessageBox.information if ok else QMessageBox.warning)(
            self, "Phone", f"Sent to ntfy topic '{v['NTFY_TOPIC']}'. Tap it on your phone." if ok
            else f"Could not send: {msg}")

    def send_test(self):
        v = self.values()
        ok, msg = send_push(v["NTFY_SERVER"], v["NTFY_TOPIC"], f"{APP_NAME} test",
                            "Alerts are working.", blocking=True)
        (QMessageBox.information if ok else QMessageBox.warning)(
            self, "ntfy", f"Test sent to '{v['NTFY_TOPIC']}'." if ok else f"Could not send: {msg}")

    def accept_if_valid(self):
        v = self.values()
        problems = []
        if v["EVAL_MIN_SEC_LEFT"] >= v["EVAL_MAX_SEC_LEFT"]:
            problems.append("'Start calling at' must be more seconds than 'Stop calling at'.")
        if v["UPDATE_REPO"] and not upd.valid_repo(v["UPDATE_REPO"]):
            problems.append("Update source must look like owner/repo.")
        if not v["NTFY_SERVER"].startswith("https://"):
            problems.append("ntfy server must start with https://")
        live = not v["DRY_RUN"] and v["LIVE_EXECUTION"]
        if live and str(v["PAPER_EXITS"]).startswith("follow"):
            problems.append("Live trading holds every trade to the end. Set Paper > How to exit to 'hold to settlement' "
                            "so live and paper match.")
        if problems:
            QMessageBox.warning(self, APP_NAME, "\n".join(problems))
            return
        was_live = not self.settings.get("DRY_RUN") and self.settings.get("LIVE_EXECUTION")
        going_live = live and not was_live
        changed = lambda *ks: any(v[k] != self.settings.get(k) for k in ks)
        if live and was_live and changed("PAPER_STAKE", "PAPER_TAKE", "MAX_DAILY_LOSS"):
            if not real_money_ok(self, v["PAPER_STAKE"], v["MAX_DAILY_LOSS"]):
                return
        self.confirm5 = False
        if self.parent() and self.parent().live5() and changed("PAPER5_STAKE", "LIVE5_DAILY_LOSS", "LIVE5_SLIP"):
            if not real_money_ok(self, v["PAPER5_STAKE"], v["LIVE5_DAILY_LOSS"], "5-minute"):
                return
            self.confirm5 = True
        if going_live:
            msg = (f"Turn on LIVE trading?\n\nThe app will place real orders on Polymarket US: "
                   f"up to ${v['PAPER_STAKE']:,.2f} per trade, on {v['PAPER_TAKE']}, one per round. It stops "
                   f"for the day once real losses reach ${v['MAX_DAILY_LOSS']:,.2f}, so one trade can lose more "
                   "than that if the amount is bigger.\n\nNo real order has been tested yet. Starting with $1 per "
                   "trade is the safest way to check it.")
            if not eng.PM_AUTHED:
                msg += ("\n\nNo API keys were found (PM_US_KEY / PM_US_SECRET), so no orders "
                        "will be sent until you add them and restart the app.")
            if QMessageBox.question(self, APP_NAME, msg) != QMessageBox.StandardButton.Yes:
                return
        self.settings.update(v)
        self.accept()


class HistoryDialog(QDialog):
    COLS = ["timestamp", "decision", "direction", "strike", "spot_at_call", "seconds_left",
            "model_prob", "ask_price", "net_edge", "actual_outcome", "result", "paper_pnl", "skip_reason"]
    COLS5 = {"timestamp": "ts_utc", "direction": "side", "model_prob": "p_model", "ask_price": "entry_ask",
             "actual_outcome": "outcome", "result": "win", "paper_pnl": "pnl"}

    def __init__(self, parent, five=None):
        super().__init__(parent)
        self.five = five                          # the 5M connection, when opened from the 5-minute tab
        if five:
            self.COLS = [c for c in self.COLS if c in self.COLS5]
        self.setWindowTitle(f"{APP_NAME} - {'5' if five else '15'}-minute history")
        self.resize(1100, 560)
        lay = QVBoxLayout(self)
        self.only_calls = QCheckBox("Show calls only")
        self.only_calls.setChecked(True)
        self.only_calls.toggled.connect(self.fill)
        self.only_calls.setVisible(not five)      # the 5M log lists settled calls only
        top = QHBoxLayout()
        top.addWidget(self.only_calls)
        top.addStretch()
        openb = QPushButton("Open CSV")
        openb.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(
            os.path.join(five.folder, "calls_5m.csv") if five else eng.CSV_PATH)))
        top.addWidget(openb)
        lay.addLayout(top)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(["profit" if c == "paper_pnl" else c.replace("_", " ") for c in self.COLS])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.table)
        self.fill()

    def fill(self):
        hist = list(eng.HISTORY)
        st = self.parent().settings
        paper = paper_profits(paper5_results(self.five.settles(), st) if self.five else paper_results(hist, st))
        if self.five:
            hist = [{**{k: q.get(v, "") for k, v in self.COLS5.items()},
                     "result": "WIN" if str(q.get("win")) == "1" else "LOSS", "id": q.get("call_id")} for q in self.five.settles()[-500:]]
        rows = [r for r in reversed(hist)
                if not self.only_calls.isChecked() or r.get("direction")]
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for j, c in enumerate(self.COLS):
                it = QTableWidgetItem(str(r.get(c, "")))
                if c == "paper_pnl":
                    v = paper.get(r.get("id") or r.get("timestamp"))
                    it = QTableWidgetItem(signed_money(v) if r.get("direction") else "")
                    it.setForeground(QBrush(QColor(DIM if v is None else MINT if v >= 0 else PINK)))
                if c == "result":
                    if r.get(c) == "WIN":
                        it.setForeground(QBrush(QColor(MINT)))
                    elif r.get(c) == "LOSS":
                        it.setForeground(QBrush(QColor(PINK)))
                self.table.setItem(i, j, it)


# =============================================================================
#  AUTO-UPDATE (same flow as Stock Scanner)
# =============================================================================
class UpdateManager(QObject):
    checked = Signal(object, str, bool)
    progress = Signal(int)
    downloaded = Signal(object, str)
    failed = Signal(str)

    def check(self, repo: str, manual: bool):
        def go():
            try:
                self.checked.emit(upd.check_latest(repo, APP_VERSION), "", manual)
            except Exception as exc:  # noqa: BLE001
                self.checked.emit(None, str(exc), manual)
        threading.Thread(target=go, daemon=True).start()

    def download(self, info):
        def go():
            try:
                path = upd.download(info, upd.staging_dir(), APP_VERSION, self.progress.emit)
                if upd.is_frozen():
                    try:
                        upd.self_test(path)
                    except upd.UpdateError:
                        upd.discard(path)
                        raise
                self.downloaded.emit(info, str(path))
            except Exception as exc:  # noqa: BLE001
                self.failed.emit(str(exc))
        threading.Thread(target=go, daemon=True).start()


class AlertBridge(QObject):
    """Engine thread -> GUI thread."""
    alert = Signal(str, str, str)


# =============================================================================
#  MAIN WINDOW
# =============================================================================
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = read_settings()
        self.setWindowTitle(f"{APP_NAME}  v{APP_VERSION}")
        self.setWindowIcon(make_icon())
        self.resize(1180, 860)
        self.quitting = False
        self.started_at = time.time()
        self.events_seen = ""
        self.update_info = None
        self.update_path = None
        self.downloading = False
        self.install_when_ready = False
        self.install_soon = False
        self.toast = None
        sounds.setup(str(DATA_DIR), self.settings.get("SOUND_VOLUME", 70))

        root = Wood()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- header (5M style)
        hdr = QFrame()
        hdr.setFixedHeight(Wood.RAIL)
        hdr.setObjectName("header")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(20, 6, 20, 0)
        hl.setSpacing(6)
        hl.addWidget(lbl("IRONWOOD", "brand"))
        hl.addSpacing(14)
        self.tab_btns = []
        for i, name in enumerate(("15 min", "5 min")):
            b = QPushButton(name)
            b.setObjectName("tab")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=i: self.show_tab(k))
            hl.addWidget(b)
            self.tab_btns.append(b)
        hl.addSpacing(8)
        self.mode_lbl = lbl("CALL ONLY")
        hl.addWidget(self.mode_lbl)
        hl.addStretch()
        self.upd_lbl = lbl("", css="color:#dccfb8;font-size:9pt;")
        hl.addWidget(self.upd_lbl)
        self.update_btn = QPushButton("CHECK FOR UPDATE")
        self.update_btn.setObjectName("update")
        self.update_btn.clicked.connect(self.on_update_button)
        hl.addWidget(self.update_btn)
        self.mute_btn = QPushButton("MUTE")
        self.mute_btn.setCheckable(True)
        self.mute_btn.clicked.connect(self.on_mute)
        hl.addWidget(self.mute_btn)
        self.show_mute()
        self.details_btn = QPushButton("DETAILS")
        self.details_btn.setCheckable(True)
        self.details_btn.setToolTip("Show or hide the entry checks and extra numbers")
        self.details_btn.clicked.connect(self.on_details)
        hl.addWidget(self.details_btn)
        for text, fn in (("HISTORY", self.open_history), ("SETTINGS", self.open_settings)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            hl.addWidget(b)
        outer.addWidget(hdr)

        from PySide6.QtWidgets import QStackedWidget
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        page15 = QWidget()
        self.stack.addWidget(page15)
        left, right = two_columns(page15)

        # ---- the call
        self.box_spot, self.box_ptb, self.box_dist = StatBox("BTC price"), StatBox("Price to beat"), StatBox("Distance")
        self.box_sig = cushion_box()
        self.box_avg = avg_box()
        hero = hero_card((self.box_spot, self.box_avg, self.box_ptb, self.box_dist, self.box_sig))
        self.hero = hero
        self.count_lbl, self.round_lbl, self.call_big, self.call_sub, self.advisor_lbl = \
            hero.clock, hero.window, hero.verdict, hero.sub, hero.extra
        self.call_big.setText("STARTING")
        self.gates = hero.gates
        left.addWidget(hero)

        # ---- prices
        self.side_up, self.side_down = SideCard("UP"), SideCard("DOWN")
        bc = sides_card(self.side_up, self.side_down)
        left.addWidget(bc)

        # ---- chart
        cc = Card()
        self.chart = PriceChart()
        cc.lay.addWidget(self.chart)
        left.addWidget(cc, 1)

        # ---- paper trading, calls
        self.stake = StakeBox(self, "PAPER_STAKE")
        pc, more = paper_card(self, self.stake, self.reset_paper, "Paper trading")
        right.addWidget(pc)
        calls = Card("Recent calls")
        self.calls_tbl = calls_table()
        calls.lay.addWidget(self.calls_tbl)
        right.addWidget(calls, 1)
        self.calls_sig = None

        self.events = log_box()                   # shown in Settings -> App -> Activity log
        self.detail_widgets = [self.box_sig, self.gates, self.side_up.more, self.side_down.more, *more]

        # ---- 5M Poly AI tab
        if IS_MAC and self.settings.get("FIVE_M_DIR") and not os.path.isabs(self.settings["FIVE_M_DIR"]):
            self.settings["FIVE_M_DIR"] = ""      # a Windows path, from a copied settings.json
        self.five = five_m.FiveM("", on_call=self.on_5m_call, on_result=self.on_5m_result)
        self.mover = one_app.Mover(DATA_DIR)      # from "Polymarket 15M AI" to "Ironwood", once
        self.five.choose_folder(str(DATA_DIR), self.settings.get("FIVE_M_DIR") or "", wait=self.mover.needed)
        # 5M reads a cached order book (up to 30s old), so its own prices can't show what would fill.
        # Right away: the instant order book (live_now_5m.csv). Each evening: Polymarket's published trades.
        self.five.follow = live_check.Follow5M(str(DATA_DIR / "live_now_5m.csv"), eng.BOOK_5M)
        self.tape5 = tape_backtest.Backtest(str(DATA_DIR / "live_past_5m.csv"), self.five.call_list, lambda: ())
        self.five_panel = FiveMPanel(self)
        self.stack.addWidget(self.five_panel)
        self.five_autostarted = 0.0
        if self.settings.get("FIVE_M_ENABLED", True):
            self.five.start()
            self.tape5.start()
        self.log_dialog = LogDialog(self, (("15 min", self.events), ("5 min", self.five_panel.log)))
        self.show_tab(0)
        self.set_details(bool(self.settings.get("SHOW_DETAILS")))

        # ---- tray
        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(make_icon(), self)
            m = QMenu()
            a_show = QAction("Show", self)
            a_show.triggered.connect(self.show_normal)
            a_quit = QAction("Quit", self)
            a_quit.triggered.connect(self.quit_app)
            m.addAction(a_show)
            m.addAction(a_quit)
            self.tray.setContextMenu(m)
            self.tray.activated.connect(lambda r: self.show_normal()
                                        if r == QSystemTrayIcon.ActivationReason.Trigger else None)
            self.tray.setToolTip(APP_NAME)
            self.tray.show()

        # ---- engine + alerts
        self.bridge = AlertBridge()
        self.bridge.alert.connect(self.on_alert)
        self.phone_link_cache = ""
        eng.LISTENERS.append(self.push_now)                          # phone first, instantly
        eng.LISTENERS.append(lambda k, t, b: self.bridge.alert.emit(k, t, b))
        self.warm_timer = QTimer(self)                               # keep ntfy connection warm
        self.warm_timer.timeout.connect(lambda: warm_push(self.settings.get("NTFY_SERVER", "https://ntfy.sh"))
                                        if self.settings.get("NTFY_ENABLED") else None)
        self.warm_timer.start(40_000)
        QTimer.singleShot(3000, lambda: warm_push(self.settings.get("NTFY_SERVER", "https://ntfy.sh")))
        eng.run_in_background()

        # ---- updates
        self.updater = UpdateManager()
        self.updater.checked.connect(self.on_update_checked)
        self.updater.progress.connect(self.on_update_progress)
        self.updater.downloaded.connect(self.on_update_downloaded)
        self.updater.failed.connect(self.on_update_failed)
        upd.cleanup_old_versions()
        QTimer.singleShot(15_000, lambda: self.check_updates(False))
        self.update_timer = QTimer(self)
        self.update_timer.timeout.connect(lambda: self.check_updates(False))
        self.update_timer.start(UPDATE_CHECK_MINUTES * 60_000)
        if "--updated" in sys.argv:
            QTimer.singleShot(1500, lambda: self.events.appendPlainText(
                f"*** Updated to v{APP_VERSION} ***"))

        self.phone_cache = {}
        self.phone = None
        self.start_phone()
        self.refresh_link_cache()
        self.link_timer = QTimer(self)
        self.link_timer.timeout.connect(self.refresh_link_cache)
        self.link_timer.start(60_000)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(500)

    # ---------- simple / detailed view ----------
    def set_details(self, on):
        self.details = on
        self.details_btn.setChecked(on)
        for w in self.detail_widgets:
            w.setVisible(on)
        simple_columns(self.calls_tbl, on)
        self.five_panel.set_details(on)
        self.update_btn.setVisible(on or bool(self.update_info))

    def show_mute(self):
        on = bool(self.settings.get("MUTED"))
        self.mute_btn.setChecked(on)
        self.mute_btn.setText("MUTED" if on else "MUTE")
        self.mute_btn.setStyleSheet(f"color:{WARN};" if on else "")
        self.mute_btn.setToolTip("Sounds are off on this computer. Click to turn them back on." if on else
                                 "Turn off all sounds on this computer. Calls, trades and phone alerts keep going.")

    def on_mute(self, on):
        """Silence this computer until switched back, also through updates and restarts."""
        self.settings["MUTED"] = bool(on)
        self.show_mute()
        if on:
            sounds.stop()
        try:
            write_settings(self.settings)
        except OSError as e:
            log_error(f"mute save: {e}")

    def on_details(self, on):
        self.set_details(on)
        self.settings["SHOW_DETAILS"] = on
        try:
            write_settings(self.settings)
        except OSError as e:
            log_error(f"details save: {e}")

    # ---------- refresh ----------
    def refresh(self):
        now = time.time()
        self.refresh_events()
        try:
            self.five_tick()
            if self.stack.currentIndex() == 1:
                self.five_panel.refresh()
            fl = (self.five.state or {}).get("live") or {}
            fv, f5c = "offline" if not self.five.ok else "", DIM
            if self.five.ok and str(fl.get("verdict", "")).startswith("CALLED"):
                fv = "BUY " + fl["verdict"].split(" ")[-1]
                f5c = UP if fv.endswith("UP") else DOWN
            elif self.five.ok and str(fl.get("reason", "")).startswith("edge persisting"):
                fv, f5c = "HEADS-UP", LIVE
            s0 = eng.SNAPSHOT or {}
            v15 = (f"{'STRONG' if s0.get('call_kind') == 'STRONG' else 'LIKELY'} {s0['call_dir']}"
                   if s0.get("call_dir") else ("HEADS-UP" if s0.get("headsup") else ""))
            c15 = (UP if s0.get("call_dir") == "UP" else DOWN) if s0.get("call_dir") else (LIVE if v15 else ACCENT)
            self.style_tabs(v15, c15, fv, f5c)
        except Exception as exc:  # noqa: BLE001
            log_error(f"5M tab: {exc}")
        s = eng.SNAPSHOT
        live = bool(s.get("live")) if s else False
        live5 = self.five.ok and (self.five.state or {}).get("mode") == "LIVE_TRADE"
        any_live = live or live5
        if any_live:
            self.mode_lbl.setText("LIVE" if live and live5 else ("15 MIN LIVE" if live else "5 MIN LIVE"))
            self.mode_lbl.setStyleSheet(f"color:#fff;background:#a3232a;padding:3px 10px;{HEAD}font-size:18px;")
        else:
            self.mode_lbl.setText("CALL ONLY")
            self.mode_lbl.setStyleSheet(f"color:#dccfb8;{HEAD}font-size:17px;")
        self.mode_lbl.setVisible(any_live or self.details)
        t = lambda ts: datetime.fromtimestamp(ts).strftime("%I:%M %p").lstrip("0")
        if not s:
            w0, w1 = eng.window_bounds(now)
            sec_left = w1 - now
            self.count_lbl.setText(f"{int(sec_left)//60}:{int(sec_left)%60:02d}")
            self.round_lbl.setText(f"{t(w0)} – {t(w1)}")
            waited = int(now - self.started_at)
            self.call_big.setText("STARTING")
            self.call_sub.setText(f"Connecting to price feeds and Polymarket… ({waited}s)"
                                  + ("  Taking longer than usual: see Settings → App → Activity log." if waited > 20 else ""))
            return
        sec_left = max(0, s["w_end"] - now)
        emax, emin = s.get("eval_max", 240), s.get("eval_min", 65)
        show_time(self.hero, sec_left, s["w_start"], s["w_end"], emax, emin)

        # verdict
        cd, kind, call = s.get("call_dir"), s.get("call_kind"), s.get("call") or {}
        if cd:
            col = (UP if cd == "UP" else DOWN) if kind == "STRONG" else WARN
            head = f"{'STRONG BUY' if kind == 'STRONG' else 'LIKELY'} {cd}"
            sub = entry_line(call.get("ask_price"), call.get("model_prob"))
            if self.details:
                sub += call_details(call.get("net_edge"), call.get("seconds_left"))
            if kind != "STRONG":
                sub += "<br>Little value at this price. Only worth it if you can get in cheaper."
            extra = advice(s.get("advisor") or "")
        else:
            reason, extra = s.get("skip_reason") or "", ""
            col, head = DIM, ("NO CALL" if s.get("state") == "SKIP" else "WAITING")
            if reason == "OUTSIDE_TIMING_WINDOW" and sec_left > emax:
                head, sub = "WAITING", opens_at(emax, sec_left)
            elif reason == "OUTSIDE_TIMING_WINDOW":
                head, sub = "NO CALL", "Call window closed for this round"
            else:
                sub = plain_reason(reason)
            hu = s.get("headsup") or ""
            if hu:
                head, col, sub = f"HEADS-UP {hu.split()[0]}", LIVE, hu
        stale = now - (s.get("ts") or now)
        if stale > 10:
            sub = (f"<span style='color:{DOWN};font-weight:700'>Engine not responding "
                   f"(last update {int(stale)}s ago). See Settings → App → Activity log.</span><br>") + sub
        show_call(self.hero, head, col, sub, extra)
        self.gates.set(s.get("gates") or ["wait"] * 5)

        # probability bar + tiles
        z = s.get("z")
        p_up = eng.phi(z) if z is not None else None
        set_odds(self.hero, p_up)
        strike, spot = s.get("strike"), s.get("spot")
        self.box_spot.set(fmt(spot, "{:,.2f}", "--"))
        stype = s.get("strike_type") or ""
        self.box_ptb.set(fmt(strike, "{:,.2f}", "--") + ("" if stype == "OFFICIAL" or not strike else "  est."),
                         WARN if strike and stype != "OFFICIAL" else None)
        show_avg(self.box_avg, strike)
        self.hero.market.refresh(s.get("volatility"))
        dist = (spot - strike) if (spot and strike) else None
        self.box_dist.set(fmt(dist, "{:+,.2f}", "--"), (UP if dist >= 0 else DOWN) if dist is not None else None)
        self.box_sig.set(cushion(z))

        # sides
        bk = s.get("book") or {}
        bid, ask = bk.get("bid"), bk.get("ask")
        self.side_up.set(ask, bid, p_up)
        self.side_down.set(round(1 - bid, 4) if bid is not None else None,
                           round(1 - ask, 4) if ask is not None else None,
                           (1 - p_up) if p_up is not None else None)
        self.refresh_paper(s)
        self.refresh_calls(s)                      # after the paper balance, whose profits it lists
        try:
            self.update_phone_cache(s, head, col, sub)
        except Exception as exc:  # noqa: BLE001
            log_error(f"phone cache: {exc}")
        self.chart.update_snap(s)
        if self.tray:
            self.tray.setToolTip(f"{APP_NAME}\n{head}  ·  {int(sec_left)//60}:{int(sec_left)%60:02d} left")
        self.maybe_auto_install(s, sec_left)
        self.maybe_move_home(s, sec_left)

    # ---------- live trading (follows paper) ----------
    def live15(self):
        return not self.settings.get("DRY_RUN", True) and bool(self.settings.get("LIVE_EXECUTION"))

    def live5(self):
        s = self.five.state or {}
        return s.get("mode") == "LIVE_TRADE" and not s.get("live_off")

    def live5_checks(self):
        """What each 5M call would really have got: Polymarket's trade records, else the quick estimate."""
        now = self.five.follow.done
        past = {k: {**r, "past": True} for k, r in list(self.tape5.done.items()) if r.get("levels") or k not in now}
        return {**now.copy(), **past}

    def sync_5m_amount(self, confirm=False):
        """Give the 5M bot paper's amount. While 5M is live it refuses a raise unless confirmed."""
        s = self.five.state or {}
        cfg, now = s.get("settings") or {}, time.time()
        stake, loss = float(self.settings.get("PAPER5_STAKE") or 10), float(self.settings.get("LIVE5_DAILY_LOSS") or 10)
        same = abs((cfg.get("MAX_RISK_PER_TRADE") or 0) - stake) < 1e-6 and abs((cfg.get("DAILY_LOSS_LIMIT") or 0) + loss) < 1e-6
        slip = float(self.settings.get("LIVE5_SLIP", 3)) / 100
        same = same and abs(cfg.get("LIVE_SLIP", slip) - slip) < 1e-6      # versions before v5 don't have it
        if not self.five.ok or not cfg or same or self.five.version() < 3 or (not confirm and now < getattr(self, "_sync5_next", 0)):
            return
        self._sync5_next = now + 15
        body = {"stake": stake, "daily_loss": loss, "slip": slip, **({"confirm": "LIVE"} if confirm else {})}
        threading.Thread(target=self.five.post, args=("/api/stake", body), daemon=True).start()

    def refresh_paper(self, s):
        st = self.settings
        bk = s.get("book") or {}
        open_call, open_bid = None, None
        if s.get("call_dir"):
            c = s.get("call") or {}
            open_call = {"dir": s["call_dir"], "ask_price": c.get("ask_price"), "kind": s.get("call_kind")}
            if s["call_dir"] == "UP":
                open_bid = bk.get("bid")
            elif bk.get("ask") is not None:
                open_bid = round(1 - bk["ask"], 4)
        r = paper_results(list(eng.HISTORY), st, open_call, open_bid)
        self.last_paper = r
        eng.WANT_BALANCE = self.live15() or self.live5()
        self.last_live = live_results(15, list(eng.HISTORY), st, self.live15())
        show_live(self, self.last_live)
        money = lambda x: f"{'+' if x >= 0 else '-'}${abs(x):,.2f}"
        self.p_bal.set(f"${r['balance']:,.2f}", None, 26)
        self.p_pnl.set(money(r["pnl"]), UP if r["pnl"] >= 0 else DOWN, 18)
        self.p_roi.set(f"{r['roi']:+.1%}", UP if r["roi"] >= 0 else DOWN, 14)
        self.p_n.set(f"{r['wins']} / {r['losses']}", None, 18)
        aw, al = r["avg_win"], r["avg_loss"]
        self.p_avg.set(f"{money(aw) if aw is not None else '--'} / {money(al) if al is not None else '--'}", None, 14)
        self.p_dd.set(f"-${r['max_dd']:,.2f}" if r["max_dd"] else "$0.00", DOWN if r["max_dd"] else None, 14)
        self.p_spark.set(r["equity"])
        since = st.get("PAPER_START")
        self.stake.sync()
        cap = f"≤${eng.MAX_ENTRY_PRICE:.2f} · " if eng.MAX_ENTRY_PRICE < 0.985 else ""
        self.p_cfg.setText(f"{cap}{st.get('PAPER_TAKE')} · "
                               f"{'exit on advice' if str(st.get('PAPER_EXITS','')).startswith('follow') else 'hold'}"
                               + (f" · since {since[5:16]}" if since else ""))
        o = r["open"]
        if o:
            col = UP if o["unreal"] >= 0 else DOWN
            self.p_open.setText(
                f"<b>Open:</b> <span style='color:{UP if o['dir'] == 'UP' else DOWN};font-weight:700'>{o['dir']}</span> "
                f"at ${o['ask']:.2f} · now "
                f"<span style='color:{col}'>{money(o['unreal'])}</span> · {money(o['if_win'])} if it wins")
        elif r["stopped"]:
            self.p_open.setText(STOPPED)
        else:
            last = r["trades"][-1] if r["trades"] else None
            self.p_open.setText(
                f"<span style='color:{DIM}'>Last: {last['dir']} {money(last['pnl'])}</span>" if last
                else f"<span style='color:{DIM}'>Each call buys ${float(st.get('PAPER_STAKE') or 0):,.0f} "
                     f"at the ask plus fee. Change it in Settings → Paper.</span>")

    def refresh_link_cache(self):
        try:
            links = self.phone_links()
            self.phone_link_cache = links[0][1] if links else ""
        except Exception:  # noqa: BLE001
            self.phone_link_cache = ""

    def show_tab(self, k):
        if k == 1 and not self.settings.get("FIVE_M_ENABLED", True):
            k = 0
        self.stack.setCurrentIndex(k)
        for i, b in enumerate(self.tab_btns):
            b.setChecked(i == k)

    def style_tabs(self, v15, c15, v5, c5):
        """Tab names; a tab also names its call, so you see it from the other tab."""
        for b, name, v, col in ((self.tab_btns[0], "15 min", v15, c15), (self.tab_btns[1], "5 min", v5, c5)):
            text = caps(f"{name}  ·  {v}" if v else name)
            css = f"QPushButton {{ color:{col}; }}" if v and v != "offline" else ""
            if b.text() != text or b.styleSheet() != css:
                b.setText(text)
                b.setStyleSheet(css)
        self.tab_btns[1].setVisible(bool(self.settings.get("FIVE_M_ENABLED", True)))

    def on_5m_call(self, c):          # runs on the 5M polling thread
        side, entry = c.get("side", "?"), c.get("entry")
        title = f"5M CALL {side} at {eng.cents(entry)}" if isinstance(entry, (int, float)) else f"5M CALL {side}"
        body = (f"Bot's odds: {c.get('p', 0):.0%}. Edge {signed_cents(c.get('edge'))}. "
                f"{eng.clock(c.get('tau') or 0)} left. {plain_advice(c.get('plan') or '')}").strip()
        eng.log(f"5M: {title} | {body.splitlines()[0]}")
        eng.notify("call5m", title, body)

    def on_5m_result(self, c):
        pnl = c.get("pnl")
        eng.notify("result5m", f"5M {c.get('status')}: {c.get('side')} call",
                   f"P&L {pnl:+.2f}" if isinstance(pnl, (int, float)) else "")

    def five_update_tick(self):
        """Install a waiting 5M update by itself at a quiet moment (at most 3 tries per version, 10 min apart)."""
        if eng.HANDED_OVER or self.five.moving:
            return
        if self.five.move_to and self.five.ok and not self.mover.needed and (self.five.quiet() or MOVE_NOW) \
                and time.time() - getattr(self, "five_moved", 0) > 600:
            self.five_moved = time.time()
            self.five.moving = True
            threading.Thread(target=lambda: eng.log(f"5M: {self.five.move_in()}"), daemon=True).start()
            return
        if not self.settings.get("AUTO_INSTALL_UPDATES"):
            return
        v = self.five.update_ready()
        seen, tries, last = getattr(self, "five_upd", ("", 0, 0.0))
        if seen != v:
            tries, last = 0, 0.0
        if not v or tries >= 3 or time.time() - last < 600:
            return
        self.five_upd = (v, tries + 1, time.time())
        eng.log(f"5M: installing update {v} between calls")
        threading.Thread(target=lambda: eng.log(f"5M: {self.five.post('/api/update')}"), daemon=True).start()

    def five_tick(self):
        """Auto-start the 5M engine if it isn't running (and again if it stays down)."""
        self.five_update_tick()
        if self.five.moving:
            return
        st = self.settings
        if not st.get("FIVE_M_ENABLED", True) or not st.get("FIVE_M_AUTOSTART", True) or self.five.ok:
            return
        down_for = time.time() - (self.five.last_ok or self.started_at)
        if down_for > (8 if not self.five.last_ok else 90) and time.time() - self.five_autostarted > 120 \
                and self.five.installed():
            self.five_autostarted = time.time()
            msg = self.five.launch()
            eng.log(f"5M: {msg}")
            if IS_MAC:
                print(f"5M launch: {msg}", file=sys.stderr, flush=True)

    def start_phone(self):
        if self.phone:
            self.phone.stop()
            self.phone = None
        st = self.settings
        if not st.get("PHONE_ENABLED"):
            return
        self.phone = phone.PhoneServer(int(st.get("PHONE_PORT") or 8792), st.get("PHONE_TOKEN", ""),
                                       lambda: self.phone_cache)
        if self.phone.start():
            eng.log(f"Phone dashboard on port {self.phone.port} (Settings -> Phone for the link)")
        else:
            eng.log(f"Phone dashboard could not start: {self.phone.error}")

    def phone_links(self):
        st = self.settings
        port, tok = int(st.get("PHONE_PORT") or 8792), st.get("PHONE_TOKEN", "")
        ts, lan = phone.local_addresses()
        out = [("Tailscale (anywhere)", f"http://{ip}:{port}/?k={tok}") for ip in ts]
        out += [("Home Wi-Fi", f"http://{ip}:{port}/?k={tok}") for ip in lan[:2]]
        return out

    def update_phone_cache(self, s, head, col, sub):
        import re as _re
        cmap = {UP: "UP", DOWN: "DOWN", WARN: "WARN", LIVE: "LIVE"}
        z = s.get("z")
        series = s.get("series") or []
        evs = []
        for line in list(eng.EVENTS)[-25:]:
            ts, _, text = line.partition("] ")
            low = text.lower()
            ck = ("LIVE" if text.startswith((">>>", "HEADS-UP")) else
                  "UP" if ("result" in low and "win" in low) else
                  "" if ("disconnected" in low or "reconnect" in low) else
                  "DOWN" if any(w in low for w in ("loss", "error", "crash", "failed")) else
                  "WARN" if any(w in low for w in ("rate limit", "advisor", "estimated")) else "")
            evs.append({"t": ts.strip("[").replace("Z", "")[-8:], "x": text, "c": ck})
        t = lambda x: datetime.fromtimestamp(x).strftime("%I:%M %p").lstrip("0")
        calls = []
        paper, real = paper_profits(getattr(self, "last_paper", None)), real_profits(15, list(eng.HISTORY))
        for r in [r for r in eng.HISTORY if r.get("direction")][-12:][::-1]:
            try:
                tl = t(datetime.strptime(r.get("timestamp", ""), "%Y-%m-%d %H:%M:%S")
                       .replace(tzinfo=timezone.utc).timestamp())
            except ValueError:
                tl = r.get("timestamp", "")[-8:]
            calls.append({"time": tl, "dir": r.get("direction"), "ask": r.get("ask_price"),
                          "p": eng.to_float(r.get("model_prob")),
                          "result": r.get("result") or "pending", "pnl": paper.get(r.get("timestamp")),
                          **({"real": real[r.get("timestamp")]} if r.get("timestamp") in real else {})})
        pr = getattr(self, "last_paper", None) or {}
        st = self.settings
        self.phone_cache = {
            "now": time.time(), "version": APP_VERSION, "live": bool(s.get("live")),
            "w_start": s.get("w_start"), "w_end": s.get("w_end"),
            "window": f"window {t(s['w_start'])} – {t(s['w_end'])}" if s.get("w_start") else "",
            "eval_max": s.get("eval_max", 240), "eval_min": s.get("eval_min", 65),
            "verdict": {"head": nice(head), "color": cmap.get(col, "DIM"),
                        "extra": plain_advice(s.get("advisor") or ""),
                        "sub": _re.sub(r"<[^>]+>", " ", sub or "").strip()},
            "advisor": s.get("advisor") or "", "p_up": eng.phi(z) if z is not None else None,
            "spot": s.get("spot"), "strike": s.get("strike"), "strike_type": s.get("strike_type"),
            "gates": s.get("gates"), "book": s.get("book"), "book_live": s.get("book_live"),
            "paper": self.paper_for_phone(pr, st.get("PAPER_STAKE"), getattr(self, "last_live", None)),
            "window_short": f"{t(s['w_start'])} – {t(s['w_end'])}" if s.get("w_start") else "",
            "sigma": s.get("sigma_1m"), "z": z, "signals": s.get("signals"), "headsup": s.get("headsup") or "",
            "call": ({"dir": s.get("call_dir"), "kind": s.get("call_kind"), **{k: (s.get("call") or {}).get(k)
                     for k in ("ask_price", "model_prob", "net_edge", "seconds_left")}} if s.get("call_dir") else None),
            "today": {"wins": s.get("wins", 0), "losses": s.get("losses", 0), "win_rate": s.get("win_rate"),
                      "day_pnl": s.get("day_pnl", 0.0), "total_pnl": s.get("paper_pnl", 0.0)},
            "drivers": s.get("drivers") or {}, "feeds": s.get("feed_list") or [],
            "calls": calls, "events": evs, "m5": self.five_summary(),
            "series": [p for i, p in enumerate(series) if i % 3 == 0 or i == len(series) - 1],
            "vol": s.get("volatility"), "press": eng.PRESSURE.read(),
            "avg": eng.avg_now(), "avgline": eng.avg_line((s.get("w_start") or 0) - 120)[::-4][::-1],
        }

    @staticmethod
    def paper_for_phone(pr, stake, live=None):
        pr = pr or {}
        eq = pr.get("equity") or []
        if len(eq) > 80:                                  # keep the phone payload small
            step = len(eq) / 80.0
            eq = [eq[int(i * step)] for i in range(80)] + [eq[-1]]
        return {k: pr.get(k) for k in ("balance", "pnl", "roi", "n", "wins", "losses", "max_dd", "open")} | \
            {"equity": eq, "stake": float(stake or 0),
             "live": {**live, "note": live_note(live)} if live else None}

    def five_summary(self):
        f = self.five
        if not self.settings.get("FIVE_M_ENABLED", True):
            return None
        s = f.state or {}
        live = s.get("live") or {}
        w = live.get("window") or {}
        sides = live.get("sides") or {}
        sess = s.get("session") or {}
        calls = s.get("calls") or []
        open_call, bid = None, None
        if calls and calls[0].get("slug") == w.get("slug") and calls[0].get("status") == "called":
            open_call = calls[0]
            bid = (sides.get(open_call.get("side")) or {}).get("bid")
        try:
            pr = paper5_results(f.settles(), self.settings, open_call, bid)
            live5 = live_results(5, f.settles(), self.settings, self.live5(), self.live5_checks(), self.tape5)
        except Exception:  # noqa: BLE001
            pr, live5 = {}, None
        paper, real = paper_profits(pr), real_profits(5, f.settles())
        tt = lambda x: datetime.fromtimestamp(x).strftime("%I:%M %p").lstrip("0")
        cfg = s.get("settings") or {}
        side = lambda k: {x: (sides.get(k) or {}).get(x) for x in ("ask", "bid", "edge", "p", "fee", "persist")}
        end = (w.get("end") or 0) - (s.get("clock_offset") or 0)
        m = live.get("model") or {}
        if f.ok and w.get("end"):
            head, col, sub, extra, gates = five_headline(s, max(0.0, end - time.time()))
        else:
            head, col, sub, extra, gates = ("STARTING" if f.ok or not f.last_ok else "OFFLINE", DIM,
                                            "Waiting for the 5M bot on your PC", "", ["wait"] * 5)
        sg = m.get("sigma1")
        prices = [q for q in list(f.prices) if q[0] >= (w.get("start") or 0) - 40]
        cmp = s.get("compare")
        return {"ok": f.ok, "cmp": {"rules": cmp["rules"], "note": compare_note(cmp)} if cmp else None,
                "call": {"head": nice(head), "sub": sub, "extra": extra,
                                     "color": {UP: "UP", DOWN: "DOWN", WARN: "WARN", LIVE: "LIVE"}.get(col, "DIM")},
                "gates": gates, "w0": w.get("start"), "w1": w.get("end"),
                "emax": int(cfg.get("TAU_MAX", 150)), "emin": int(cfg.get("TAU_MIN", 20)),
                "sg": sg * 60 ** 0.5 if sg is not None else None, "z": m.get("z"),
                "series": prices[::max(1, len(prices) // 250)] + prices[-1:],
                "avg": eng.avg_now(), "avgline": eng.avg_line((w.get("start") or 0) - 40)[::-2][::-1],
                "end": (w.get("end") or 0) - (s.get("clock_offset") or 0), "p_up": (live.get("model") or {}).get("p_up"),
                "window_short": f"{tt(w['start'])} – {tt(w['end'])}" if w.get("start") else "",
                "spot": live.get("spot"), "ptb": w.get("ptb"), "ptb_official": w.get("ptb_source") in ("official", None, ""),
                "atr": live.get("atr"), "crosses": w.get("crosses"),
                "up": side("UP"), "down": side("DOWN"),
                "plan": (open_call or {}).get("plan", ""),
                "rules": {k: cfg.get(k) for k in ("MIN_EDGE", "TAU_MAX", "TAU_MIN", "PRICE_MIN", "PRICE_MAX",
                                                  "PERSIST_SECONDS")},
                "wins": sess.get("wins"), "losses": sess.get("losses"), "day_pnl": s.get("day_pnl"),
                "session_pnl": sess.get("pnl"), "mode": s.get("mode"), "version": s.get("version"),
                "paper": self.paper_for_phone(pr, self.settings.get("PAPER5_STAKE"), live5),
                "feeds": [{"name": fd.get("name", "").capitalize(), "price": fd.get("mid"), "healthy": fd.get("healthy")}
                          for fd in (live.get("feeds") or [])],
                "events": [{"t": datetime.fromtimestamp(e.get("t", 0)).strftime("%H:%M:%S"), "x": e.get("text", ""),
                            "c": {"call": "LIVE", "win": "UP", "loss": "DOWN", "warn": "WARN", "error": "DOWN",
                                  "live": "ACCENT"}.get(e.get("kind"), "")} for e in (s.get("events") or [])[-20:]],
                "calls": [{"time": tt(c.get("t", 0)), "dir": c.get("side"), "ask": c.get("entry"),
                           "p": c.get("p"), "edge": c.get("edge"), "tau": c.get("tau"),
                           "result": str(c.get("status") or "").split(" (")[0], "pnl": paper.get(c.get("id")),
                           **({"real": real[c.get("id")]} if c.get("id") in real else {})}
                          for c in f.recent_calls(12)]}

    def reset_paper(self):
        if QMessageBox.question(self, APP_NAME, "Reset paper trading to the starting balance and count "
                                "only calls from now on?\n(Your call log is kept.)") != QMessageBox.StandardButton.Yes:
            return
        self.settings["PAPER_START"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        write_settings(self.settings)

    def refresh_calls(self, s):
        rows = [r for r in eng.HISTORY if r.get("direction")][-30:]
        cur = s.get("call") if s.get("call_dir") else None
        paper, real = paper_profits(getattr(self, "last_paper", None)), real_profits(15, rows)
        sig = (len(rows), rows[-1].get("timestamp") if rows else None, bool(cur),
               tuple((r.get("result"), paper.get(r.get("timestamp")), real.get(r.get("timestamp"))) for r in rows))
        if sig == self.calls_sig:
            return
        self.calls_sig = sig
        items = []
        if cur:
            items.append((cur.get("timestamp", ""), s["call_dir"], cur.get("ask_price"), cur.get("model_prob"),
                          cur.get("net_edge"), cur.get("seconds_left"), "open"))
        for r in reversed(rows):
            items.append((r.get("timestamp", ""), r.get("direction"), r.get("ask_price"), r.get("model_prob"),
                          r.get("net_edge"), r.get("seconds_left"), r.get("result") or "pending"))
        self.calls_tbl.clearSpans()
        self.calls_tbl.setRowCount(len(items))
        self.calls_tbl.setColumnHidden(8, not real)
        for i, (ts, d, a, mp, e, sl, res) in enumerate(items):
            tl = ""
            try:
                tl = datetime.fromtimestamp(datetime.strptime(str(ts), "%Y-%m-%d %H:%M:%S")
                                            .replace(tzinfo=timezone.utc).timestamp()).strftime("%I:%M %p").lstrip("0")
            except (ValueError, TypeError):
                tl = str(ts)[-8:]
            vals = [tl, d, fmt(eng.to_float(a), "${:.2f}", "--"), fmt(eng.to_float(mp), "{:.0%}", "--"),
                    signed_cents(eng.to_float(e)), eng.clock(eng.to_float(sl) or 0) if sl not in (None, "") else "", res]
            for j, v in enumerate(vals):
                self.calls_tbl.removeCellWidget(i, j)
                if j == 1:
                    self.calls_tbl.setItem(i, j, QTableWidgetItem(""))
                    self.calls_tbl.setCellWidget(i, j, pill(str(v), UP if d == "UP" else DOWN))
                elif j == 6:
                    self.calls_tbl.setItem(i, j, QTableWidgetItem(""))
                    rc = UP if res == "WIN" else (DOWN if res == "LOSS" else (LIVE if res == "open" else DIM))
                    self.calls_tbl.setCellWidget(i, j, pill(nice(v), rc))
                else:
                    self.calls_tbl.setItem(i, j, QTableWidgetItem(str(v)))
            fill_profit(self.calls_tbl, i, ts, res in ("WIN", "LOSS"), paper, real)
        if not items:
            empty_calls(self.calls_tbl)

    def refresh_events(self):
        evs = list(eng.EVENTS)
        if not evs or evs[-1] == self.events_seen:
            return
        start = 0
        if self.events_seen in evs:
            start = len(evs) - evs[::-1].index(self.events_seen)
        import html as _html
        for line in evs[start:]:
            ts, _, text = line.partition("] ")
            low = text.lower()
            if text.startswith(">>>"):
                style = "color:#fff;font-weight:700;background:#24303f"
            elif text.startswith("HEADS-UP") or "live order book: connected" in low:
                style = f"color:{LIVE}"
            elif "result" in low and "win" in low:
                style = f"color:{UP}"
            elif "disconnected" in low or "reconnect" in low:
                style = f"color:{DIM}"           # routine: feeds drop and come back in seconds
            elif "loss" in low or "error" in low or "crash" in low or "failed" in low or "refused" in low:
                style = f"color:{DOWN}"
            elif "rate limit" in low or "estimated" in low or "advisor" in low or "timed out" in low:
                style = f"color:{WARN}"
            else:
                style = f"color:{TEXT}"
            tshort = ts.strip("[").replace("Z", "")[-8:]
            self.events.appendHtml(f"<span style='color:#566170'>{tshort}</span> "
                                   f"<span style='{style}'>{_html.escape(text)}</span>")
        self.events_seen = evs[-1]

    # ---------- alerts ----------
    @Slot(str, str, str)
    def on_alert(self, kind, title, body):
        if not self.wants(kind):
            return
        if self.settings.get("SOUND") and not self.settings.get("MUTED"):
            if not sounds.play(sounds.for_alert(kind, title)):
                play_sound()
        self.pop_up(title, body)
        if kind in ("headsup", "call_strong", "call_pricedin", "call5m") and self.isMinimized():
            self.show_normal()

    def pop_up(self, title, body, sec=10):
        """Our own note in the corner of the screen (the Windows one always adds the Windows sound)."""
        if IS_MAC:
            if self.tray and not self.settings.get("MUTED"):       # the Mac's own note can make a sound
                self.tray.showMessage(title, body, QSystemTrayIcon.MessageIcon.Information, sec * 1000)
            return
        if self.toast:
            self.toast.close()
        self.toast = Toast(self, title, body, sec)
        self.toast.show()

    def wants(self, kind):
        st = self.settings
        return bool({"headsup": st.get("ALERT_HEADSUP"),
                     "call_strong": st.get("ALERT_STRONG"), "call_pricedin": st.get("ALERT_PRICED_IN"),
                     "exit": st.get("ALERT_EXIT"), "result": st.get("ALERT_RESULTS"),
                     "call5m": st.get("ALERT_5M", True),
                     "result5m": st.get("ALERT_RESULTS") and st.get("ALERT_5M", True)}.get(kind, False))

    def push_now(self, kind, title, body):
        """Runs on the engine thread the moment a call is made: no waiting for the window."""
        st = self.settings
        if not (self.wants(kind) and st.get("NTFY_ENABLED") and st.get("NTFY_TOPIC")):
            return
        tags = {"headsup": "hourglass_flowing_sand", "call_strong": "rotating_light", "call_pricedin": "eyes",
                "exit": "warning", "result": "checkered_flag", "call5m": "zap",
                "result5m": "checkered_flag"}.get(kind, "bell")
        prio = "urgent" if kind in ("call_strong", "exit", "call5m") else ("high" if kind in ("headsup", "call_pricedin") else "default")
        link = self.phone_link_cache
        if link:                                   # open the phone page on the matching tab
            link += "&tab=5" if kind in ("call5m", "result5m") else "&tab=15"
        stamp = datetime.now().strftime("%I:%M:%S %p").lstrip("0")
        send_push(st["NTFY_SERVER"], st["NTFY_TOPIC"], f"15M: {title}", f"{body}\nSent {stamp}",
                  tags, prio, click=link if st.get("PHONE_ENABLED") else "")

    # ---------- dialogs ----------
    def open_settings(self):
        dlg = SettingsDialog(self, self.settings)
        if dlg.exec():
            fresh = read_settings()           # keep keys this dialog doesn't show
            fresh.update(dlg.settings)
            self.settings = fresh
            try:
                old = (self.phone.port if self.phone else None)
                write_settings(fresh)
                self.events.appendPlainText("Settings saved and applied.")
                sounds.setup(str(DATA_DIR), fresh.get("SOUND_VOLUME", 70))
                self.sync_5m_amount(confirm=dlg.confirm5)
                if fresh.get("FIVE_M_ENABLED", True):
                    self.five.start()
                else:
                    self.show_tab(0)
                if bool(fresh.get("PHONE_ENABLED")) != bool(self.phone) or \
                        (self.phone and int(fresh.get("PHONE_PORT") or 8792) != old):
                    self.start_phone()
            except OSError as e:
                QMessageBox.warning(self, APP_NAME, f"Couldn't save settings: {e}")

    def open_history(self):
        HistoryDialog(self, self.five if self.stack.currentIndex() == 1 else None).exec()

    # ---------- auto-update ----------
    def update_repo(self):
        return self.settings.get("UPDATE_REPO") or UPDATE_REPO_DEFAULT

    def check_updates(self, manual: bool):
        if self.downloading or (not manual and not self.settings.get("CHECK_UPDATES")):
            return
        self.updater.check(self.update_repo(), manual)

    @Slot(object, str, bool)
    def on_update_checked(self, info, error, manual):
        if error:
            log_error(f"update check failed: {error}")
            if manual:
                QMessageBox.warning(self, APP_NAME, f"Couldn't check for updates:\n{error}")
            return
        if info is not None and not manual and info.version == self.settings.get("SKIPPED_UPDATE"):
            return
        if info is None or not upd.is_newer(info.version, APP_VERSION):
            if manual:
                QMessageBox.information(self, APP_NAME, f"You're on the latest version (v{APP_VERSION}).")
            return
        self.update_info = info
        self.update_btn.show()
        if not upd.is_frozen():
            self.update_btn.setText(caps(f"v{info.version} available - open page"))
            return
        if self.update_path:
            return
        if self.settings.get("AUTO_INSTALL_UPDATES") or manual:
            self.install_when_ready = manual
            self.start_update_download()
        else:
            self.update_btn.setText(caps(f"Update v{info.version} - click to install"))

    def start_update_download(self):
        if self.downloading or not self.update_info:
            return
        self.downloading = True
        self.update_btn.setText(caps(f"Downloading v{self.update_info.version}… 0%"))
        self.updater.download(self.update_info)

    @Slot(int)
    def on_update_progress(self, pct):
        if self.update_info:
            self.update_btn.setText(caps(f"Downloading v{self.update_info.version}… {pct}%"))

    @Slot(object, str)
    def on_update_downloaded(self, info, path):
        self.downloading = False
        self.update_path = path
        self.update_btn.setText(caps(f"Update to v{info.version}"))
        self.set_update_ready(True)
        self.upd_lbl.setText("installs itself between calls")
        self.update_btn.setToolTip(info.notes[:1500] or info.page_url)
        if self.install_when_ready:
            self.install_update()

    @Slot(str)
    def on_update_failed(self, msg):
        self.downloading = False
        self.install_when_ready = False
        log_error(f"update failed: {msg}")
        if "self-test" in msg and self.update_info:
            self.settings["SKIPPED_UPDATE"] = self.update_info.version
            write_settings(self.settings)
            self.update_btn.setText(f"v{self.update_info.version} failed its safety check - "
                                    f"staying on v{APP_VERSION}")
            return
        self.update_btn.setText(caps("Update download failed - click to retry"))

    def set_update_ready(self, ready: bool):
        self.update_btn.setObjectName("updateReady" if ready else "update")
        self.update_btn.style().unpolish(self.update_btn)
        self.update_btn.style().polish(self.update_btn)

    def on_update_button(self):
        if not self.update_info:
            self.check_updates(True)
            return
        if not upd.is_frozen():
            QDesktopServices.openUrl(QUrl(self.update_info.page_url))
        elif self.update_path:
            if QMessageBox.question(self, APP_NAME, f"Install v{self.update_info.version} now? The app stays open while it loads, then switches over by itself."
                                    ) == QMessageBox.StandardButton.Yes:
                self.install_update()
        else:
            self.install_when_ready = True
            self.start_update_download()

    def maybe_move_home(self, s, sec_left):
        """Once: carry on from the Ironwood folder. Same quiet moments as an update; nothing here is deleted."""
        m = self.mover
        if m.state == "failed":
            log_error(f"move to Ironwood: {m.err}")
            m.state = ""
        if not m.needed or self.update_path or self.downloading or eng.HANDED_OVER:
            return
        if MOVE_NOW or (not s.get("call_dir") and not (self.five.ok and (self.five.state or {}).get("open_trade"))
                        and eng.EVAL_MAX_SEC_LEFT + 60 < sec_left < 840):
            if m.go(eng.PRICE_REC.flush):
                eng.log(f"Moving to {one_app.new_home(DATA_DIR)}")

    def maybe_auto_install(self, s, sec_left):
        """Install only when nothing is at stake: no call this round and calls not yet open."""
        if (self.update_path and (self.settings.get("AUTO_INSTALL_UPDATES") or self.install_soon) and not s.get("call_dir")
                and not (self.five.ok and (self.five.state or {}).get("open_trade"))
                and sec_left > eng.EVAL_MAX_SEC_LEFT + 60 and sec_left < 840):
            self.install_update()

    def install_update(self):
        s = eng.SNAPSHOT or {}
        left = (s.get("w_end") or 0) - time.time()
        if self.update_path and (s.get("call_dir") or 0 < left < eng.EVAL_MAX_SEC_LEFT + 30):
            self.install_soon = True             # never switch during a call: the new copy could repeat the trade
            self.update_btn.setText("UPDATES AFTER THIS ROUND")
            return
        path, self.update_path = self.update_path, None
        if not path:
            return
        try:
            upd.apply_and_restart(Path(path), ["--updated"])
        except Exception as exc:  # noqa: BLE001
            log_error(f"update install failed: {exc}")
            self.update_btn.setText(caps(f"Update install failed: {exc}"))
            return
        if IS_MAC:
            self.quit_app()
            return
        # keep working until the new version has loaded; it then asks for the handover (on_other_copy)
        self.update_btn.setText("LOADING NEW VERSION")
        self.update_btn.setEnabled(False)
        QTimer.singleShot(120_000, self.handover_missed)

    def handover_missed(self):
        """The new version never answered: carry on with this one."""
        log_error("the new version did not start; still running the old one")
        self.update_btn.setEnabled(True)
        self.update_btn.setText("NEW VERSION DIDN'T START - CLOSE AND REOPEN THE APP")

    def on_other_copy(self):
        """Another copy of the app started: the user opened it again, or an update is ready to take over."""
        sock = self.server.nextPendingConnection()
        if sock is None:
            return
        sock.waitForReadyRead(400)
        if bytes(sock.readAll()) != b"handover":
            self.show_normal()
            return
        eng.HANDED_OVER = True                   # from here on only the new version may place orders
        if self.mover.state == "opened":
            one_app.finish_move(DATA_DIR)
        state = {"visible": self.isVisible(), "minimized": self.isMinimized(), "tab": self.stack.currentIndex(),
                 "geometry": bytes(self.saveGeometry().toBase64()).decode(),
                 "engine5": bool(self.five.started_proc or self.five.inherited)}
        self.five.stop()                         # the 5-minute bot itself keeps running
        if self.phone:
            self.phone.stop()
            self.phone = None
        try:
            eng.PRICE_REC.flush()
        except Exception:  # noqa: BLE001
            pass
        self.quitting = True
        if self.toast:
            self.toast.close()
        if self.tray:
            self.tray.hide()
        self.server.close()
        sock.write(json.dumps(state).encode())
        sock.flush()
        sock.waitForBytesWritten(1000)
        # leave the picture up while the new window opens on top of it
        QTimer.singleShot(2500, QApplication.quit)

    def take_over(self, old):
        """Open exactly where the previous version was."""
        self.five.inherited = bool(old.get("engine5"))
        self.restoreGeometry(QByteArray.fromBase64(str(old.get("geometry") or "").encode()))
        self.show_tab(int(old.get("tab") or 0))
        if old.get("minimized"):
            self.setWindowState(self.windowState() | Qt.WindowState.WindowMinimized)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)      # don't steal the keyboard
        QTimer.singleShot(3000, lambda: self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False))

    # ---------- window ----------
    def show_normal(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        if not self.quitting and self.tray and self.settings.get("KEEP_IN_TRAY"):
            event.ignore()
            self.hide()
            self.pop_up("Still watching BTC", "Running in the background. "
                        + ("Press Cmd+Q to quit." if IS_MAC else "Right-click the tray icon to quit."), 5)
            return
        event.accept()
        if not self.quitting:
            self.quit_app()

    def quit_app(self):
        self.quitting = True
        try:
            self.five.quit_engine_if_ours()
            self.five.stop()
        except Exception:  # noqa: BLE001
            pass
        if getattr(self, "phone", None):
            self.phone.stop()
        try:
            eng.PRICE_REC.flush()
        except Exception:  # noqa: BLE001
            pass
        if self.tray:
            self.tray.hide()
        QApplication.quit()


class MacApp(QApplication):
    """Cmd+Q really quits (closing the window only hides it); clicking the Dock icon reopens it."""
    win = None

    def event(self, e):
        if e.type() == QEvent.Type.Quit and self.win and not self.win.quitting:
            self.win.quit_app()
            return True
        return super().event(e)

    def on_state(self, state):
        if state == Qt.ApplicationState.ApplicationActive and self.win.isHidden() and not self.win.quitting:
            self.win.show_normal()


def main():
    def excepthook(t, v, tb):
        import traceback
        log_error("".join(traceback.format_exception(t, v, tb)))
    sys.excepthook = excepthook
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BTC15mCaller.App")
        except Exception:  # noqa: BLE001
            pass
    app = MacApp(sys.argv) if IS_MAC else QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    if IS_MAC:
        mac_support.setup_app(app)
        mac_support.stay_awake()
    load_font()
    app.setStyleSheet(QSS)
    # one copy at a time: a second launch just brings the running window forward
    key = "BTC15mCaller-single-instance"
    probe = QLocalSocket()
    probe.connectToServer(key)
    came_from = {}
    if "--updated" in sys.argv:                 # the old version is still open: take over from it
        deadline = time.time() + 25
        while probe.waitForConnected(300) and time.time() < deadline:
            if not came_from:
                probe.write(b"handover")
                probe.flush()
                if probe.waitForReadyRead(3000):
                    try:
                        came_from = json.loads(bytes(probe.readAll()).decode())
                    except ValueError:
                        came_from = {}
            probe.disconnectFromServer()
            time.sleep(0.15)
            probe = QLocalSocket()
            probe.connectToServer(key)
    if probe.waitForConnected(500):
        probe.write(b"show")
        probe.flush()
        probe.waitForBytesWritten(500)
        probe.disconnectFromServer()
        sys.exit(0)
    QLocalServer.removeServer(key)
    server = QLocalServer()
    server.listen(key)
    win = MainWindow()
    win.server = server
    server.newConnection.connect(win.on_other_copy)
    if came_from:
        win.take_over(came_from)
    if IS_MAC:
        app.win = win
        app.applicationStateChanged.connect(app.on_state)
    if not came_from or came_from.get("visible", True):
        win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
