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
from datetime import datetime
from pathlib import Path

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

APP_NAME = "BTC 15m Caller"
APP_VERSION = "2.3.0"                    # stamped from the git tag by the release build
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
        for mod in ("PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6.QtNetwork", "requests",
                    "websockets", "httpx", "nacl.signing", "polymarket_us", "btc_engine", "updater"):
            importlib.import_module(mod)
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

import json                                                     # noqa: E402

import requests                                                 # noqa: E402
from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, QUrl, Signal, Slot  # noqa: E402
from PySide6.QtNetwork import QLocalServer, QLocalSocket                       # noqa: E402
from PySide6.QtGui import (QAction, QBrush, QColor, QDesktopServices, QFont, QIcon,  # noqa: E402
                           QPainter, QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,  # noqa: E402
                               QDialogButtonBox, QDoubleSpinBox, QFormLayout, QFrame,
                               QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar,
                               QPushButton, QSpinBox, QSystemTrayIcon, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

import btc_engine as eng                                        # noqa: E402
import updater as upd                                           # noqa: E402

DATA_DIR = Path(eng.SCRIPT_DIR)
ERROR_LOG = DATA_DIR / "app_errors.log"

# ---------------------------------------------------------------- colors
BG = "#141922"
CARD = "#1d2430"
CARD_EDGE = "#2b3545"
TEXT = "#e8edf5"
DIM = "#8d9bb0"
MINT = "#4fe3a6"
PINK = "#ff5c8a"
GOLD = "#ffc857"
BLUE = "#6fa8ff"
GREY = "#4a5568"

QSS = f"""
QMainWindow, QDialog {{ background: {BG}; }}
QWidget {{ color: {TEXT}; font-family: 'Segoe UI', 'Inter', sans-serif; font-size: 10pt; }}
QFrame#card {{ background: {CARD}; border: 1px solid {CARD_EDGE}; border-radius: 12px; }}
QLabel#cardTitle {{ color: {DIM}; font-size: 8.5pt; font-weight: 600; letter-spacing: 1px; }}
QLabel#dim {{ color: {DIM}; }}
QPushButton {{ background: {CARD_EDGE}; border: none; border-radius: 8px; padding: 6px 14px; }}
QPushButton:hover {{ background: #3a475c; }}
QPushButton#update {{ background: {GOLD}; color: #1a1a1a; font-weight: 600; }}
QPlainTextEdit, QTableWidget, QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: #11161e; border: 1px solid {CARD_EDGE}; border-radius: 6px; padding: 3px; }}
QHeaderView::section {{ background: {CARD}; color: {DIM}; border: none; padding: 4px; }}
QTabWidget::pane {{ border: 1px solid {CARD_EDGE}; border-radius: 8px; }}
QTabBar::tab {{ background: {CARD}; padding: 6px 14px; border-top-left-radius: 6px;
               border-top-right-radius: 6px; margin-right: 2px; }}
QTabBar::tab:selected {{ background: {CARD_EDGE}; }}
QProgressBar {{ background: #11161e; border: none; border-radius: 4px; height: 8px; }}
QProgressBar::chunk {{ background: {BLUE}; border-radius: 4px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; }}
"""

# ---------------------------------------------------------------- app settings (in settings.json)
APP_DEFAULTS = {
    "NTFY_ENABLED": False, "NTFY_SERVER": "https://ntfy.sh", "NTFY_TOPIC": "",
    "ALERT_HEADSUP": True, "ALERT_STRONG": True, "ALERT_PRICED_IN": True, "ALERT_EXIT": True, "ALERT_RESULTS": False,
    "SOUND": True, "CHECK_UPDATES": True, "AUTO_INSTALL_UPDATES": True, "UPDATE_REPO": "",
    "KEEP_IN_TRAY": True, "SKIPPED_UPDATE": "",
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


def send_push(server, topic, title, body, tags="chart_with_upwards_trend", priority="high",
              blocking=False):
    def go():
        try:
            r = requests.post(f"{server.rstrip('/')}/{topic}", data=body.encode("utf-8"),
                              headers={"Title": title.encode("latin-1", "replace").decode("latin-1"),
                                       "Priority": priority, "Tags": tags}, timeout=10)
            r.raise_for_status()
            return True, "sent"
        except Exception as exc:  # noqa: BLE001
            log_error(f"push failed: {exc}")
            return False, str(exc)
    if blocking:
        return go()
    threading.Thread(target=go, daemon=True).start()
    return True, "queued"


def play_sound():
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
#  WIDGETS
# =============================================================================
class Card(QFrame):
    def __init__(self, title: str):
        super().__init__()
        self.setObjectName("card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(14, 10, 14, 12)
        self.lay.setSpacing(6)
        t = QLabel(title.upper())
        t.setObjectName("cardTitle")
        self.lay.addWidget(t)


class KV(QWidget):
    """A small grid of label: value rows."""
    def __init__(self, keys):
        super().__init__()
        g = QGridLayout(self)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(3)
        self.vals = {}
        for i, k in enumerate(keys):
            a = QLabel(k)
            a.setObjectName("dim")
            b = QLabel("—")
            b.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            b.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            g.addWidget(a, i, 0)
            g.addWidget(b, i, 1)
            self.vals[k] = b

    def set(self, k, text, color=None):
        lbl = self.vals[k]
        lbl.setText(text)
        lbl.setStyleSheet(f"color: {color};" if color else "")


class PriceChart(QWidget):
    """BTC proxy price for the current round vs. the strike, with the call/settle windows."""
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(210)
        self.snap = {}

    def update_snap(self, snap):
        self.snap = snap
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(8, 8, -70, -22)
        p.fillRect(self.rect(), QColor(CARD))
        s = self.snap
        series = s.get("series") or []
        w0, w1 = s.get("w_start"), s.get("w_end")
        strike = s.get("strike")
        if not series or not w0:
            p.setPen(QColor(DIM))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Waiting for price feeds…")
            return
        t0, t1 = w0 - 120, w1
        ys = [px for _, px in series] + ([strike] if strike else [])
        lo, hi = min(ys), max(ys)
        pad = max((hi - lo) * 0.12, 15.0)
        lo, hi = lo - pad, hi + pad
        X = lambda t: r.left() + (t - t0) / (t1 - t0) * r.width()
        Y = lambda v: r.bottom() - (v - lo) / (hi - lo) * r.height()
        # call window and settlement window
        p.fillRect(QRectF(QPointF(X(w1 - eng.EVAL_MAX_SEC_LEFT), r.top()),
                          QPointF(X(w1 - eng.EVAL_MIN_SEC_LEFT), r.bottom())), QColor(111, 168, 255, 28))
        p.fillRect(QRectF(QPointF(X(w1 - 60), r.top()), QPointF(X(w1), r.bottom())),
                   QColor(255, 200, 87, 34))
        p.fillRect(QRectF(QPointF(X(w0 - 60), r.top()), QPointF(X(w0), r.bottom())),
                   QColor(255, 255, 255, 14))
        # grid + labels
        p.setFont(QFont("Segoe UI", 8))
        for i in range(5):
            v = lo + (hi - lo) * i / 4
            y = Y(v)
            p.setPen(QPen(QColor(CARD_EDGE), 1))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(QColor(DIM))
            p.drawText(QPointF(r.right() + 6, y + 4), f"{v:,.0f}")
        for k, lbl in ((w0, "open"), (w1 - eng.EVAL_MAX_SEC_LEFT, "calls"), (w1 - 60, "settle")):
            p.drawText(QPointF(X(k) + 3, r.bottom() + 15), lbl)
        # strike
        if strike:
            pen = QPen(QColor(GOLD), 1.5, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(QPointF(r.left(), Y(strike)), QPointF(r.right(), Y(strike)))
            p.drawText(QPointF(r.right() + 6, Y(strike) - 6), "strike")
        # price
        last = series[-1][1]
        col = QColor(MINT if (strike is None or last >= strike) else PINK)
        path = QPainterPath(QPointF(X(series[0][0]), Y(series[0][1])))
        for t, v in series[1:]:
            path.lineTo(X(t), Y(v))
        p.setPen(QPen(col, 2))
        p.drawPath(path)
        p.setBrush(col)
        p.drawEllipse(QPointF(X(series[-1][0]), Y(last)), 4, 4)
        # now line
        p.setPen(QPen(QColor(DIM), 1, Qt.PenStyle.DotLine))
        xn = X(min(time.time(), t1))
        p.drawLine(QPointF(xn, r.top()), QPointF(xn, r.bottom()))


class GateRow(QWidget):
    LABELS = ["Timing", "Volatility", "Distance", "3/4 Signals", "Edge"]
    COLORS = {"pass": MINT, "fail": PINK, "warn": GOLD, "wait": GREY}

    def __init__(self):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        self.pills = []
        for name in self.LABELS:
            b = QLabel(name)
            b.setAlignment(Qt.AlignmentFlag.AlignCenter)
            b.setMinimumHeight(26)
            h.addWidget(b)
            self.pills.append(b)
        self.set(["wait"] * 5)

    def set(self, states):
        for b, st in zip(self.pills, states):
            c = self.COLORS.get(st, GREY)
            fg = "#101418" if st in ("pass", "warn", "fail") else TEXT
            b.setStyleSheet(f"background: {c}; color: {fg}; border-radius: 13px; "
                            f"font-weight: 600; padding: 2px 10px;")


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
    "App": [
        ("CHECK_UPDATES", "Check GitHub for updates", "bool", None),
        ("AUTO_INSTALL_UPDATES", "Install updates automatically (between calls)", "bool", None),
        ("UPDATE_REPO", "Update source (owner/repo; blank = built-in)", "str", None),
        ("KEEP_IN_TRAY", "Keep running in the system tray when closed", "bool", None),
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
                note = QLabel("API key (PM_US_KEY + PM_US_SECRET Windows environment variables, "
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
                path = upd.download(info, Path(sys.executable).parent, APP_VERSION, self.progress.emit)
                if upd.is_frozen():
                    try:
                        upd.self_test(path)
                    except upd.UpdateError:
                        try:
                            path.unlink()
                        except OSError:
                            pass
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
        self.resize(1180, 820)
        self.quitting = False
        self.started_at = time.time()
        self.events_seen = ""
        self.update_info = None
        self.update_path = None
        self.downloading = False
        self.install_when_ready = False

        root = QWidget()
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)

        # ---- top bar
        top = QHBoxLayout()
        title = QLabel(f"<span style='font-size:16pt;font-weight:700'>BTC 15m Caller</span>"
                       f"<span style='color:{DIM}'>  Polymarket US · btc-updown-15m</span>")
        top.addWidget(title)
        top.addStretch()
        self.mode_lbl = QLabel()
        top.addWidget(self.mode_lbl)
        self.update_btn = QPushButton()
        self.update_btn.setObjectName("update")
        self.update_btn.hide()
        self.update_btn.clicked.connect(self.on_update_button)
        top.addWidget(self.update_btn)
        for text, fn in (("History", self.open_history), ("Settings", self.open_settings),
                         ("Check for updates", lambda: self.check_updates(True))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            top.addWidget(b)
        v.addLayout(top)

        # ---- banner row: countdown + call
        row = QHBoxLayout()
        cd = Card("Round")
        self.round_lbl = QLabel("—")
        self.round_lbl.setStyleSheet("font-size: 11pt;")
        self.count_lbl = QLabel("--:--")
        self.count_lbl.setStyleSheet("font-size: 30pt; font-weight: 700;")
        self.round_bar = QProgressBar()
        self.round_bar.setRange(0, 900)
        self.round_bar.setTextVisible(False)
        self.slug_lbl = QLabel("searching for market…")
        self.slug_lbl.setObjectName("dim")
        for w in (self.round_lbl, self.count_lbl, self.round_bar, self.slug_lbl):
            cd.lay.addWidget(w)
        row.addWidget(cd, 1)

        self.call_card = Card("Call")
        self.call_big = QLabel("WAITING")
        self.call_big.setStyleSheet("font-size: 30pt; font-weight: 800;")
        self.call_sub = QLabel("")
        self.call_sub.setWordWrap(True)
        self.advisor_lbl = QLabel("")
        self.advisor_lbl.setWordWrap(True)
        self.gates = GateRow()
        for w in (self.call_big, self.call_sub, self.advisor_lbl, self.gates):
            self.call_card.lay.addWidget(w)
        row.addWidget(self.call_card, 2)
        v.addLayout(row)

        # ---- chart
        chart_card = Card("BTC (exchange median) vs strike — blue: call window, gold: settlement average")
        self.chart = PriceChart()
        chart_card.lay.addWidget(self.chart)
        v.addWidget(chart_card, 3)

        # ---- detail cards
        grid = QHBoxLayout()
        c1 = Card("Price")
        self.kv_price = KV(["Strike", "Spot", "60s average", "Distance", "Feeds"])
        c1.lay.addWidget(self.kv_price)
        c2 = Card("Model")
        self.kv_model = KV(["σ 1-min", "Z", "P(win)", "Signals", "Status"])
        c2.lay.addWidget(self.kv_model)
        c3 = Card("Order book (Up)")
        self.kv_book = KV(["Bid", "Ask", "Spread", "Imbalance", "Feed"])
        c3.lay.addWidget(self.kv_book)
        c4 = Card("Results")
        self.kv_stats = KV(["Wins / Losses", "Win rate", "Paper P&L", "Today", "Log"])
        c4.lay.addWidget(self.kv_stats)
        for c in (c1, c2, c3, c4):
            grid.addWidget(c, 1)
        v.addLayout(grid)

        # ---- events
        ev = Card("Activity")
        self.events = QPlainTextEdit()
        self.events.setReadOnly(True)
        self.events.setMaximumBlockCount(500)
        self.events.setFont(QFont("Consolas", 9))
        self.events.setMinimumHeight(110)
        ev.lay.addWidget(self.events)
        v.addWidget(ev, 2)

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
        eng.LISTENERS.append(lambda k, t, b: self.bridge.alert.emit(k, t, b))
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

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(500)

    # ---------- refresh ----------
    def refresh(self):
        now = time.time()
        self.refresh_events()
        s = eng.SNAPSHOT
        if not s:
            w0, w1 = eng.window_bounds(now)
            sec_left = w1 - now
            t = lambda ts: datetime.fromtimestamp(ts).strftime("%I:%M %p").lstrip("0")
            self.round_lbl.setText(f"{t(w0)} – {t(w1)}")
            self.count_lbl.setText(f"{int(sec_left)//60}:{int(sec_left)%60:02d}")
            self.round_bar.setValue(int(900 - sec_left))
            self.call_big.setText("STARTING")
            waited = int(now - self.started_at)
            self.call_sub.setText(f"Connecting to price feeds and Polymarket… ({waited}s)"
                                  + ("<br>Taking longer than usual - see Activity below." if waited > 20 else ""))
            return
        sec_left = max(0, s["w_end"] - now)
        live = s.get("live")
        self.mode_lbl.setText(
            f"<span style='background:{PINK if live else BLUE};color:#101418;border-radius:8px;"
            f"padding:3px 10px;font-weight:700'>&nbsp;{'LIVE TRADING' if live else 'DRY RUN'}&nbsp;</span>")
        t = lambda ts: datetime.fromtimestamp(ts).strftime("%I:%M %p").lstrip("0")
        self.round_lbl.setText(f"{t(s['w_start'])} – {t(s['w_end'])}")
        self.count_lbl.setText(f"{int(sec_left)//60}:{int(sec_left)%60:02d}")
        in_eval = eng.EVAL_MIN_SEC_LEFT <= sec_left <= eng.EVAL_MAX_SEC_LEFT
        self.count_lbl.setStyleSheet(f"font-size: 30pt; font-weight: 700; color: "
                                     f"{BLUE if in_eval else (GOLD if sec_left <= 60 else TEXT)};")
        self.round_bar.setValue(int(900 - sec_left))
        self.slug_lbl.setText(s.get("slug") or "searching for market…")

        # call banner
        cd, kind, call = s.get("call_dir"), s.get("call_kind"), s.get("call") or {}
        if cd:
            col = MINT if cd == "UP" else PINK
            head = f"{'STRONG BUY' if kind == 'STRONG' else 'HIGH-PROB'} {cd}"
            if kind != "STRONG":
                col = GOLD
            sub = (f"P(win) {fmt(call.get('model_prob'), '{:.1%}')}   ask {fmt(call.get('ask_price'), '{:.2f}')}"
                   f"   edge {fmt(call.get('net_edge'), '{:+.3f}')}   at {call.get('seconds_left', '?')}s left")
            if kind != "STRONG":
                sub += "<br>Market already priced in — maker (resting bid) only, no taker edge."
            adv = s.get("advisor") or ""
            acol = PINK if adv.startswith("EXIT") else MINT
            self.advisor_lbl.setText(f"<span style='color:{acol};font-weight:700'>{adv}</span>" if adv else "")
        else:
            st = s.get("state") or "WAITING"
            col = DIM
            head = "SKIP" if st == "SKIP" else "WAITING"
            reason = s.get("skip_reason") or ""
            if reason == "OUTSIDE_TIMING_WINDOW" and sec_left > eng.EVAL_MAX_SEC_LEFT:
                sub = f"Calls open in {int(sec_left - eng.EVAL_MAX_SEC_LEFT)}s"
                head = "WAITING"
            elif reason == "OUTSIDE_TIMING_WINDOW":
                sub = "No call this round — call window closed"
            else:
                sub = reason.replace("_", " ").lower().capitalize() if reason else ""
            hu = s.get("headsup") or ""
            if hu:
                head, col = f"HEADS-UP {hu.split()[0]}", BLUE
                sub = hu
            self.advisor_lbl.setText("")
        self.call_big.setText(head)
        self.call_big.setStyleSheet(f"font-size: 30pt; font-weight: 800; color: {col};")
        stale = now - (s.get("ts") or now)
        if stale > 10:
            sub = (f"<span style='color:{PINK};font-weight:700'>Engine not responding "
                   f"(last update {int(stale)}s ago) - see Activity / app_errors.log</span><br>") + sub
        self.call_sub.setText(sub)
        self.gates.set(s.get("gates") or ["wait"] * 5)

        # cards
        strike, spot = s.get("strike"), s.get("spot")
        st_col = MINT if s.get("strike_type") == "OFFICIAL" else GOLD
        self.kv_price.set("Strike", f"{fmt(strike)}  {s.get('strike_type', '')}", st_col if strike else None)
        self.kv_price.set("Spot", fmt(spot))
        self.kv_price.set("60s average", fmt(s.get("avg60")))
        dist = (spot - strike) if (spot and strike) else None
        self.kv_price.set("Distance", fmt(dist, "{:+,.2f}"),
                          (MINT if dist >= 0 else PINK) if dist is not None else None)
        self.kv_price.set("Feeds", s.get("feeds") or "none")
        self.kv_model.set("σ 1-min", fmt(s.get("sigma_1m"), "${:,.1f}"))
        self.kv_model.set("Z", fmt(s.get("z"), "{:+.2f}"))
        pw = s.get("p_win")
        self.kv_model.set("P(win)", fmt(pw, "{:.1%}"),
                          (MINT if pw >= eng.MIN_P_WIN else None) if pw is not None else None)
        self.kv_model.set("Signals", s.get("signals") or "—")
        self.kv_model.set("Status", (s.get("state") or "")[:28])
        bk = s.get("book") or {}
        self.kv_book.set("Bid", fmt(bk.get("bid"), "{:.2f}"))
        self.kv_book.set("Ask", fmt(bk.get("ask"), "{:.2f}"))
        self.kv_book.set("Spread", fmt(bk.get("spread"), "{:.2f}"))
        imb = bk.get("imbalance")
        self.kv_book.set("Imbalance", fmt(imb, "{:+.2f}"),
                         (MINT if imb > 0 else PINK) if imb is not None else None)
        if s.get("book_live"):
            feed, fcol = "LIVE (instant)", MINT
        elif bk:
            age = bk.get("age")
            feed, fcol = (f"polled {age:.0f}s ago" if age is not None else "polled"), GOLD
        else:
            feed, fcol = "—", None
        self.kv_book.set("Feed", feed, fcol)
        wr = s.get("win_rate")
        self.kv_stats.set("Wins / Losses", f"{s.get('wins', 0)} / {s.get('losses', 0)}")
        self.kv_stats.set("Win rate", fmt(wr, "{:.1%}"),
                          (MINT if wr >= 0.75 else GOLD) if wr is not None else None)
        pp, dp = s.get("paper_pnl", 0.0), s.get("day_pnl", 0.0)
        money = lambda x: f"{'+' if x >= 0 else '-'}${abs(x):.2f}"
        self.kv_stats.set("Paper P&L", money(pp), MINT if pp >= 0 else PINK)
        self.kv_stats.set("Today", money(dp), MINT if dp >= 0 else PINK)
        self.kv_stats.set("Log", os.path.basename(s.get("csv") or ""))

        self.chart.update_snap(s)
        if self.tray:
            self.tray.setToolTip(f"{APP_NAME}\n{head}  ·  {int(sec_left)//60}:{int(sec_left)%60:02d} left")
        self.maybe_auto_install(s, sec_left)

    def refresh_events(self):
        evs = list(eng.EVENTS)
        if not evs or evs[-1] == self.events_seen:
            return
        start = 0
        if self.events_seen in evs:
            start = len(evs) - evs[::-1].index(self.events_seen)
        for line in evs[start:]:
            self.events.appendPlainText(line)
        self.events_seen = evs[-1]

    # ---------- alerts ----------
    @Slot(str, str, str)
    def on_alert(self, kind, title, body):
        st = self.settings
        want = {"headsup": st.get("ALERT_HEADSUP"),
                "call_strong": st.get("ALERT_STRONG"), "call_pricedin": st.get("ALERT_PRICED_IN"),
                "exit": st.get("ALERT_EXIT"), "result": st.get("ALERT_RESULTS")}.get(kind, False)
        if not want:
            return
        if st.get("SOUND"):
            play_sound()
        if self.tray:                     # Windows notification, even with the window open
            self.tray.showMessage(title, body, QSystemTrayIcon.MessageIcon.Information, 10000)
        if kind in ("headsup", "call_strong", "call_pricedin") and self.isMinimized():
            self.show_normal()
        if st.get("NTFY_ENABLED") and st.get("NTFY_TOPIC"):
            tags = {"headsup": "hourglass_flowing_sand", "call_strong": "rotating_light", "call_pricedin": "eyes",
                    "exit": "warning", "result": "checkered_flag"}.get(kind, "bell")
            prio = "urgent" if kind in ("call_strong", "exit") else ("high" if kind in ("headsup", "call_pricedin") else "default")
            send_push(st["NTFY_SERVER"], st["NTFY_TOPIC"], f"BTC15m: {title}", body, tags, prio)

    # ---------- dialogs ----------
    def open_settings(self):
        dlg = SettingsDialog(self, self.settings)
        if dlg.exec():
            fresh = read_settings()           # keep keys this dialog doesn't show
            fresh.update(dlg.settings)
            self.settings = fresh
            try:
                write_settings(fresh)
                self.events.appendPlainText("Settings saved and applied.")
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
            self.update_btn.setText(f"v{info.version} available - open download page")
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
        self.update_btn.setText(f"v{info.version} ready - restart now (auto-installs between calls)")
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

    def on_update_button(self):
        if not self.update_info:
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
                                  "Right-click the tray icon to quit.",
                                  QSystemTrayIcon.MessageIcon.Information, 4000)
            return
        event.accept()
        self.quit_app()

    def quit_app(self):
        self.quitting = True
        try:
            eng.PRICE_REC.flush()
        except Exception:  # noqa: BLE001
            pass
        if self.tray:
            self.tray.hide()
        QApplication.quit()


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
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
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
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
