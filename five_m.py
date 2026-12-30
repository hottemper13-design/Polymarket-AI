# =============================================================================
#  five_m.py  -  connects 15M Poly AI to the 5M Poly AI engine on the same PC
# -----------------------------------------------------------------------------
#  The 5M engine keeps running as its own program (its own folder, logs and
#  updates). This reads its live state from http://localhost:8791/api/state,
#  starts the engine hidden if it isn't running, and reports new 5M calls.
# =============================================================================
import csv
import os
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import datetime, timezone

import requests

import one_app

MAC_APP = sys.platform == "darwin" and getattr(sys, "frozen", False)     # the 5M bot ships inside the Mac app
NO_WINDOW = 0x08000000 if os.name == "nt" else 0
EXE_NAME = "5M Poly AI.exe"


def default_dir(data_dir: str) -> str:
    """5M Poly AI's folder: next to this app's folder, inside it, or one level up."""
    here = os.path.abspath(data_dir)
    parent = os.path.dirname(here)
    for base in (parent, here, os.path.dirname(parent)):
        for name in ("5M Poly AI", "5M-Poly-AI", "Polymarket 5M AI"):
            p = os.path.join(base, name)
            if os.path.isdir(p):
                return p
    return os.path.join(parent, "5M Poly AI")


class FiveM:
    def __init__(self, folder: str, on_call=None, on_result=None):
        self.folder = folder
        self.move_to = None               # our own folder, while the bot still runs from its old one
        self.moving = False
        self.on_call, self.on_result = on_call, on_result
        self.state: dict = {}
        self.ok = False
        self.err = ""
        self.last_ok = 0.0
        self.started_proc = None          # engine we launched (so we can stop it on quit)
        self.inherited = False            # engine launched by the version of this app that we replaced
        self.start_msg = ""
        self.prices = deque(maxlen=900)   # (time, BTC price) seen each second, for the chart
        self.follow = None                # live_check.Follow5M, set by the app
        self._seen: dict = {}             # call id -> status already reported
        self._primed = False
        self._stop = threading.Event()
        self._sess = requests.Session()
        self.thread = None

    # ---- where the engine lives ----
    def port(self) -> int:
        try:
            with open(os.path.join(self.folder, "app_port_5m.txt")) as f:
                return int(f.read().strip())
        except (OSError, ValueError):
            return 8791

    def base(self) -> str:
        return f"http://127.0.0.1:{self.port()}"

    def exe(self) -> str:
        return os.path.join(self.folder, EXE_NAME)

    def installed(self) -> bool:
        return MAC_APP or one_app.ONE or os.path.exists(self.exe()) or os.path.exists(os.path.join(self.folder, "btc5_call_bot.py"))

    # ---- the 5M call log (calls_5m.csv), for paper trading ----
    _settle_cache = (None, [])

    def settles(self) -> list:
        """Settled 5M calls (SETTLE rows), re-read only when the file changes."""
        path = os.path.join(self.folder, "calls_5m.csv")
        try:
            mt = os.path.getmtime(path)
        except OSError:
            return []
        if self._settle_cache[0] == mt:
            return self._settle_cache[1]
        rows = []
        try:
            with open(path, newline="", encoding="utf-8", errors="replace") as f:
                for r in csv.DictReader(f):
                    if r.get("event") == "SETTLE" and r.get("pnl") not in (None, ""):
                        rows.append(r)
        except OSError:
            return self._settle_cache[1]
        self._settle_cache = (mt, rows)
        return rows

    def call_list(self) -> list:
        """Every 5M call with its exact time (window start + 300s - seconds left), for the backtest."""
        out = []
        try:
            with open(os.path.join(self.folder, "calls_5m.csv"), newline="", encoding="utf-8", errors="replace") as f:
                for r in csv.DictReader(f):
                    if r.get("event") != "CALL":
                        continue
                    try:
                        start = datetime.strptime(r["window_start"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                        out.append({"id": r["call_id"], "slug": r["slug"], "side": r["side"],
                                    "ask": float(r["entry_ask"]), "t": start.timestamp() + 300 - float(r["tau"])})
                    except (KeyError, TypeError, ValueError):
                        continue
        except OSError:
            pass
        return out

    _hist_cache = (None, [])

    def recent_calls(self, n: int = 30) -> list:
        """Newest calls first. The bot forgets its list when it restarts, so older ones come from its log."""
        path = os.path.join(self.folder, "calls_5m.csv")
        try:
            mt = os.path.getmtime(path)
        except OSError:
            mt = None
        if mt is not None and self._hist_cache[0] != mt:
            calls = {}
            try:
                with open(path, newline="", encoding="utf-8", errors="replace") as f:
                    for r in csv.DictReader(f):
                        try:
                            if r.get("event") == "CALL":
                                start = datetime.strptime(r["window_start"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                                calls[r["call_id"]] = {
                                    "id": r["call_id"], "slug": r["slug"], "side": r["side"], "entry": float(r["entry_ask"]),
                                    "p": float(r["p_model"]), "edge": float(r["edge"]), "tau": round(float(r["tau"])),
                                    "t": start.timestamp() + 300 - float(r["tau"]), "status": "No result", "pnl": None}
                            elif r.get("event") == "SETTLE" and r.get("call_id") in calls:
                                skipped = " (not executed)" if r.get("mode") == "LIVE_SKIPPED" else ""
                                calls[r["call_id"]].update(status=("WIN" if str(r.get("win")) == "1" else "LOSS") + skipped,
                                                           pnl=float(r["pnl"]))
                        except (KeyError, TypeError, ValueError):
                            continue
                self._hist_cache = (mt, sorted(calls.values(), key=lambda c: -c["t"])[:200])
            except OSError:
                pass                              # open in Excel, for example: keep the last list
        now = {c.get("id"): c for c in ((self.state or {}).get("calls") or [])}
        merged = list(now.values()) + [c for c in self._hist_cache[1] if c["id"] not in now]
        return sorted(merged, key=lambda c: -(c.get("t") or 0))[:n]

    # ---- polling ----
    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, name="5m-poll", daemon=True)
            self.thread.start()
            threading.Thread(target=self._feed_loop, name="5m-prices", daemon=True).start()

    def stop(self):
        self._stop.set()

    def _loop(self):
        while not self._stop.is_set():
            try:
                r = self._sess.get(self.base() + "/api/state", timeout=2.5)
                r.raise_for_status()
                st = r.json()
                self.state, self.ok, self.err, self.last_ok = st, True, "", time.time()
                spot = (st.get("live") or {}).get("spot")
                if spot:
                    self.prices.append((time.time(), spot))
                self._check_calls(st)
                if self.follow:
                    self.follow.step(st)
            except Exception as e:  # noqa: BLE001
                self.ok = False
                self.err = type(e).__name__
            self._stop.wait(1.0)

    def version(self) -> int:
        try:
            return int(str((self.state or {}).get("version") or "v0").lstrip("v").split(".")[0])
        except ValueError:
            return 0

    def _feed_loop(self):
        """Give the 5M bot live prices: every change of the order book (at most about 30 a second), and at least
        once a second. The web address it polls by itself can be up to 30 seconds old."""
        sess, sent, sent_at = requests.Session(), None, 0.0
        while not self._stop.wait(0.03):
            try:
                s = self.follow.stream if self.follow else None
                bk, slug = (s.book, s.slug) if s else (None, None)
                if not (self.ok and self.version() >= 4 and bk is not None and slug and s.connected and s.want == slug):
                    continue
                t = time.time()
                if bk is sent and t - sent_at < 1.0:
                    continue
                sess.post(self.base() + "/api/book", timeout=1.0, json={
                    "slug": slug, "bids": bk.bids, "asks": bk.asks, "state": bk.state,
                    "age": max(0.0, t - bk.ts)}).close()
                sent, sent_at = bk, t
            except Exception:  # noqa: BLE001
                self._stop.wait(0.5)

    def _check_calls(self, st: dict):
        calls = st.get("calls") or []
        if not self._primed:                       # don't alert for calls made before we connected
            self._seen = {c.get("id"): c.get("status") for c in calls}
            self._primed = True
            return
        for c in reversed(calls):
            cid, status = c.get("id"), c.get("status")
            if cid not in self._seen:
                self._seen[cid] = status
                if self.follow and status not in ("WIN", "LOSS"):
                    self.follow.start(c)
                if self.on_call:
                    self.on_call(c)
            elif status != self._seen[cid]:
                self._seen[cid] = status
                if status in ("WIN", "LOSS") and self.on_result:
                    self.on_result(c)

    # ---- control ----
    def launch(self) -> str:
        """Start the 5M engine hidden (no window). Returns a short status message."""
        if self.ok:
            return "5M engine already running"
        if self.move_to:
            if self.answers():
                return "5M engine already running"
            self.bring_in()                       # if that fails, it runs from its old folder as before
        ours = MAC_APP or (one_app.ONE and self.move_to is None)
        if ours:
            try:
                import mac_support
                mac_support.install_5m(self.folder)
            except OSError as e:
                return f"Couldn't set up 5M: {e}"
        if not os.path.isdir(self.folder):
            return f"5M Poly AI folder not found: {self.folder}"
        exe = self.exe()
        try:
            log = open(os.path.join(self.folder, "bot_output_5m.log"), "a", buffering=1, encoding="utf-8")
            log.write("\n===== started by 15M Poly AI %s =====\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
            if ours:
                cmd = [sys.executable, "--engine", "--app"]
            elif os.path.exists(exe):
                cmd = [exe, "--engine", "--app"]
            elif os.path.exists(os.path.join(self.folder, "btc5_call_bot.py")):
                import shutil
                py = shutil.which("pythonw") or shutil.which("python") or "python"
                cmd = [py, os.path.join(self.folder, "btc5_call_bot.py"), "--app", "--no-browser"]
            else:
                return f"{EXE_NAME} not found in {self.folder}"
            base = os.environ
            if one_app.ONE:
                import updater
                base = updater.clean_env()        # it must outlive this copy of the app
            env = dict(base, PYTHONIOENCODING="utf-8", POLY5M_DIR=self.folder)
            self.started_proc = subprocess.Popen(cmd, cwd=self.folder, stdout=log, stderr=log,
                                                 stdin=subprocess.DEVNULL, creationflags=NO_WINDOW, env=env)
            return "Starting the 5M engine…"
        except OSError as e:
            return f"Couldn't start 5M: {e}"

    def choose_folder(self, data_dir: str, setting: str = "", wait: bool = False):
        """On Windows and Mac the bot is part of this app. Until its records are in our folder, use the old one."""
        old = setting or default_dir(data_dir)
        if not one_app.ONE or wait:               # wait: the app itself is about to move to another folder
            self.folder, self.move_to = old, None
            return self
        own = one_app.own_five_dir(data_dir)
        if one_app.is_ours(own) or not one_app.has_five(old) or os.path.normcase(old) == os.path.normcase(own):
            self.folder, self.move_to = own, None
        else:
            self.folder, self.move_to = old, own
        return self

    def answers(self) -> bool:
        try:
            return requests.get(self.base() + "/api/debug", timeout=2).ok
        except Exception:  # noqa: BLE001
            return False

    def bring_in(self) -> bool:
        try:
            one_app.bring_five(self.folder, self.move_to)
        except OSError as e:
            self.start_msg = f"Couldn't copy the 5-minute records yet: {e}"
            return False
        self.folder, self.move_to = self.move_to, None
        return True

    def move_in(self) -> str:
        """At a quiet moment: stop the bot in its old folder, copy its records, start the one inside this app."""
        self.moving = True
        try:
            try:
                self._sess.get(self.base() + "/api/quit", timeout=3)
            except Exception:  # noqa: BLE001
                pass
            for _ in range(20):
                time.sleep(1)
                if not self.answers():
                    break
            else:
                return "The old 5-minute bot is still running; trying again later"
            time.sleep(2)
            self.ok, self.inherited = False, False
            if not self.bring_in():
                return f"{self.start_msg} {self.launch()}"
            return "5-minute bot moved into this app. " + self.launch()
        finally:
            self.moving = False

    def ask(self, path: str, body: dict = None) -> dict:
        """POST and return the bot's full answer: {"ok": ..., "msg": ...}."""
        try:
            return requests.post(self.base() + path, json=body or {}, timeout=8).json()
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "msg": f"The 5-minute bot didn't answer ({type(e).__name__})."}

    def update_ready(self, now: float = None) -> str:
        """The version waiting to be installed, if this is a safe moment to restart the bot, else ""."""
        v = ((self.state or {}).get("update") or {}).get("ready")
        return v if v and self.quiet(now) else ""

    def quiet(self, now: float = None) -> bool:
        """A safe moment to restart the bot.
        Safe: early in a round (calls open with 150 s left), nothing called this round, every earlier call
        settled, and no pause after a losing streak (the bot would forget that pause)."""
        now, s = now or time.time(), self.state or {}
        w = (s.get("live") or {}).get("window") or {}
        if not self.ok or now - self.last_ok > 3 or s.get("open_trade") or s.get("cooldown"):
            return False
        left = (w.get("end") or 0) + (-(s.get("clock_offset") or 0.0)) - now
        if not 200 < left < 292:
            return False
        for c in s.get("calls") or []:
            if c.get("win") is None and now - (c.get("t") or 0) < 1800:
                return False
        return True

    def post(self, path: str, body: dict = None) -> str:
        try:
            r = self._sess.post(self.base() + path, json=body or {}, timeout=15)
            d = r.json()
            return d.get("msg") or d.get("state") or "OK"
        except Exception as e:  # noqa: BLE001
            return f"5M didn't answer ({type(e).__name__})"

    def quit_engine_if_ours(self):
        """On exit: stop the 5M engine only if this app started it."""
        if self.started_proc is None and not self.inherited:
            return
        try:
            self._sess.get(self.base() + "/api/quit", timeout=2)
        except Exception:  # noqa: BLE001
            pass
        if self.started_proc is None:
            return
        try:
            self.started_proc.wait(timeout=4)
        except Exception:  # noqa: BLE001
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(self.started_proc.pid), "/T", "/F"],
                                   creationflags=NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                else:
                    self.started_proc.terminate()
            except Exception:  # noqa: BLE001
                pass
