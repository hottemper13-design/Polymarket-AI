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

APP_NAME = "15M Poly AI"
APP_VERSION = "2.11.0"                    # stamped from the git tag by the release build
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
        for mod in ("PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6.QtNetwork", "requests", "phone_server", "five_m",
                    "websockets", "httpx", "nacl.signing", "polymarket_us", "btc_engine", "updater"):
            importlib.import_module(mod)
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

import json                                                     # noqa: E402

import requests                                                 # noqa: E402
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, QUrl, Signal, Slot  # noqa: E402
from PySide6.QtNetwork import QLocalServer, QLocalSocket                       # noqa: E402
from PySide6.QtGui import (QAction, QBrush, QColor, QDesktopServices, QFont, QIcon,  # noqa: E402
                           QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,  # noqa: E402
                               QDialogButtonBox, QDoubleSpinBox, QFormLayout, QFrame,
                               QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMainWindow, QMenu, QMessageBox, QPlainTextEdit,
                               QPushButton, QSpinBox, QSystemTrayIcon, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

import btc_engine as eng                                        # noqa: E402
import updater as upd                                           # noqa: E402
import phone_server as phone                                    # noqa: E402
import five_m                                                   # noqa: E402

DATA_DIR = Path(eng.SCRIPT_DIR)
ERROR_LOG = DATA_DIR / "app_errors.log"

# ---------------------------------------------------------------- colors (same palette as 5M Poly AI)
BG = "#0e1116"
PANEL = "#161b22"
PANEL2 = "#1c232c"
LINE = "#2a323d"
TEXT = "#e6edf3"
DIM = "#8b949e"
UP = "#2fbf71"
DOWN = "#f0565b"
WARN = "#e3b341"
LIVE = "#58a6ff"
ACCENT = "#a371f7"
LOGBG = "#0b0e12"
# older names used elsewhere in this file
CARD, CARD_EDGE, MINT, PINK, GOLD, BLUE, GREY = PANEL, LINE, UP, DOWN, WARN, LIVE, "#2d3540"

QSS = f"""
QMainWindow, QDialog {{ background: {BG}; }}
QWidget {{ color: {TEXT}; font-family: 'Segoe UI', system-ui, sans-serif; font-size: 10.5pt; }}
QFrame#header {{ background: {PANEL}; border-bottom: 1px solid {LINE}; }}
QFrame#card {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #18202a, stop:1 #141a22);
                border: 1px solid #252d38; border-radius: 14px; }}
QFrame#box {{ background: {PANEL2}; border: 1px solid #222a35; border-radius: 10px; }}
QFrame#side {{ background: {PANEL2}; border: 1px solid {LINE}; border-radius: 10px; }}
QLabel#cardTitle {{ color: #7d8a9c; font-size: 8.5pt; font-weight: 700; letter-spacing: 1.4px; }}
QLabel#dim {{ color: {DIM}; }}
QLabel#small {{ color: {DIM}; font-size: 8.5pt; }}
QPushButton {{ background: {PANEL2}; color: {TEXT}; border: 1px solid {LINE}; border-radius: 9px;
               padding: 7px 14px; font-weight: 600; }}
QPushButton:hover {{ border-color: #4b5563; }}
QPushButton#update {{ border-color: #2f6f45; }}
QPushButton#updateReady {{ background: #1f7a46; border-color: {UP}; color: #fff; font-weight: 600; }}
QPlainTextEdit#log {{ background: {LOGBG}; border: 1px solid #1c232c; border-radius: 10px; padding: 8px;
                      font-family: Consolas, 'Cascadia Mono', monospace; font-size: 9pt; }}
QTableWidget {{ background: {PANEL}; border: none; gridline-color: #20262f; font-size: 9.5pt; }}
QTableWidget::item {{ border-bottom: 1px solid #20262f; padding: 4px; }}
QHeaderView::section {{ background: {PANEL}; color: {DIM}; border: none; border-bottom: 1px solid {LINE};
                        padding: 4px 6px; font-size: 8.5pt; font-weight: 600; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ background: {LOGBG}; border: 1px solid {LINE};
                        border-radius: 6px; padding: 3px; }}
QTabWidget::pane {{ border: 1px solid {LINE}; border-radius: 8px; }}
QTabBar::tab {{ background: {PANEL}; padding: 6px 14px; border-top-left-radius: 6px;
               border-top-right-radius: 6px; margin-right: 2px; color: {DIM}; }}
QTabBar::tab:selected {{ background: {PANEL2}; color: {TEXT}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: #2d3540; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QCheckBox::indicator {{ width: 16px; height: 16px; }}
"""

# ---------------------------------------------------------------- app settings (in settings.json)
APP_DEFAULTS = {
    "NTFY_ENABLED": False, "NTFY_SERVER": "https://ntfy.sh", "NTFY_TOPIC": "",
    "ALERT_HEADSUP": True, "ALERT_STRONG": True, "ALERT_PRICED_IN": True, "ALERT_EXIT": True, "ALERT_RESULTS": False,
    "SOUND": True, "CHECK_UPDATES": True, "AUTO_INSTALL_UPDATES": True, "UPDATE_REPO": "",
    "KEEP_IN_TRAY": True, "SKIPPED_UPDATE": "",
    "PAPER_BANKROLL": 100.0, "PAPER_STAKE": 10.0, "PAPER_TAKE": "all calls",
    "PAPER_EXITS": "hold to settlement", "PAPER_START": "",
    "PHONE_ENABLED": True, "PHONE_PORT": 8792, "PHONE_TOKEN": "",
    "FIVE_M_ENABLED": True, "FIVE_M_DIR": "", "FIVE_M_AUTOSTART": True, "ALERT_5M": True,
    "PAPER5_BANKROLL": 100.0, "PAPER5_STAKE": 10.0, "PAPER5_START": "",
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
    if changed:
        write_settings(d)
    return d


def write_settings(d: dict) -> None:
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
def paper_results(rows, st, open_call=None, open_bid=None):
    bank = float(st.get("PAPER_BANKROLL") or 100.0)
    stake = float(st.get("PAPER_STAKE") or 10.0)
    strong_only = str(st.get("PAPER_TAKE", "")).startswith("STRONG")
    follow_exits = str(st.get("PAPER_EXITS", "")).startswith("follow")
    since = str(st.get("PAPER_START") or "")
    bal, peak, max_dd = bank, bank, 0.0
    equity, trades = [bank], []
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
        bal += pnl
        peak = max(peak, bal)
        max_dd = max(max_dd, peak - bal)
        equity.append(bal)
        trades.append({"t": r.get("timestamp", ""), "dir": r["direction"], "qty": qty, "ask": ask,
                       "cost": cost, "pnl": pnl, "how": how, "won": pnl > 0})
    wins = [t["pnl"] for t in trades if t["pnl"] > 0]
    losses = [t["pnl"] for t in trades if t["pnl"] <= 0]
    out = {"start": bank, "balance": bal, "pnl": bal - bank, "roi": (bal - bank) / bank if bank else 0,
           "n": len(trades), "wins": len(wins), "losses": len(losses),
           "avg_win": sum(wins) / len(wins) if wins else None,
           "avg_loss": sum(losses) / len(losses) if losses else None,
           "max_dd": max_dd, "equity": equity, "trades": trades, "open": None}
    if open_call and open_call.get("ask_price") and float(open_call["ask_price"]) <= eng.MAX_ENTRY_PRICE + 1e-9:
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
    """5M paper trading: each settled 5M call scaled to the chosen amount. Uses the 5M bot's own
    result per contract (its take-profit / stop / early exits), so it matches how 5M plays a call."""
    bank = float(st.get("PAPER5_BANKROLL") or 100.0)
    stake = float(st.get("PAPER5_STAKE") or 10.0)
    since = str(st.get("PAPER5_START") or "")
    bal, peak, max_dd, equity, trades = bank, bank, 0.0, [bank], []
    for r in settles:
        if since and str(r.get("ts_utc", "")) < since:
            continue
        entry = eng.to_float(r.get("entry_ask"))
        pnl1 = eng.to_float(r.get("pnl"))
        q0 = eng.to_float(r.get("qty")) or 1.0
        if not entry or not 0 < entry < 1 or pnl1 is None or q0 <= 0:
            continue
        spend = min(stake, bal)
        if spend < 1.0:
            break
        qty = int(spend / (entry + eng.taker_fee(entry)) * 100) / 100
        if qty <= 0:
            continue
        pnl = pnl1 / q0 * qty
        bal += pnl
        peak = max(peak, bal)
        max_dd = max(max_dd, peak - bal)
        equity.append(bal)
        trades.append({"t": r.get("ts_utc", ""), "dir": r.get("side", ""), "pnl": pnl, "won": str(r.get("win")) == "1"})
    wins = [t["pnl"] for t in trades if t["won"]]
    losses = [t["pnl"] for t in trades if not t["won"]]
    out = {"start": bank, "balance": bal, "pnl": bal - bank, "roi": (bal - bank) / bank if bank else 0,
           "n": len(trades), "wins": len(wins), "losses": len(losses),
           "avg_win": sum(wins) / len(wins) if wins else None,
           "avg_loss": sum(losses) / len(losses) if losses else None,
           "max_dd": max_dd, "equity": equity, "trades": trades, "open": None}
    if open_call and open_call.get("entry"):
        entry = float(open_call["entry"])
        unit = entry + eng.taker_fee(entry)
        qty = int(min(stake, bal) / unit * 100) / 100
        if qty > 0:
            mark = open_bid if open_bid is not None else entry
            out["open"] = {"dir": open_call.get("side"), "qty": qty, "ask": entry, "cost": qty * unit,
                           "mark": mark, "unreal": qty * mark - qty * unit, "if_win": qty * 1.0 - qty * unit}
    return out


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


class Card(QFrame):
    def __init__(self, title: str = ""):
        super().__init__()
        self.setObjectName("card")
        from PySide6.QtWidgets import QGraphicsDropShadowEffect
        sh = QGraphicsDropShadowEffect(self)
        sh.setBlurRadius(26)
        sh.setOffset(0, 6)
        sh.setColor(QColor(0, 0, 0, 120))
        self.setGraphicsEffect(sh)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(16, 14, 16, 16)
        self.lay.setSpacing(9)
        if title:
            self.lay.addWidget(lbl(title.upper(), "cardTitle"))


class StatBox(QFrame):
    """Small dark box: dim caption over a bold number (the 5M .kv tiles)."""
    def __init__(self, caption, big=16):
        super().__init__()
        self.setObjectName("box")
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(1)
        self.cap = lbl(caption.upper(), css="color:#7d8a9c;font-size:7.5pt;font-weight:700;letter-spacing:.8px;")
        self.val = lbl("--", css=f"font-size:{big}px;font-weight:700;")
        v.addWidget(self.cap)
        v.addWidget(self.val)

    def set(self, text, color=None, big=None):
        self.val.setText(text)
        size = big or 16
        self.val.setStyleSheet(f"font-size:{size}px;font-weight:700;" + (f"color:{color};" if color else ""))


class ProbBar(QWidget):
    """DOWN-red -> grey -> UP-green bar with a white pin at P(Up)."""
    def __init__(self):
        super().__init__()
        self.setFixedHeight(22)
        self.p = None

    def set(self, p):
        self.p = p
        self.update()

    def paintEvent(self, _):
        from PySide6.QtGui import QLinearGradient
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(2, 6, self.width() - 4, 10)
        g = QLinearGradient(r.left(), 0, r.right(), 0)
        g.setColorAt(0, QColor(DOWN))
        g.setColorAt(0.5, QColor("#3a3f47"))
        g.setColorAt(1, QColor(UP))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(r, 5, 5)
        if self.p is not None:
            x = r.left() + max(0.0, min(1.0, self.p)) * r.width()
            p.setBrush(QColor("#ffffff"))
            p.drawRoundedRect(QRectF(x - 2, 2, 4, 18), 2, 2)


class SideCard(QFrame):
    """UP / DOWN side: colored top edge, ask, edge vs model, small table."""
    def __init__(self, side):
        super().__init__()
        self.side = side
        self.setObjectName("side")
        col = UP if side == "UP" else DOWN
        self.setStyleSheet(f"QFrame#side {{ background:{PANEL2}; border:1px solid {LINE}; "
                           f"border-top:3px solid {col}; border-radius:10px; }}")
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(4)
        top = QHBoxLayout()
        top.addWidget(lbl(side, css="font-size:15px;font-weight:700;"))
        top.addStretch()
        self.ask_lbl = lbl("ask --", css=f"color:{DIM};")
        top.addWidget(self.ask_lbl)
        v.addLayout(top)
        self.edge = lbl("--", css="font-size:22px;font-weight:700;")
        v.addWidget(self.edge)
        self.rows = {}
        grid = QGridLayout()
        grid.setVerticalSpacing(2)
        for i, k in enumerate(["Model win %", "Best bid", "Taker fee", "Net edge (ask + fee)"]):
            a = lbl(k, css=f"color:{DIM};font-size:9.5pt;")
            b = lbl("--", css="font-size:9.5pt;")
            b.setAlignment(Qt.AlignmentFlag.AlignRight)
            grid.addWidget(a, i, 0)
            grid.addWidget(b, i, 1)
            self.rows[k] = b
        v.addLayout(grid)

    def set(self, ask, bid, p):
        self.ask_lbl.setText(f"ask {fmt(ask, '{:.2f}', '--')}")
        if ask is None or p is None:
            self.edge.setText("--")
            self.edge.setStyleSheet("font-size:22px;font-weight:700;")
            for k in self.rows:
                self.rows[k].setText("--")
            if p is not None:
                self.rows["Model win %"].setText(f"{p:.1%}")
            return
        fee = eng.taker_fee(ask)
        net = p - ask - fee
        col = UP if net > 0 else DOWN
        self.edge.setText(f"{'+' if net >= 0 else ''}{net * 100:.1f}pp")
        self.edge.setStyleSheet(f"font-size:22px;font-weight:700;color:{col};")
        self.rows["Model win %"].setText(f"{p:.1%}")
        self.rows["Best bid"].setText(fmt(bid, "{:.2f}", "--"))
        self.rows["Taker fee"].setText(f"{fee:.3f}")
        self.rows["Net edge (ask + fee)"].setText(f"{net:+.3f}")


class Chip(QLabel):
    def set(self, text, ok):
        dot = UP if ok else DOWN
        self.setText(f"<span style='color:{dot}'>&#9679;</span> {text}")
        self.setStyleSheet(f"background:{PANEL2};border:1px solid {LINE};border-radius:7px;"
                           f"padding:5px 9px;font-size:9pt;")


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
        ys = [px for _, px in series] + ([strike] if strike else [])
        lo, hi = min(ys), max(ys)
        pad = max((hi - lo) * 0.12, 15.0)
        lo, hi = lo - pad, hi + pad
        X = lambda t: r.left() + (t - t0) / (t1 - t0) * r.width()
        Y = lambda v: r.bottom() - (v - lo) / (hi - lo) * r.height()
        p.fillRect(QRectF(QPointF(X(w1 - emax), r.top()), QPointF(X(w1 - emin), r.bottom())),
                   QColor(88, 166, 255, 26))
        p.fillRect(QRectF(QPointF(X(w1 - 60), r.top()), QPointF(X(w1), r.bottom())), QColor(227, 179, 65, 30))
        p.fillRect(QRectF(QPointF(X(w0 - 60), r.top()), QPointF(X(w0), r.bottom())), QColor(255, 255, 255, 12))
        p.setFont(QFont("Segoe UI", 8))
        for i in range(5):
            v = lo + (hi - lo) * i / 4
            y = Y(v)
            p.setPen(QPen(QColor("#20262f"), 1))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(QColor(DIM))
            p.drawText(QPointF(r.right() + 6, y + 4), f"{v:,.0f}")
        for k, name in ((w0, "open"), (w1 - emax, "calls"), (w1 - 60, "settle")):
            p.drawText(QPointF(X(k) + 3, r.bottom() + 14), name)
        if strike:
            p.setPen(QPen(QColor(ACCENT), 1.5, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(r.left(), Y(strike)), QPointF(r.right(), Y(strike)))
            tag = f"to beat {strike:,.2f}"
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(tag) + 14
            box = QRectF(r.right() - tw - 6, Y(strike) - 20, tw, 17)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(163, 113, 247, 55))
            p.drawRoundedRect(box, 8, 8)
            p.setPen(QColor("#d2b8ff"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, tag)
        last = series[-1][1]
        col = QColor(UP if (strike is None or last >= strike) else DOWN)
        path = QPainterPath(QPointF(X(series[0][0]), Y(series[0][1])))
        for t, v in series[1:]:
            path.lineTo(X(t), Y(v))
        from PySide6.QtGui import QLinearGradient
        area = QPainterPath(path)
        area.lineTo(X(series[-1][0]), r.bottom())
        area.lineTo(X(series[0][0]), r.bottom())
        area.closeSubpath()
        g = QLinearGradient(0, r.top(), 0, r.bottom())
        c0, c1 = QColor(col), QColor(col)
        c0.setAlpha(70)
        c1.setAlpha(0)
        g.setColorAt(0, c0)
        g.setColorAt(1, c1)
        p.fillPath(area, g)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(col, 2.2))
        p.drawPath(path)
        halo = QColor(col)
        halo.setAlpha(70)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(X(series[-1][0]), Y(last)), 9, 9)
        p.setBrush(col)
        p.drawEllipse(QPointF(X(series[-1][0]), Y(last)), 4.5, 4.5)
        p.setPen(QPen(QColor(DIM), 1, Qt.PenStyle.DotLine))
        xn = X(min(time.time(), t1))
        p.drawLine(QPointF(xn, r.top()), QPointF(xn, r.bottom()))


def rgba(hex_color, alpha):
    """'#2fbf71', 0.12 -> 'rgba(47,191,113,0.12)' (Qt reads 8-digit hex as #AARRGGBB)."""
    h = hex_color.lstrip("#")
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{alpha})"


def pill(text, color, filled=False):
    """Small rounded badge used in the calls tables."""
    box = QWidget()
    h = QHBoxLayout(box)
    h.setContentsMargins(0, 0, 0, 0)
    w = QLabel(text)
    w.setAlignment(Qt.AlignmentFlag.AlignCenter)
    w.setFixedHeight(20)
    w.setMinimumWidth(58)
    bg = color if filled else rgba(color, 0.14)
    fg = "#0e1116" if filled else color
    w.setStyleSheet(f"QLabel {{ background:{bg}; color:{fg}; border:1px solid {rgba(color, 0.8)}; "
                    f"border-radius:10px; padding:0 10px; font-weight:700; font-size:8pt; }}")
    h.addStretch()
    h.addWidget(w)
    h.addStretch()
    return box


class ClockRing(QWidget):
    """Countdown ring: the arc drains as the round runs. Drop-in for the old clock label:
    setText('m:ss') and setStyleSheet('...color:#hex...') drive it."""
    def __init__(self, total_sec, size=124):
        super().__init__()
        self.total = total_sec
        self.setFixedSize(size, size)
        self.text, self.color, self.secs = "--:--", ACCENT, None

    def setText(self, t):
        self.text = t
        try:
            m, s = t.split(":")
            self.secs = int(m) * 60 + int(s)
        except ValueError:
            self.secs = None
        self.update()

    def setStyleSheet(self, css):
        import re as _re
        m = _re.search(r"color:\s*(#[0-9a-fA-F]{6})", css or "")
        self.color = m.group(1) if m else ACCENT
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(8, 8, self.width() - 16, self.height() - 16)
        p.setPen(QPen(QColor("#232b36"), 9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(r, 0, 360 * 16)
        if self.secs is not None:
            frac = max(0.0, min(1.0, self.secs / float(self.total)))
            col = QColor(self.color)
            glow = QColor(col)
            glow.setAlpha(60)
            p.setPen(QPen(glow, 15, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(r, 90 * 16, int(frac * 360 * 16))
            p.setPen(QPen(col, 9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(r, 90 * 16, int(frac * 360 * 16))
        p.setPen(QColor(TEXT))
        p.setFont(QFont("Segoe UI", 21, QFont.Weight.Bold))
        p.drawText(self.rect().adjusted(0, -8, 0, -8), Qt.AlignmentFlag.AlignCenter, self.text)
        p.setPen(QColor(DIM))
        p.setFont(QFont("Segoe UI", 7, QFont.Weight.DemiBold))
        p.drawText(self.rect().adjusted(0, 30, 0, 30), Qt.AlignmentFlag.AlignCenter, "LEFT")


class GateRow(QWidget):
    """The five entry checks as rounded badges with a tick, cross or dot."""
    LABELS = ["Timing", "Volatility", "Distance", "Signals", "Edge"]
    STYLE = {"pass": (UP, "✓"), "fail": (DOWN, "✕"), "warn": (WARN, "!"), "wait": ("#3a4452", "•")}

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
            b.setText(f"{icon}  {name}")
            b.setStyleSheet(f"QLabel {{ color:{col if on else '#6b7686'}; background:{rgba(col, 0.13) if on else '#1a212b'}; "
                            f"border:1px solid {rgba(col, 0.45) if on else '#252d38'}; border-radius:11px; "
                            f"padding:4px 6px; font-size:8.5pt; font-weight:700; }}")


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
        self.setKeyboardTracking(False)           # apply when you stop typing / press Enter
        self.setToolTip("How much each paper trade uses (fee included). Changes recalculate all past calls.")
        self.setStyleSheet(f"QDoubleSpinBox {{ background:{PANEL2}; border:1px solid {LINE}; border-radius:7px; "
                           f"padding:4px 6px; font-weight:600; min-width:120px; }}")
        self.setValue(float(win.settings.get(key) or 10))
        self.valueChanged.connect(self.save)

    def save(self, v):
        st = self.win.settings
        if abs(float(st.get(self.key) or 0) - v) < 1e-9:
            return
        st[self.key] = float(v)
        try:
            write_settings(st)
        except OSError as e:
            log_error(f"stake save: {e}")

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
            p.setFont(QFont("Segoe UI", 8))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "equity curve appears after the first settled call")
            return
        lo, hi = min(v), max(v)
        if hi - lo < 1e-9:
            hi, lo = hi + 1, lo - 1
        X = lambda i: r.left() + i / (len(v) - 1) * r.width()
        Y = lambda x: r.bottom() - (x - lo) / (hi - lo) * r.height()
        p.setPen(QPen(QColor("#2d3540"), 1, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(r.left(), Y(v[0])), QPointF(r.right(), Y(v[0])))
        col = QColor(UP if v[-1] >= v[0] else DOWN)
        path = QPainterPath(QPointF(X(0), Y(v[0])))
        for i, x in enumerate(v[1:], 1):
            path.lineTo(X(i), Y(x))
        from PySide6.QtGui import QLinearGradient
        area = QPainterPath(path)
        area.lineTo(X(len(v) - 1), r.bottom())
        area.lineTo(X(0), r.bottom())
        area.closeSubpath()
        g = QLinearGradient(0, r.top(), 0, r.bottom())
        c0, c1 = QColor(col), QColor(col)
        c0.setAlpha(80)
        c1.setAlpha(0)
        g.setColorAt(0, c0)
        g.setColorAt(1, c1)
        p.fillPath(area, g)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(col, 2))
        p.drawPath(path)


class FiveMSide(QFrame):
    """5M UP/DOWN card: ask, edge from the 5M model, persistence bar (seconds the edge has held)."""
    def __init__(self, side):
        super().__init__()
        col = UP if side == "UP" else DOWN
        self.side = side
        self.setObjectName("side")
        self.setStyleSheet(f"QFrame#side {{ background:{PANEL2}; border:1px solid {LINE}; "
                           f"border-top:3px solid {col}; border-radius:10px; }}")
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(4)
        top = QHBoxLayout()
        top.addWidget(lbl(side, css="font-size:15px;font-weight:700;"))
        top.addStretch()
        self.ask = lbl("ask --", css=f"color:{DIM};")
        top.addWidget(self.ask)
        v.addLayout(top)
        self.edge = lbl("--", css="font-size:22px;font-weight:700;")
        v.addWidget(self.edge)
        self.info = lbl("", css=f"color:{DIM};font-size:9.5pt;")
        v.addWidget(self.info)
        self.persist = QFrame()
        self.persist.setFixedHeight(5)
        v.addWidget(self.persist)

    def set(self, s, need_persist):
        if not s:
            self.ask.setText("ask --")
            self.edge.setText("--")
            self.edge.setStyleSheet("font-size:22px;font-weight:700;")
            self.info.setText("")
            self.persist.setStyleSheet("background:#2d3540;border-radius:2px;")
            return
        a, e = s.get("ask"), s.get("edge")
        self.ask.setText(f"ask {fmt(a, '{:.2f}', '--')}")
        if e is None:
            self.edge.setText("--")
            self.edge.setStyleSheet("font-size:22px;font-weight:700;")
        else:
            self.edge.setText(f"{'+' if e >= 0 else ''}{e * 100:.1f}pp")
            self.edge.setStyleSheet(f"font-size:22px;font-weight:700;color:{UP if e > 0 else DOWN};")
        self.info.setText(f"model {fmt(s.get('p'), '{:.0%}', '--')} · bid {fmt(s.get('bid'), '{:.2f}', '--')} · "
                          f"fee {fmt(s.get('fee'), '{:.3f}', '--')}")
        frac = min(1.0, (s.get("persist") or 0) / max(1.0, float(need_persist or 4)))
        self.persist.setStyleSheet(
            f"background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 {LIVE},stop:{frac:.3f} {LIVE},"
            f"stop:{min(1, frac + 0.001):.3f} #2d3540,stop:1 #2d3540);border-radius:2px;")


class FiveMPanel(QWidget):
    """Live view of the 5M Poly AI engine (it keeps running as its own program)."""
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.events_seen = 0.0
        self.calls_sig = None
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(14)
        left, right = QVBoxLayout(), QVBoxLayout()
        left.setSpacing(14)
        right.setSpacing(14)
        root.addLayout(left, 135)
        root.addLayout(right, 100)

        # status strip
        bar = Card()
        bh = QHBoxLayout()
        self.status = lbl("Connecting to 5M Poly AI…", css=f"color:{DIM};")
        bh.addWidget(self.status, 1)
        self.b_start = QPushButton("Start 5M")
        self.b_start.clicked.connect(self.start_engine)
        self.b_update = QPushButton("Update 5M")
        self.b_update.clicked.connect(self.update_engine)
        self.b_restart = QPushButton("Restart 5M")
        self.b_restart.clicked.connect(lambda: self.toast(self.win.five.post("/api/restart")))
        self.b_open = QPushButton("Full 5M dashboard")
        self.b_open.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.win.five.base())))
        for b in (self.b_start, self.b_update, self.b_restart, self.b_open):
            bh.addWidget(b)
        bar.lay.addLayout(bh)
        left.addWidget(bar)

        # hero
        hero = Card()
        self.hero_card, self.hero_col = hero, None
        top = QHBoxLayout()
        top.setSpacing(18)
        cl = QVBoxLayout()
        cl.setSpacing(4)
        self.clock = ClockRing(300)
        self.win_lbl = lbl("5-minute window", css=f"color:{DIM};font-size:8.5pt;")
        self.win_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(self.clock, 0, Qt.AlignmentFlag.AlignHCenter)
        cl.addWidget(self.win_lbl)
        top.addLayout(cl)
        vr = QVBoxLayout()
        vr.setSpacing(3)
        self.verdict = lbl("--", css=f"font-size:26px;font-weight:800;color:{DIM};")
        self.reason = lbl("", css=f"color:{DIM};", wrap=True)
        self.plan = lbl("", wrap=True, css="font-size:9.5pt;")
        vr.addWidget(self.verdict)
        vr.addWidget(self.reason)
        vr.addWidget(self.plan)
        top.addLayout(vr, 1)
        hero.lay.addLayout(top)
        self.pbar = ProbBar()
        hero.lay.addWidget(self.pbar)
        bl = QHBoxLayout()
        bl.addWidget(lbl("DOWN", css=f"color:{DIM};font-size:9pt;"))
        bl.addStretch()
        self.pup = lbl("P(Up) --", css=f"color:{DIM};font-size:9pt;")
        bl.addWidget(self.pup)
        bl.addStretch()
        bl.addWidget(lbl("UP", css=f"color:{DIM};font-size:9pt;"))
        hero.lay.addLayout(bl)
        kv = QHBoxLayout()
        kv.setSpacing(10)
        self.t_spot, self.t_ptb = StatBox("BTC (settlement terms)"), StatBox("Price to beat")
        self.t_dist, self.t_atr = StatBox("Distance"), StatBox("ATR 1-min · crosses")
        for b in (self.t_spot, self.t_ptb, self.t_dist, self.t_atr):
            kv.addWidget(b)
        hero.lay.addLayout(kv)
        left.addWidget(hero)

        # sides
        bc = Card("Polymarket book & edge (5-minute)")
        sides = QHBoxLayout()
        sides.setSpacing(12)
        self.s_up, self.s_down = FiveMSide("UP"), FiveMSide("DOWN")
        sides.addWidget(self.s_up)
        sides.addWidget(self.s_down)
        bc.lay.addLayout(sides)
        self.rules = lbl("", css=f"color:{DIM};font-size:9pt;", wrap=True)
        bc.lay.addWidget(self.rules)
        left.addWidget(bc)

        # calls
        cc = Card("5M calls")
        self.tbl = QTableWidget(0, 7)
        self.tbl.setHorizontalHeaderLabels(["TIME", "CALL", "ENTRY", "MODEL", "EDGE", "LEFT", "RESULT"])
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl.verticalHeader().hide()
        self.tbl.setShowGrid(False)
        self.tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.tbl.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tbl.verticalHeader().setDefaultSectionSize(32)
        cc.lay.addWidget(self.tbl)
        left.addWidget(cc, 1)

        # paper trading (5M)
        pc = Card()
        ph = QHBoxLayout()
        ph.addWidget(lbl("5M PAPER TRADING", "cardTitle"))
        ph.addStretch()
        self.p_cfg = lbl("", css=f"color:{DIM};font-size:8.5pt;")
        ph.addWidget(self.p_cfg)
        self.stake = StakeBox(win, "PAPER5_STAKE")
        ph.addWidget(self.stake)
        rb = QPushButton("Reset")
        rb.setToolTip("Start counting 5M paper trades from now")
        rb.clicked.connect(self.reset_paper)
        ph.addWidget(rb)
        pc.lay.addLayout(ph)
        r1, r2 = QHBoxLayout(), QHBoxLayout()
        r1.setSpacing(10)
        r2.setSpacing(10)
        self.p_bal, self.p_pnl, self.p_roi = StatBox("Balance", 20), StatBox("Profit / loss", 20), StatBox("Return", 20)
        self.p_n, self.p_avg, self.p_dd = StatBox("Trades  W / L", 14), StatBox("Avg win / loss", 14), StatBox("Max drawdown", 14)
        for b in (self.p_bal, self.p_pnl, self.p_roi):
            r1.addWidget(b)
        for b in (self.p_n, self.p_avg, self.p_dd):
            r2.addWidget(b)
        pc.lay.addLayout(r1)
        pc.lay.addLayout(r2)
        self.p_spark = Sparkline()
        pc.lay.addWidget(self.p_spark)
        self.p_open = lbl("", css="font-size:9.5pt;", wrap=True)
        pc.lay.addWidget(self.p_open)
        right.addWidget(pc)

        # session
        sc = Card("5M session")
        st = QHBoxLayout()
        st.setSpacing(18)
        self.stat = {}
        for k in ("Day PnL", "W / L", "Session PnL", "Win rate"):
            col = QVBoxLayout()
            col.setSpacing(2)
            col.addWidget(lbl(k.upper(), css="color:#7d8a9c;font-size:7.5pt;font-weight:700;letter-spacing:.8px;"))
            v = lbl("--", css="font-size:20px;font-weight:700;")
            col.addWidget(v)
            st.addLayout(col)
            self.stat[k] = v
        st.addStretch()
        sc.lay.addLayout(st)
        self.guards = lbl("", css=f"color:{DIM};font-size:9pt;", wrap=True)
        sc.lay.addWidget(self.guards)
        right.addWidget(sc)

        # feeds
        fc = Card("5M price feeds")
        fr = QHBoxLayout()
        fr.setSpacing(8)
        self.chips = []
        for _ in range(4):
            c = Chip()
            c.set("--", False)
            fr.addWidget(c)
            self.chips.append(c)
        fr.addStretch()
        fc.lay.addLayout(fr)
        self.basis = lbl("", css=f"color:{DIM};font-size:9pt;", wrap=True)
        fc.lay.addWidget(self.basis)
        right.addWidget(fc)

        # activity
        ac = Card("5M activity")
        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(600)
        ac.lay.addWidget(self.log)
        right.addWidget(ac, 1)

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
        money = lambda x: f"{'+' if x >= 0 else '-'}${abs(x):,.2f}"
        self.p_bal.set(f"${r['balance']:,.2f}", None, 20)
        self.p_pnl.set(money(r["pnl"]), UP if r["pnl"] >= 0 else DOWN, 20)
        self.p_roi.set(f"{r['roi']:+.1%}", UP if r["roi"] >= 0 else DOWN, 20)
        self.p_n.set(f"{r['n']}   {r['wins']} / {r['losses']}", None, 14)
        aw, al = r["avg_win"], r["avg_loss"]
        self.p_avg.set(f"{money(aw) if aw is not None else '--'} / {money(al) if al is not None else '--'}", None, 14)
        self.p_dd.set(f"-${r['max_dd']:,.2f}" if r["max_dd"] else "$0.00", DOWN if r["max_dd"] else None, 14)
        self.p_spark.set(r["equity"])
        since = st.get("PAPER5_START")
        self.stake.sync()
        self.p_cfg.setText("5M's own exits"
                           + (f" · since {since[5:16].replace('T', ' ')}" if since else ""))
        o = r["open"]
        if o:
            col = UP if o["unreal"] >= 0 else DOWN
            self.p_open.setText(
                f"<b>Open:</b> <span style='color:{UP if o['dir'] == 'UP' else DOWN};font-weight:700'>{o['dir']}</span> "
                f"{o['qty']:.2f} @ {o['ask']:.2f} (cost ${o['cost']:.2f}) · now {o['mark']:.2f} · "
                f"<span style='color:{col}'>{money(o['unreal'])}</span> · if it wins {money(o['if_win'])}")
        elif not self.win.five.settles():
            self.p_open.setText(f"<span style='color:{DIM}'>No settled 5M calls found in "
                                f"{os.path.join(self.win.five.folder, 'calls_5m.csv')}</span>")
        else:
            last = r["trades"][-1] if r["trades"] else None
            self.p_open.setText(f"<span style='color:{DIM}'>Last: {last['dir']} {money(last['pnl'])}</span>" if last
                                else "")

    def toast(self, msg):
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
            self.b_start.setVisible(True)
            if not s:
                return
        else:
            mode = s.get("mode", "")
            upd = s.get("update") or {}
            ready = upd.get("ready")
            self.status.setText(
                f"<span style='color:{UP}'>&#9679;</span> 5M Poly AI {s.get('version', '')} running · "
                f"{'<b style=\"color:' + DOWN + '\">LIVE TRADING</b>' if mode == 'LIVE_TRADE' else 'call only'} · "
                f"{'update ' + str(ready) + ' ready' if ready else (upd.get('state') or '')}")
            self.b_start.setVisible(False)
            self.b_update.setText(f"Update 5M to {ready}" if ready else "Check 5M update")
        w = live.get("window") or {}
        off = s.get("clock_offset") or 0.0
        left = max(0.0, (w.get("end") or 0) - (time.time() + off)) if w.get("end") else None
        if left is not None:
            self.clock.setText(f"{int(left)//60}:{int(left)%60:02d}")
            tmax = (s.get("settings") or {}).get("TAU_MAX", 150)
            tmin = (s.get("settings") or {}).get("TAU_MIN", 20)
            self.clock.setStyleSheet("color:" + (LIVE if tmin <= left <= tmax else (WARN if left <= 60 else ACCENT)) + ";")
            tt = lambda x: datetime.fromtimestamp(x).strftime("%I:%M %p").lstrip("0")
            self.win_lbl.setText(f"{tt(w['start'])} – {tt(w['end'])}" if w.get("start") else "")
        v = live.get("verdict") or "--"
        vcol = (UP if "UP" in v else DOWN) if v.startswith("CALLED") else \
               (LIVE if v.startswith("WATCHING") else (WARN if v in ("NO TRADE", "WAITING FOR DATA") else DIM))
        self.verdict.setText(v)
        self.verdict.setStyleSheet(f"font-size:28px;font-weight:800;color:{vcol};")
        tint = vcol if (v.startswith("CALLED") or v.startswith("WATCHING")) else None
        if tint != self.hero_col:
            self.hero_col = tint
            self.hero_card.setStyleSheet(
                f"QFrame#card {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {rgba(tint, 0.18)}, "
                f"stop:0.5 #18202a, stop:1 #141a22); border:1px solid {rgba(tint, 0.5)}; border-radius:14px; }}"
                if tint else "")
        self.reason.setText(live.get("reason") or "")
        calls = s.get("calls") or []
        cur = calls[0] if calls and calls[0].get("slug") == w.get("slug") else None
        self.plan.setText(f"<span style='color:{LIVE}'>{cur.get('plan')}</span>" if cur and cur.get("plan") else "")
        m = live.get("model") or {}
        pu = m.get("p_up")
        self.pbar.set(pu)
        self.pup.setText(f"P(Up) {pu:.0%}" if pu is not None else "P(Up) --")
        spot, ptb = live.get("spot"), w.get("ptb")
        self.t_spot.set(fmt(spot, "{:,.2f}", "--"))
        self.t_ptb.set(fmt(ptb, "{:,.2f}", "--") + ("" if w.get("ptb_source") in ("official", "") or not ptb else " est."),
                       WARN if ptb and w.get("ptb_source") not in ("official", "") else None)
        d = (spot - ptb) if spot and ptb else None
        self.t_dist.set(fmt(d, "{:+,.2f}", "--"), (UP if d >= 0 else DOWN) if d is not None else None)
        self.t_atr.set(f"${live.get('atr', 0):,.0f} · {w.get('crosses', 0)}")
        sides = live.get("sides") or {}
        need = (s.get("settings") or {}).get("PERSIST_SECONDS", 4)
        self.s_up.set(sides.get("UP"), need)
        self.s_down.set(sides.get("DOWN"), need)
        cfg = s.get("settings") or {}
        self.rules.setText(f"Calls need edge ≥ {cfg.get('MIN_EDGE', 0) * 100:.0f}pp held {need}s, price "
                           f"${cfg.get('PRICE_MIN', 0):.2f}–${cfg.get('PRICE_MAX', 0):.2f}, between "
                           f"{cfg.get('TAU_MAX', 0)}s and {cfg.get('TAU_MIN', 0)}s left")
        sess = s.get("session") or {}
        wv, lv = sess.get("wins", 0), sess.get("losses", 0)
        money = lambda x: f"{'+' if x >= 0 else '-'}${abs(x):.2f}"
        dp, sp = s.get("day_pnl") or 0.0, sess.get("pnl") or 0.0
        self.stat["Day PnL"].setText(money(dp))
        self.stat["Day PnL"].setStyleSheet(f"font-size:18px;font-weight:700;color:{UP if dp >= 0 else DOWN};")
        self.stat["W / L"].setText(f"{wv} / {lv}")
        self.stat["Session PnL"].setText(money(sp))
        self.stat["Session PnL"].setStyleSheet(f"font-size:18px;font-weight:700;color:{UP if sp >= 0 else DOWN};")
        self.stat["Win rate"].setText(f"{wv / (wv + lv):.1%}" if wv + lv else "--")
        pm = s.get("pm") or {}
        self.guards.setText(f"${cfg.get('MAX_RISK_PER_TRADE', 0):.2f}/trade · daily stop "
                            f"${abs(cfg.get('DAILY_LOSS_LIMIT', 0)):.0f} · losses in a row {s.get('consec_losses', 0)}"
                            + (" · <b style='color:#f0565b'>daily stop hit</b>" if s.get("breaker") else "")
                            + (f" · Polymarket limits today {pm.get('blocks_today')}" if pm.get("blocks_today") else ""))
        for chip, fd in zip(self.chips, live.get("feeds") or []):
            chip.set(f"{fd.get('name', '').capitalize()} {fmt(fd.get('mid'), '{:,.2f}', '--')}", fd.get("healthy"))
        self.basis.setText(f"Basis {live.get('basis_src', '')} {fmt(live.get('basis'), '{:+.2f}', '')} · "
                           f"feeds {live.get('feed_status', '')}")
        self.fill_calls(calls)
        self.fill_log(s.get("events") or [])
        try:
            self.refresh_paper(s, calls, w.get("slug"), sides)
        except Exception as exc:  # noqa: BLE001
            log_error(f"5M paper: {exc}")

    def fill_calls(self, calls):
        sig = tuple((c.get("id"), c.get("status")) for c in calls[:20])
        if sig == self.calls_sig:
            return
        self.calls_sig = sig
        self.tbl.setRowCount(len(calls[:20]))
        for i, c in enumerate(calls[:20]):
            res = c.get("status") or ""
            pnl = c.get("pnl")
            vals = [datetime.fromtimestamp(c.get("t", 0)).strftime("%I:%M %p").lstrip("0"), c.get("side", ""),
                    fmt(c.get("entry"), "{:.2f}", "--"), fmt(c.get("p"), "{:.0%}", "--"),
                    fmt(c.get("edge"), "{:+.3f}", "--"), f"T-{c.get('tau', '')}s",
                    res + (f" {pnl:+.2f}" if isinstance(pnl, (int, float)) else "")]
            for j, val in enumerate(vals):
                self.tbl.removeCellWidget(i, j)
                if j == 1:
                    self.tbl.setItem(i, j, QTableWidgetItem(""))
                    self.tbl.setCellWidget(i, j, pill(str(val), UP if c.get("side") == "UP" else DOWN))
                elif j == 6:
                    self.tbl.setItem(i, j, QTableWidgetItem(""))
                    win_ = res.startswith("WIN")
                    loss_ = res.startswith("LOSS")
                    rc = UP if win_ else (DOWN if loss_ else LIVE)
                    self.tbl.setCellWidget(i, j, pill(str(val).upper(), rc, filled=win_ or loss_))
                else:
                    self.tbl.setItem(i, j, QTableWidgetItem(str(val)))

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
        ("MAX_ENTRY_PRICE", "Max contract price for a call ($)", "float", (0.05, 0.99, 0.01, 2)),
        ("EVAL_MAX_SEC_LEFT", "Start calling at (seconds left)", "int", (66, 840)),
        ("EVAL_MIN_SEC_LEFT", "Stop calling at (seconds left)", "int", (60, 600)),
        ("Z_MODEL", "Probability model", "choice", ["spec", "averaged"]),
    ],
    "Trading": [
        ("DRY_RUN", "Dry run - signals only, never trade", "bool", None),
        ("LIVE_EXECUTION", "Live execution - place real limit orders", "bool", None),
        ("MAX_RISK_PER_TRADE", "Max $ per trade", "float", (0.1, 100, 0.5, 2)),
        ("MAX_DAILY_LOSS", "Daily loss stop ($)", "float", (1, 1000, 1, 2)),
        ("TAKE_STRONG_WITH_MARKETABLE_LIMIT", "STRONG calls: buy at the ask (limit, IOC)", "bool", None),
        ("MAKER_ONLY_ORDERS_FOR_PRICED_IN", "Priced-in calls: rest a post-only bid", "bool", None),
        ("SHORT_PRICE_IN_LONG_TERMS", "Down orders priced in Yes terms", "bool", None),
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
        ("ALERT_EXIT", "Alert when the advisor says EXIT EARLY", "bool", None),
        ("ALERT_RESULTS", "Alert with each call's result", "bool", None),
        ("SOUND", "Play a sound on alerts", "bool", None),
    ],
    "Paper": [
        ("PAPER_BANKROLL", "Starting balance ($)", "float", (1, 1_000_000, 50, 2)),
        ("PAPER_STAKE", "Amount per call ($, includes fee)", "float", (1, 100_000, 5, 2)),
        ("PAPER_TAKE", "Which calls to take", "choice", ["all calls", "STRONG only"]),
        ("PAPER_EXITS", "How to exit", "choice", ["hold to settlement", "follow EXIT EARLY advice"]),
    ],
    "Phone": [
        ("PHONE_ENABLED", "Phone dashboard (view-only page served from this PC)", "bool", None),
        ("PHONE_PORT", "Port", "int", (1024, 65535)),
    ],
    "5M": [
        ("FIVE_M_ENABLED", "Show 5M Poly AI in this app", "bool", None),
        ("FIVE_M_AUTOSTART", "Start the 5M engine automatically if it isn't running", "bool", None),
        ("ALERT_5M", f"Alert on 5M calls (sound, {'Mac' if IS_MAC else 'Windows'}, phone)", "bool", None),
        ("FIVE_M_DIR", "5M Poly AI folder (blank = the built-in one)" if IS_MAC else "5M Poly AI folder (blank = Documents\\Trading\\5M Poly AI)", "str", None),
        ("PAPER5_BANKROLL", "5M paper: starting balance ($)", "float", (1, 1_000_000, 50, 2)),
        ("PAPER5_STAKE", "5M paper: amount per call ($, includes fee)", "float", (1, 100_000, 5, 2)),
    ],
    "App": [
        ("CHECK_UPDATES", "Check GitHub for updates", "bool", None),
        ("AUTO_INSTALL_UPDATES", "Install updates automatically (between calls)", "bool", None),
        ("UPDATE_REPO", "Update source (owner/repo; blank = built-in)", "str", None),
        ("KEEP_IN_TRAY", f"Keep running in the {'menu bar' if IS_MAC else 'system tray'} when closed", "bool", None),
        ("RESEARCH_LOG", "Save research data so the strategy can be improved (recommended)", "bool", None),
    ],
}


class SettingsDialog(QDialog):
    def __init__(self, parent, settings: dict):
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} - Settings")
        self.setMinimumWidth(560)
        self.settings = dict(settings)
        self.widgets = {}
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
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
                              "in settings. Trading still needs 'Dry run' off AND 'Live execution' on.")
                note.setWordWrap(True)
                note.setObjectName("dim")
                form.addRow(note)
            if tab == "Alerts":
                note = QLabel("<b>Phone setup:</b> install the free <b>ntfy</b> app, tap +, enter the "
                              "topic above, Subscribe. Then tick the box and press Send test.")
                note.setWordWrap(True)
                form.addRow(note)
                test = QPushButton("Send test notification")
                test.clicked.connect(self.send_test)
                form.addRow(test)
            if tab == "Phone":
                links = self.parent().phone_links() if self.parent() else []
                txt = ("<br>".join(f"<b>{n}:</b> <a style='color:{LIVE}' href='{u}'>{u}</a>" for n, u in links)
                       or "No network address found.")
                ll = QLabel(txt)
                ll.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
                ll.setOpenExternalLinks(True)
                ll.setWordWrap(True)
                form.addRow(ll)
                how = QLabel("<b>From work (anywhere):</b> install free <b>Tailscale</b> on this computer and your phone "
                             "and sign in to the same account on both. Then use the Tailscale link.<br>"
                             "<b>At home on Wi-Fi:</b> the Wi-Fi link works without Tailscale.<br>"
                             "Keep the link private: its key is what lets a device see the page. "
                             + ("If your Mac asks to allow incoming connections, choose <b>Allow</b>." if IS_MAC else
                                "If Windows asks to allow network access, choose <b>Private networks</b>."))
                how.setWordWrap(True)
                how.setObjectName("dim")
                form.addRow(how)
                send = QPushButton("Send link to my phone (ntfy)")
                send.clicked.connect(self.send_phone_link)
                form.addRow(send)
                copyb = QPushButton("Copy link")
                copyb.clicked.connect(lambda: QApplication.clipboard().setText(links[0][1]) if links else None)
                form.addRow(copyb)
            if tab == "App":
                info = QLabel(f"Version {APP_VERSION} (engine {eng.BOT_VERSION})<br>"
                              f"Data folder: {DATA_DIR}")
                info.setObjectName("dim")
                info.setWordWrap(True)
                form.addRow(info)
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

    def send_phone_link(self):
        v = self.values()
        links = self.parent().phone_links() if self.parent() else []
        if not links:
            QMessageBox.warning(self, "Phone", "No network address found for this PC.")
            return
        body = "\n".join(f"{n}: {u}" for n, u in links)
        ok, msg = send_push(v["NTFY_SERVER"], v["NTFY_TOPIC"], "15M Poly AI - phone dashboard link",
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
        if problems:
            QMessageBox.warning(self, APP_NAME, "\n".join(problems))
            return
        going_live = (not v["DRY_RUN"] and v["LIVE_EXECUTION"] and
                      not (not self.settings.get("DRY_RUN") and self.settings.get("LIVE_EXECUTION")))
        if going_live:
            msg = (f"Turn on LIVE trading?\n\nThe app will place real orders on Polymarket US: "
                   f"up to ${v['MAX_RISK_PER_TRADE']:.2f} per trade, one per round, and it stops "
                   f"for the day after a ${v['MAX_DAILY_LOSS']:.2f} loss.")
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

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(f"{APP_NAME} - Round history")
        self.resize(1100, 560)
        lay = QVBoxLayout(self)
        self.only_calls = QCheckBox("Show calls only")
        self.only_calls.setChecked(True)
        self.only_calls.toggled.connect(self.fill)
        top = QHBoxLayout()
        top.addWidget(self.only_calls)
        top.addStretch()
        openb = QPushButton("Open CSV")
        openb.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(eng.CSV_PATH)))
        top.addWidget(openb)
        lay.addLayout(top)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels([c.replace("_", " ") for c in self.COLS])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lay.addWidget(self.table)
        self.fill()

    def fill(self):
        rows = [r for r in reversed(list(eng.HISTORY))
                if not self.only_calls.isChecked() or r.get("direction")]
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for j, c in enumerate(self.COLS):
                it = QTableWidgetItem(str(r.get(c, "")))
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
        self.resize(1500, 960)
        self.quitting = False
        self.started_at = time.time()
        self.events_seen = ""
        self.update_info = None
        self.update_path = None
        self.downloading = False
        self.install_when_ready = False

        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- header (5M style)
        hdr = QFrame()
        hdr.setObjectName("header")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(16, 10, 16, 10)
        hl.setSpacing(12)
        hl.addWidget(lbl(f"<span style='color:{ACCENT}'>15M + 5M</span> Poly AI",
                         css="font-size:17px;font-weight:700;letter-spacing:.3px;"))
        hl.addWidget(lbl(f"v{APP_VERSION}", css=f"color:{DIM};font-size:9pt;"))
        self.mode_lbl = lbl("CALL ONLY")
        hl.addWidget(self.mode_lbl)
        hl.addStretch()
        self.upd_lbl = lbl("", css=f"color:{DIM};font-size:9pt;")
        hl.addWidget(self.upd_lbl)
        self.update_btn = QPushButton("Check for update")
        self.update_btn.setObjectName("update")
        self.update_btn.clicked.connect(self.on_update_button)
        hl.addWidget(self.update_btn)
        for text, fn in (("History", self.open_history), ("Settings", self.open_settings)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            hl.addWidget(b)
        outer.addWidget(hdr)

        # ---- tabs: 15-minute (this app's engine) and 5-minute (5M Poly AI)
        from PySide6.QtWidgets import QStackedWidget
        tabbar = QFrame()
        tabbar.setStyleSheet(f"background:{BG};")
        tb = QHBoxLayout(tabbar)
        tb.setContentsMargins(16, 10, 16, 0)
        tb.setSpacing(8)
        self.tab_btns = []
        for i, name in enumerate(("15-MINUTE", "5-MINUTE")):
            b = QPushButton(name)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=i: self.show_tab(k))
            tb.addWidget(b)
            self.tab_btns.append(b)
        tb.addStretch()
        outer.addWidget(tabbar)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        page15 = QWidget()
        self.stack.addWidget(page15)
        main = QHBoxLayout(page15)
        main.setContentsMargins(16, 14, 16, 14)
        main.setSpacing(14)
        left = QVBoxLayout()
        left.setSpacing(14)
        right = QVBoxLayout()
        right.setSpacing(14)
        main.addLayout(left, 135)
        main.addLayout(right, 100)

        # ---- hero
        hero = Card()
        self.hero_card = hero
        self.hero_col = None
        top = QHBoxLayout()
        top.setSpacing(18)
        cl = QVBoxLayout()
        cl.setSpacing(4)
        self.count_lbl = ClockRing(900)
        self.round_lbl = lbl("window", css=f"color:{DIM};font-size:8.5pt;")
        self.round_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(self.count_lbl, 0, Qt.AlignmentFlag.AlignHCenter)
        cl.addWidget(self.round_lbl)
        top.addLayout(cl)
        vr = QVBoxLayout()
        vr.setSpacing(3)
        self.call_big = lbl("STARTING", css=f"font-size:26px;font-weight:800;letter-spacing:.5px;color:{DIM};")
        self.call_sub = lbl("", css=f"color:{DIM};", wrap=True)
        self.advisor_lbl = lbl("", wrap=True)
        vr.addWidget(self.call_big)
        vr.addWidget(self.call_sub)
        vr.addWidget(self.advisor_lbl)
        top.addLayout(vr, 1)
        hero.lay.addLayout(top)
        self.pbar = ProbBar()
        hero.lay.addWidget(self.pbar)
        bl = QHBoxLayout()
        bl.addWidget(lbl("DOWN", css=f"color:{DIM};font-size:9pt;"))
        bl.addStretch()
        self.pup_lbl = lbl("P(Up) --", css=f"color:{DIM};font-size:9pt;")
        bl.addWidget(self.pup_lbl)
        bl.addStretch()
        bl.addWidget(lbl("UP", css=f"color:{DIM};font-size:9pt;"))
        hero.lay.addLayout(bl)
        kv = QHBoxLayout()
        kv.setSpacing(10)
        self.box_spot = StatBox("BTC (settlement terms)")
        self.box_ptb = StatBox("Price to beat")
        self.box_dist = StatBox("Distance")
        self.box_sig = StatBox("σ 1-min  ·  Z")
        for b in (self.box_spot, self.box_ptb, self.box_dist, self.box_sig):
            kv.addWidget(b)
        hero.lay.addLayout(kv)
        self.gates = GateRow()
        hero.lay.addWidget(self.gates)
        self.slug_lbl = lbl("searching for market…", css=f"color:{DIM};font-size:8.5pt;")
        hero.lay.addWidget(self.slug_lbl)
        left.addWidget(hero)

        # ---- book & edge
        bc = Card("Polymarket book & edge")
        sides = QHBoxLayout()
        sides.setSpacing(12)
        self.side_up, self.side_down = SideCard("UP"), SideCard("DOWN")
        sides.addWidget(self.side_up)
        sides.addWidget(self.side_down)
        bc.lay.addLayout(sides)
        self.book_lbl = lbl("", css=f"color:{DIM};font-size:9pt;")
        bc.lay.addWidget(self.book_lbl)
        left.addWidget(bc)

        # ---- chart
        cc = Card("BTC vs price to beat")
        self.chart = PriceChart()
        cc.lay.addWidget(self.chart)
        left.addWidget(cc, 1)

        # ---- calls
        calls = Card("Calls")
        self.calls_tbl = QTableWidget(0, 7)
        self.calls_tbl.setHorizontalHeaderLabels(["TIME", "CALL", "ENTRY", "MODEL", "EDGE", "LEFT", "RESULT"])
        self.calls_tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.calls_tbl.verticalHeader().hide()
        self.calls_tbl.setShowGrid(False)
        self.calls_tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.calls_tbl.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.calls_tbl.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.calls_tbl.setMinimumHeight(150)
        self.calls_tbl.verticalHeader().setDefaultSectionSize(32)
        calls.lay.addWidget(self.calls_tbl)
        left.addWidget(calls, 1)
        self.calls_sig = None

        # ---- paper trading
        pc = Card()
        ph = QHBoxLayout()
        ph.addWidget(lbl("PAPER TRADING", "cardTitle"))
        ph.addStretch()
        self.paper_cfg = lbl("", css=f"color:{DIM};font-size:8.5pt;")
        ph.addWidget(self.paper_cfg)
        self.stake = StakeBox(self, "PAPER_STAKE")
        ph.addWidget(self.stake)
        rb = QPushButton("Reset")
        rb.setToolTip("Start counting from now with the starting balance")
        rb.clicked.connect(self.reset_paper)
        ph.addWidget(rb)
        pc.lay.addLayout(ph)
        prow = QHBoxLayout()
        prow.setSpacing(10)
        self.p_bal = StatBox("Balance", big=20)
        self.p_pnl = StatBox("Profit / loss", big=20)
        self.p_roi = StatBox("Return", big=20)
        for b in (self.p_bal, self.p_pnl, self.p_roi):
            prow.addWidget(b)
        pc.lay.addLayout(prow)
        prow2 = QHBoxLayout()
        prow2.setSpacing(10)
        self.p_n = StatBox("Trades  W / L", big=14)
        self.p_avg = StatBox("Avg win / loss", big=14)
        self.p_dd = StatBox("Max drawdown", big=14)
        for b in (self.p_n, self.p_avg, self.p_dd):
            prow2.addWidget(b)
        pc.lay.addLayout(prow2)
        self.p_spark = Sparkline()
        pc.lay.addWidget(self.p_spark)
        self.p_open = lbl("", css="font-size:9.5pt;", wrap=True)
        pc.lay.addWidget(self.p_open)
        right.addWidget(pc)

        # ---- today
        today = Card("Today")
        st = QHBoxLayout()
        st.setSpacing(18)
        self.stat = {}
        for k in ("Day PnL", "W / L", "Total PnL", "Win rate"):
            col = QVBoxLayout()
            col.setSpacing(2)
            col.addWidget(lbl(k.upper(), css="color:#7d8a9c;font-size:7.5pt;font-weight:700;letter-spacing:.8px;"))
            v = lbl("--", css="font-size:20px;font-weight:700;")
            col.addWidget(v)
            st.addLayout(col)
            self.stat[k] = v
        st.addStretch()
        today.lay.addLayout(st)
        self.guards_lbl = lbl("", css=f"color:{DIM};font-size:9pt;", wrap=True)
        today.lay.addWidget(self.guards_lbl)
        right.addWidget(today)

        # ---- feeds & drivers
        fc = Card("Price feeds")
        fr = QHBoxLayout()
        fr.setSpacing(8)
        self.chips = []
        for _ in range(3):
            c = Chip()
            c.set("--", False)
            fr.addWidget(c)
            self.chips.append(c)
        fr.addStretch()
        fc.lay.addLayout(fr)
        self.basis_lbl = lbl("", css=f"color:{DIM};font-size:9pt;")
        fc.lay.addWidget(self.basis_lbl)
        dr = QHBoxLayout()
        dr.setSpacing(8)
        self.drv = {}
        for k in ("Momentum 60s", "EMA 9/21", "PM imbalance", "Strike crosses", "Signals"):
            b = StatBox(k, big=14)
            dr.addWidget(b)
            self.drv[k] = b
        fc.lay.addLayout(dr)
        right.addWidget(fc)

        # ---- activity
        ac = Card("Activity")
        self.events = QPlainTextEdit()
        self.events.setObjectName("log")
        self.events.setReadOnly(True)
        self.events.setMaximumBlockCount(600)
        ac.lay.addWidget(self.events)
        right.addWidget(ac, 1)

        # ---- 5M Poly AI tab
        if IS_MAC and self.settings.get("FIVE_M_DIR") and not os.path.isabs(self.settings["FIVE_M_DIR"]):
            self.settings["FIVE_M_DIR"] = ""      # a Windows path, from a copied settings.json
        self.five = five_m.FiveM(self.settings.get("FIVE_M_DIR") or five_m.default_dir(str(DATA_DIR)),
                                 on_call=self.on_5m_call, on_result=self.on_5m_result)
        self.five_panel = FiveMPanel(self)
        self.stack.addWidget(self.five_panel)
        self.five_autostarted = 0.0
        if self.settings.get("FIVE_M_ENABLED", True):
            self.five.start()
        self.show_tab(0)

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

    # ---------- refresh ----------
    def refresh(self):
        now = time.time()
        self.refresh_events()
        try:
            self.five_tick()
            if self.stack.currentIndex() == 1:
                self.five_panel.refresh()
            fv = ((self.five.state or {}).get("live") or {}).get("verdict", "") if self.five.ok else "offline"
            f5c = (UP if "UP" in fv else DOWN) if fv.startswith("CALLED") else (LIVE if fv.startswith("WATCH") else DIM)
            s0 = eng.SNAPSHOT or {}
            v15 = (f"{'STRONG' if s0.get('call_kind') == 'STRONG' else 'HIGH-PROB'} {s0['call_dir']}"
                   if s0.get("call_dir") else ("HEADS-UP" if s0.get("headsup") else ""))
            c15 = (UP if s0.get("call_dir") == "UP" else DOWN) if s0.get("call_dir") else (LIVE if v15 else ACCENT)
            self.style_tabs(v15, c15, fv, f5c)
        except Exception as exc:  # noqa: BLE001
            log_error(f"5M tab: {exc}")
        s = eng.SNAPSHOT
        live = bool(s.get("live")) if s else False
        if live:
            self.mode_lbl.setText("LIVE")
            self.mode_lbl.setStyleSheet("color:#fff;background:#8b1d22;border:1px solid #c53030;"
                                        "border-radius:11px;padding:3px 9px;font-size:9pt;font-weight:600;")
        else:
            self.mode_lbl.setText("CALL ONLY")
            self.mode_lbl.setStyleSheet(f"color:{LIVE};border:1px solid #1f4a7a;border-radius:11px;"
                                        "padding:3px 9px;font-size:9pt;font-weight:600;")
        t = lambda ts: datetime.fromtimestamp(ts).strftime("%I:%M %p").lstrip("0")
        if not s:
            w0, w1 = eng.window_bounds(now)
            sec_left = w1 - now
            self.count_lbl.setText(f"{int(sec_left)//60}:{int(sec_left)%60:02d}")
            self.round_lbl.setText(f"{t(w0)} – {t(w1)}")
            waited = int(now - self.started_at)
            self.call_big.setText("STARTING")
            self.call_sub.setText(f"Connecting to price feeds and Polymarket… ({waited}s)"
                                  + ("  Taking longer than usual - see Activity." if waited > 20 else ""))
            return
        sec_left = max(0, s["w_end"] - now)
        emax, emin = s.get("eval_max", 240), s.get("eval_min", 65)
        in_eval = emin <= sec_left <= emax
        self.count_lbl.setText(f"{int(sec_left)//60}:{int(sec_left)%60:02d}")
        self.count_lbl.setStyleSheet("color:" + (LIVE if in_eval else (WARN if sec_left <= 60 else ACCENT)) + ";")
        self.round_lbl.setText(f"{t(s['w_start'])} – {t(s['w_end'])}"
                               + ("\ncalls open" if in_eval else ""))
        self.slug_lbl.setText(s.get("slug") or "searching for market…")

        # verdict
        cd, kind, call = s.get("call_dir"), s.get("call_kind"), s.get("call") or {}
        if cd:
            col = (UP if cd == "UP" else DOWN) if kind == "STRONG" else WARN
            head = f"{'STRONG BUY' if kind == 'STRONG' else 'HIGH-PROB'} {cd}"
            sub = (f"Entry {fmt(call.get('ask_price'), '{:.2f}')}  ·  model {fmt(call.get('model_prob'), '{:.1%}')}"
                   f"  ·  edge {fmt(call.get('net_edge'), '{:+.3f}')}  ·  called at T-{call.get('seconds_left', '?')}s")
            if kind != "STRONG":
                sub += "<br>Market already priced in: maker (resting bid) only, no taker edge."
            adv = s.get("advisor") or ""
            acol = DOWN if adv.startswith("EXIT") else UP
            self.advisor_lbl.setText(f"<span style='color:{acol};font-weight:700'>{adv}</span>" if adv else "")
        else:
            reason = s.get("skip_reason") or ""
            col, head = DIM, ("NO CALL" if s.get("state") == "SKIP" else "WAITING")
            if reason == "OUTSIDE_TIMING_WINDOW" and sec_left > emax:
                head, sub = "WAITING", f"Calls open at {emax//60}:{emax%60:02d} left (in {int(sec_left - emax)}s)"
            elif reason == "OUTSIDE_TIMING_WINDOW":
                head, sub = "NO CALL", "Call window closed for this round"
            else:
                sub = reason.replace("_", " ").lower().capitalize() if reason else ""
                if head == "NO CALL":
                    col = WARN
            hu = s.get("headsup") or ""
            if hu:
                head, col, sub = f"HEADS-UP {hu.split()[0]}", LIVE, hu
            self.advisor_lbl.setText("")
        stale = now - (s.get("ts") or now)
        if stale > 10:
            sub = (f"<span style='color:{DOWN};font-weight:700'>Engine not responding "
                   f"(last update {int(stale)}s ago) - see Activity / app_errors.log</span><br>") + sub
        self.call_big.setText(head)
        self.call_big.setStyleSheet(f"font-size:28px;font-weight:800;letter-spacing:.5px;color:{col};")
        tint = col if (cd or (s.get("headsup") and not cd)) else None
        if tint != self.hero_col:
            self.hero_col = tint
            if tint:
                self.hero_card.setStyleSheet(
                    f"QFrame#card {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {rgba(tint, 0.20)}, "
                    f"stop:0.5 #18202a, stop:1 #141a22); border:1px solid {rgba(tint, 0.55)}; border-radius:14px; }}")
            else:
                self.hero_card.setStyleSheet("")
        self.call_sub.setText(sub)
        self.gates.set(s.get("gates") or ["wait"] * 5)

        # probability bar + tiles
        z = s.get("z")
        p_up = eng.phi(z) if z is not None else None
        self.pbar.set(p_up)
        self.pup_lbl.setText(f"P(Up) {p_up:.0%}" if p_up is not None else "P(Up) --")
        strike, spot = s.get("strike"), s.get("spot")
        self.box_spot.set(fmt(spot, "{:,.2f}", "--"))
        stype = s.get("strike_type") or ""
        self.box_ptb.set(fmt(strike, "{:,.2f}", "--") + ("" if stype == "OFFICIAL" or not strike else "  est."),
                         WARN if strike and stype != "OFFICIAL" else None)
        dist = (spot - strike) if (spot and strike) else None
        self.box_dist.set(fmt(dist, "{:+,.2f}", "--"), (UP if dist >= 0 else DOWN) if dist is not None else None)
        sig = s.get("sigma_1m")
        self.box_sig.set(f"${sig:,.0f}  ·  {z:+.2f}" if sig is not None and z is not None else
                         (f"${sig:,.0f}" if sig is not None else "--"))

        # sides
        bk = s.get("book") or {}
        bid, ask = bk.get("bid"), bk.get("ask")
        self.side_up.set(ask, bid, p_up)
        self.side_down.set(round(1 - bid, 4) if bid is not None else None,
                           round(1 - ask, 4) if ask is not None else None,
                           (1 - p_up) if p_up is not None else None)
        if s.get("book_live"):
            feed = f"<span style='color:{UP}'>&#9679;</span> live order book (instant)"
        elif bk:
            age = bk.get("age")
            feed = f"<span style='color:{WARN}'>&#9679;</span> order book polled" + (f" {age:.0f}s ago" if age is not None else "")
        else:
            feed = "no order book yet"
        spread = bk.get("spread")
        self.book_lbl.setText(f"{feed}  ·  spread {fmt(spread, '{:.2f}', '--')}  ·  "
                              f"{(bk.get('state') or '').replace('MARKET_STATE_', '').lower()}")

        # today
        wr, pp, dp = s.get("win_rate"), s.get("paper_pnl", 0.0), s.get("day_pnl", 0.0)
        money = lambda x: f"{'+' if x >= 0 else '-'}${abs(x):.2f}"
        self.stat["Day PnL"].setText(money(dp))
        self.stat["Day PnL"].setStyleSheet(f"font-size:18px;font-weight:700;color:{UP if dp >= 0 else DOWN};")
        self.stat["W / L"].setText(f"{s.get('wins', 0)} / {s.get('losses', 0)}")
        self.stat["Total PnL"].setText(money(pp))
        self.stat["Total PnL"].setStyleSheet(f"font-size:18px;font-weight:700;color:{UP if pp >= 0 else DOWN};")
        self.stat["Win rate"].setText(fmt(wr, "{:.1%}", "--"))
        self.guards_lbl.setText(
            f"Mode: {'LIVE trading' if live else 'call only (no orders)'}  ·  needs model ≥ "
            f"{s.get('min_p', 0.78):.0%}, price ≤ ${eng.MAX_ENTRY_PRICE:.2f}, edge ≥ "
            f"{s.get('min_edge', 0.04) * 100:.0f}pp for STRONG  ·  "
            f"API key: {'found' if s.get('authed') else 'not set'}")

        # feeds + drivers
        for chip, f in zip(self.chips, s.get("feed_list") or []):
            chip.set(f"{f['name']} {fmt(f.get('price'), '{:,.2f}', '--')}", f.get("healthy"))
        prices = [f["price"] for f in (s.get("feed_list") or []) if f.get("healthy") and f.get("price")]
        if len(prices) >= 2:
            self.basis_lbl.setText(f"Median of {len(prices)} exchanges stands in for CF Benchmarks BRTI  ·  "
                                   f"spread between exchanges ${max(prices) - min(prices):,.2f}")
        d = s.get("drivers") or {}
        mom, emad, imb, cr = d.get("mom"), d.get("ema"), d.get("imb"), d.get("crosses")
        self.drv["Momentum 60s"].set(fmt(mom, "{:+,.0f}", "--"), (UP if mom >= 0 else DOWN) if mom is not None else None, 14)
        self.drv["EMA 9/21"].set(fmt(emad, "{:+,.1f}", "--"), (UP if emad >= 0 else DOWN) if emad is not None else None, 14)
        self.drv["PM imbalance"].set(fmt(imb, "{:+.2f}", "--"), (UP if imb >= 0 else DOWN) if imb is not None else None, 14)
        self.drv["Strike crosses"].set(str(cr) if cr is not None else "--",
                                       (DOWN if cr > 4 else None) if cr is not None else None, 14)
        self.drv["Signals"].set((s.get("signals") or "--").split(" ")[-1].strip("()") or "--", None, 14)

        self.refresh_calls(s)
        self.refresh_paper(s)
        try:
            self.update_phone_cache(s, head, col, sub)
        except Exception as exc:  # noqa: BLE001
            log_error(f"phone cache: {exc}")
        self.chart.update_snap(s)
        if self.tray:
            self.tray.setToolTip(f"15M Poly AI\n{head}  ·  {int(sec_left)//60}:{int(sec_left)%60:02d} left")
        self.maybe_auto_install(s, sec_left)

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
        money = lambda x: f"{'+' if x >= 0 else '-'}${abs(x):,.2f}"
        self.p_bal.set(f"${r['balance']:,.2f}", None, 20)
        self.p_pnl.set(money(r["pnl"]), UP if r["pnl"] >= 0 else DOWN, 20)
        self.p_roi.set(f"{r['roi']:+.1%}", UP if r["roi"] >= 0 else DOWN, 20)
        self.p_n.set(f"{r['n']}   {r['wins']} / {r['losses']}", None, 14)
        aw, al = r["avg_win"], r["avg_loss"]
        self.p_avg.set(f"{money(aw) if aw is not None else '--'} / {money(al) if al is not None else '--'}", None, 14)
        self.p_dd.set(f"-${r['max_dd']:,.2f}" if r["max_dd"] else "$0.00", DOWN if r["max_dd"] else None, 14)
        self.p_spark.set(r["equity"])
        since = st.get("PAPER_START")
        self.stake.sync()
        cap = f"≤${eng.MAX_ENTRY_PRICE:.2f} · " if eng.MAX_ENTRY_PRICE < 0.985 else ""
        self.paper_cfg.setText(f"{cap}{st.get('PAPER_TAKE')} · "
                               f"{'exit on advice' if str(st.get('PAPER_EXITS','')).startswith('follow') else 'hold'}"
                               + (f" · since {since[5:16]}" if since else ""))
        o = r["open"]
        if o:
            col = UP if o["unreal"] >= 0 else DOWN
            self.p_open.setText(
                f"<b>Open:</b> <span style='color:{UP if o['dir'] == 'UP' else DOWN};font-weight:700'>{o['dir']}</span> "
                f"{o['qty']:.2f} @ {o['ask']:.2f} (cost ${o['cost']:.2f}) · now {o['mark']:.2f} · "
                f"<span style='color:{col}'>{money(o['unreal'])}</span> · if it wins {money(o['if_win'])}")
        else:
            last = r["trades"][-1] if r["trades"] else None
            self.p_open.setText(
                f"<span style='color:{DIM}'>Last: {last['dir']} {money(last['pnl'])} ({last['how']})</span>" if last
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
        for i, (b, name, v, col) in enumerate(((self.tab_btns[0], "15-MINUTE", v15, c15),
                                               (self.tab_btns[1], "5-MINUTE", v5, c5))):
            on = self.stack.currentIndex() == i
            b.setText(f"{name}   ·   {v}" if v else name)
            b.setStyleSheet(f"QPushButton {{ background:{'#1c2430' if on else 'transparent'}; "
                            f"color:{TEXT if on else '#7d8a9c'}; border:1px solid {'#2c3644' if on else 'transparent'}; "
                            f"border-left:3px solid {col if on else 'transparent'}; border-radius:12px; "
                            f"padding:8px 16px; font-weight:700; letter-spacing:.4px; }}"
                            f"QPushButton:hover {{ color:{TEXT}; background:#18202a; }}")
        self.tab_btns[1].setVisible(bool(self.settings.get("FIVE_M_ENABLED", True)))

    def on_5m_call(self, c):          # runs on the 5M polling thread
        side, entry = c.get("side", "?"), c.get("entry")
        title = f"5M CALL {side} @ ${entry:.2f}" if isinstance(entry, (int, float)) else f"5M CALL {side}"
        body = (f"model {c.get('p', 0):.0%} · edge {c.get('edge', 0) * 100:+.1f}pp · T-{c.get('tau', '?')}s"
                f"\nTP ${c.get('tp', 0):.2f} / stop ${c.get('sl', 0):.2f}")
        eng.log(f"5M: {title} | {body.splitlines()[0]}")
        eng.notify("call5m", title, body)

    def on_5m_result(self, c):
        pnl = c.get("pnl")
        eng.notify("result5m", f"5M {c.get('status')}: {c.get('side')} call",
                   f"P&L {pnl:+.2f}" if isinstance(pnl, (int, float)) else "")

    def five_tick(self):
        """Auto-start the 5M engine if it isn't running (and again if it stays down)."""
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
        for r in [r for r in eng.HISTORY if r.get("direction")][-12:][::-1]:
            try:
                tl = t(datetime.strptime(r.get("timestamp", ""), "%Y-%m-%d %H:%M:%S")
                       .replace(tzinfo=timezone.utc).timestamp())
            except ValueError:
                tl = r.get("timestamp", "")[-8:]
            calls.append({"time": tl, "dir": r.get("direction"), "ask": r.get("ask_price"),
                          "result": r.get("result") or "pending", "pnl": eng.to_float(r.get("paper_pnl"))})
        pr = getattr(self, "last_paper", None) or {}
        st = self.settings
        self.phone_cache = {
            "now": time.time(), "version": APP_VERSION, "live": bool(s.get("live")),
            "w_start": s.get("w_start"), "w_end": s.get("w_end"),
            "window": f"window {t(s['w_start'])} – {t(s['w_end'])}" if s.get("w_start") else "",
            "eval_max": s.get("eval_max", 240), "eval_min": s.get("eval_min", 65),
            "verdict": {"head": head, "color": cmap.get(col, "DIM"),
                        "sub": _re.sub(r"<[^>]+>", " ", sub or "").strip()},
            "advisor": s.get("advisor") or "", "p_up": eng.phi(z) if z is not None else None,
            "spot": s.get("spot"), "strike": s.get("strike"), "strike_type": s.get("strike_type"),
            "gates": s.get("gates"), "book": s.get("book"), "book_live": s.get("book_live"),
            "paper": {"balance": pr.get("balance"), "pnl": pr.get("pnl"), "n": pr.get("n"),
                      "wins": pr.get("wins"), "losses": pr.get("losses"), "open": pr.get("open"),
                      "cfg": f"${float(st.get('PAPER_STAKE') or 0):,.0f} per call · max price "
                             f"${eng.MAX_ENTRY_PRICE:.2f} · {st.get('PAPER_TAKE')}"},
            "calls": calls, "events": evs, "m5": self.five_summary(),
            "series": [p for i, p in enumerate(series) if i % 3 == 0 or i == len(series) - 1],
        }

    def five_summary(self):
        f = self.five
        if not self.settings.get("FIVE_M_ENABLED", True):
            return None
        s = f.state or {}
        live = s.get("live") or {}
        w = live.get("window") or {}
        sides = live.get("sides") or {}
        sess = s.get("session") or {}
        return {"ok": f.ok, "verdict": live.get("verdict") if f.ok else "OFFLINE", "reason": live.get("reason", ""),
                "end": (w.get("end") or 0) - (s.get("clock_offset") or 0), "p_up": (live.get("model") or {}).get("p_up"),
                "spot": live.get("spot"), "ptb": w.get("ptb"),
                "up": {k: (sides.get("UP") or {}).get(k) for k in ("ask", "edge")},
                "down": {k: (sides.get("DOWN") or {}).get(k) for k in ("ask", "edge")},
                "wins": sess.get("wins"), "losses": sess.get("losses"), "day_pnl": s.get("day_pnl"),
                "paper": {k: (getattr(self.five_panel, "last", None) or {}).get(k) for k in ("balance", "pnl", "n")},
                "calls": [{"time": datetime.fromtimestamp(c.get("t", 0)).strftime("%I:%M %p").lstrip("0"),
                           "dir": c.get("side"), "ask": c.get("entry"), "result": c.get("status"), "pnl": c.get("pnl")}
                          for c in (s.get("calls") or [])[:6]]}

    def reset_paper(self):
        if QMessageBox.question(self, APP_NAME, "Reset paper trading to the starting balance and count "
                                "only calls from now on?\n(Your call log is kept.)") != QMessageBox.StandardButton.Yes:
            return
        self.settings["PAPER_START"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        write_settings(self.settings)

    def refresh_calls(self, s):
        rows = [r for r in eng.HISTORY if r.get("direction")][-30:]
        cur = s.get("call") if s.get("call_dir") else None
        sig = (len(rows), rows[-1].get("timestamp") if rows else None, bool(cur))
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
        self.calls_tbl.setRowCount(len(items))
        for i, (ts, d, a, mp, e, sl, res) in enumerate(items):
            tl = ""
            try:
                tl = datetime.fromtimestamp(datetime.strptime(str(ts), "%Y-%m-%d %H:%M:%S")
                                            .replace(tzinfo=timezone.utc).timestamp()).strftime("%I:%M %p").lstrip("0")
            except (ValueError, TypeError):
                tl = str(ts)[-8:]
            vals = [tl, d, fmt(eng.to_float(a), "{:.2f}", "--"), fmt(eng.to_float(mp), "{:.0%}", "--"),
                    fmt(eng.to_float(e), "{:+.3f}", "--"), f"T-{sl}s" if sl not in (None, "") else "", res]
            for j, v in enumerate(vals):
                self.calls_tbl.removeCellWidget(i, j)
                if j == 1:
                    self.calls_tbl.setItem(i, j, QTableWidgetItem(""))
                    self.calls_tbl.setCellWidget(i, j, pill(str(v), UP if d == "UP" else DOWN))
                elif j == 6:
                    self.calls_tbl.setItem(i, j, QTableWidgetItem(""))
                    rc = UP if res == "WIN" else (DOWN if res == "LOSS" else (LIVE if res == "open" else DIM))
                    self.calls_tbl.setCellWidget(i, j, pill(str(v).upper(), rc, filled=res in ("WIN", "LOSS")))
                else:
                    self.calls_tbl.setItem(i, j, QTableWidgetItem(str(v)))
        if not items:
            self.calls_tbl.setRowCount(0)
            self.calls_tbl.setRowCount(1)
            it = QTableWidgetItem("No calls yet. Calls only fire between 4:00 and 1:05 left when every check passes.")
            it.setForeground(QBrush(QColor(DIM)))
            self.calls_tbl.setItem(0, 0, it)
            self.calls_tbl.setSpan(0, 0, 1, 7)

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
        if self.settings.get("SOUND"):
            play_sound()
        if self.tray:                     # Windows notification, even with the window open
            self.tray.showMessage(title, body, QSystemTrayIcon.MessageIcon.Information, 10000)
        if kind in ("headsup", "call_strong", "call_pricedin", "call5m") and self.isMinimized():
            self.show_normal()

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
                newdir = fresh.get("FIVE_M_DIR") or five_m.default_dir(str(DATA_DIR))
                if newdir != self.five.folder:
                    self.five.folder = newdir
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
        HistoryDialog(self).exec()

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
            self.update_btn.setText(f"v{info.version} available - open page")
            return
        if self.update_path:
            return
        if self.settings.get("AUTO_INSTALL_UPDATES") or manual:
            self.install_when_ready = manual
            self.start_update_download()
        else:
            self.update_btn.setText(f"Update v{info.version} - click to install")

    def start_update_download(self):
        if self.downloading or not self.update_info:
            return
        self.downloading = True
        self.update_btn.setText(f"Downloading v{self.update_info.version}… 0%")
        self.updater.download(self.update_info)

    @Slot(int)
    def on_update_progress(self, pct):
        if self.update_info:
            self.update_btn.setText(f"Downloading v{self.update_info.version}… {pct}%")

    @Slot(object, str)
    def on_update_downloaded(self, info, path):
        self.downloading = False
        self.update_path = path
        self.update_btn.setText(f"Update to v{info.version}")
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
        self.update_btn.setText("Update download failed - click to retry")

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
            if QMessageBox.question(self, APP_NAME, f"Restart now to install v{self.update_info.version}?"
                                    ) == QMessageBox.StandardButton.Yes:
                self.install_update()
        else:
            self.install_when_ready = True
            self.start_update_download()

    def maybe_auto_install(self, s, sec_left):
        """Install only when nothing is at stake: no call this round and calls not yet open."""
        if (self.update_path and self.settings.get("AUTO_INSTALL_UPDATES") and not s.get("call_dir")
                and sec_left > eng.EVAL_MAX_SEC_LEFT + 60 and sec_left < 840):
            self.install_update()

    def install_update(self):
        path, self.update_path = self.update_path, None
        if not path:
            return
        try:
            upd.apply_and_restart(Path(path), ["--updated"])
        except Exception as exc:  # noqa: BLE001
            log_error(f"update install failed: {exc}")
            self.update_btn.setText(f"Update install failed: {exc}")
            return
        self.quit_app()

    # ---------- window ----------
    def show_normal(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        if not self.quitting and self.tray and self.settings.get("KEEP_IN_TRAY"):
            event.ignore()
            self.hide()
            self.tray.showMessage(APP_NAME, "Still watching BTC in the background. "
                                  + ("Press Cmd+Q to quit." if IS_MAC else "Right-click the tray icon to quit."),
                                  QSystemTrayIcon.MessageIcon.Information, 4000)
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
    app.setStyleSheet(QSS)
    # one copy at a time: a second launch just brings the running window forward
    key = "BTC15mCaller-single-instance"
    probe = QLocalSocket()
    probe.connectToServer(key)
    if "--updated" in sys.argv:                 # the old version is still shutting down
        deadline = time.time() + 20
        while probe.waitForConnected(300) and time.time() < deadline:
            probe.disconnectFromServer()
            time.sleep(0.5)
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
    server.newConnection.connect(lambda: (server.nextPendingConnection(), win.show_normal()))
    if IS_MAC:
        app.win = win
        app.applicationStateChanged.connect(app.on_state)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
