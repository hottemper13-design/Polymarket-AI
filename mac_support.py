# =============================================================================
#  mac_support.py  -  everything that is different on a Mac
# -----------------------------------------------------------------------------
#  Used only when sys.platform == "darwin"; the Windows app never runs this code.
#  The Mac app holds both bots: the 15M window and the 5M engine (its own process).
#  Data lives in ~/Library/Application Support/Poly AI/ so updates never touch it:
#      15M Poly AI/   settings.json, btc_15m_calls_log.csv, research/
#      5M Poly AI/    btc5_call_bot.py, calls_5m.csv, settings_5m.json
# =============================================================================
import os
import re
import shutil
import subprocess
import sys

IS_MAC = sys.platform == "darwin"
FROZEN = bool(getattr(sys, "frozen", False))
BOT5 = "btc5_call_bot.py"
KEY_NAMES = ("PM_US_KEY", "PM_US_SECRET")
_activity = None


def support_dir() -> str:
    return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "Poly AI")


def data_dir_15m() -> str:
    return os.path.join(support_dir(), "15M Poly AI")


def fix_certificates() -> None:
    """Packaged Python on a Mac has no root certificates of its own, so the 5M engine's
    HTTPS and price feeds would all fail. Point it at the ones inside the app."""
    if FROZEN:
        import certifi
        os.environ["SSL_CERT_FILE"] = certifi.where()


def load_keys() -> None:
    """Mac apps don't see variables set in Terminal, so read the API keys from the Keychain."""
    for name in KEY_NAMES:
        if os.environ.get(name):
            continue
        try:
            r = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", name, "-w"],
                               capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            continue
        if r.returncode == 0 and r.stdout.strip():
            os.environ[name] = r.stdout.strip()


def before_imports() -> None:
    fix_certificates()
    load_keys()
    os.environ.setdefault("QT_FONT_DPI", "96")      # Macs draw "10pt" 25% smaller than Windows


# ---------------------------------------------------------------- 5M engine
def run_engine_if_asked() -> None:
    """`Poly AI --engine --app` runs the 5M bot (also how that bot restarts itself)."""
    if "--engine" not in sys.argv:
        return
    sys.argv.remove("--engine")
    fix_certificates()
    folder = os.environ.get("POLY5M_DIR") or os.path.join(support_dir(), "5M Poly AI")
    path = os.path.join(folder, BOT5)
    import runpy
    sys.argv[0] = path
    sys.path.insert(0, folder)
    runpy.run_path(path, run_name="__main__")
    sys.exit(0)


def bot_version(path: str) -> int:
    try:
        with open(path, encoding="utf-8") as f:
            m = re.search(r'^VERSION = "v(\d+)"', f.read(), re.M)
        return int(m.group(1)) if m else -1
    except OSError:
        return -1


def install_5m(folder: str) -> None:
    """Put the 5M bot that ships inside the app into its data folder. Never replaces the
    same or a newer version (the 5M bot also updates itself from GitHub)."""
    src = os.path.join(getattr(sys, "_MEIPASS", ""), "five_m_bot", BOT5)
    if not FROZEN or not os.path.exists(src):
        return
    dst = os.path.join(folder, BOT5)
    if bot_version(src) > bot_version(dst):
        os.makedirs(folder, exist_ok=True)
        shutil.copyfile(src, dst + ".part")
        os.replace(dst + ".part", dst)


# ---------------------------------------------------------------- window
def stay_awake() -> None:
    """Stop macOS from slowing the app down in the background or idling to sleep while it
    watches the market. The screen can still turn off; closing a laptop's lid still sleeps."""
    global _activity
    try:
        from Foundation import NSActivityUserInitiated, NSProcessInfo
        _activity = NSProcessInfo.processInfo().beginActivityWithOptions_reason_(
            NSActivityUserInitiated, "Watching the 5M and 15M markets")
    except Exception:  # noqa: BLE001
        pass


def setup_app(app) -> None:
    """Same dark look as Windows, with the Mac's own fonts."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFont, QFontDatabase
    app.setStyle("Fusion")
    try:
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    except AttributeError:
        pass
    QFont.insertSubstitution("Segoe UI",
                             QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont).family())
    QFont.insertSubstitution("Consolas", "Menlo")


def beep() -> None:
    subprocess.Popen(["/usr/bin/afplay", "/System/Library/Sounds/Glass.aiff"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _bundle_for_5m():   # never called: makes the packager include what the 5M bot (and its future versions) may use
    import argparse, asyncio, base64, csv, json, math, socket, ssl, statistics, threading  # noqa
    import random, hashlib, hmac, zlib, gzip, io, queue, decimal, fractions, zoneinfo, email, http.client  # noqa
    import http.server, concurrent.futures, atexit, datetime, collections, itertools, functools, string  # noqa
    import textwrap, uuid, bisect, heapq, copy, glob, logging, logging.handlers, dataclasses, typing  # noqa
    import webbrowser, urllib.request, urllib.error, urllib.parse, signal, contextlib, enum, tempfile  # noqa
    import websockets, httpx, nacl, nacl.signing, polymarket_us, certifi  # noqa
