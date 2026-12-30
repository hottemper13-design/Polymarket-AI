# =============================================================================
#  one_app.py  -  Ironwood is one program on Windows: both bots, one folder
# -----------------------------------------------------------------------------
#  * the 5-minute bot ships inside this exe and runs as `Ironwood.exe --engine`,
#    with its files in "5 minute" next to the exe (the Mac app does the same)
#  * the first time, its records are copied from the old "5M Poly AI" folder
#  * an app still running from "Polymarket 15M AI" copies itself to "Ironwood"
#  Nothing is ever deleted: the old folders stay as they were.
# =============================================================================
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import mac_support                       # the 5M bot's packaging is shared with the Mac app

HOME, OLD_HOME, EXE = "Ironwood", "Polymarket 15M AI", "Ironwood.exe"
FIVE_DIR, MOVED = "5 minute", "Moved to Ironwood.txt"
FIVE_FILES = ("calls_5m.csv", "settings_5m.json", "compare_5m.jsonl", "calibration_5m.json", "calibration_5m.csv",
              mac_support.BOT5)
ONE = sys.platform == "win32" and mac_support.FROZEN


# ---------------------------------------------------------------- the 5-minute bot inside this program
def run_engine_if_asked() -> None:
    """`Ironwood.exe --engine --app` runs the 5-minute bot (also how that bot restarts itself)."""
    if "--engine" not in sys.argv:
        return
    sys.argv.remove("--engine")
    folder = os.environ["POLY5M_DIR"]
    os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"      # when it restarts itself, unpack afresh
    if sys.stdout is None or sys.stderr is None:
        sys.stdout = sys.stderr = open(os.path.join(folder, "bot_output_5m.log"), "a", buffering=1, encoding="utf-8")
    path = os.path.join(folder, mac_support.BOT5)
    import runpy
    sys.argv[0] = path
    sys.path.insert(0, folder)
    runpy.run_path(path, run_name="__main__")
    sys.exit(0)


def own_five_dir(data_dir) -> str:
    return os.path.join(str(data_dir), FIVE_DIR)


def has_five(folder: str) -> bool:
    return any(os.path.exists(os.path.join(folder, n)) for n in (mac_support.BOT5, "calls_5m.csv", "5M Poly AI.exe"))


def is_ours(own: str) -> bool:
    """The records are in: the bot's own file is copied last."""
    return os.path.exists(os.path.join(own, mac_support.BOT5))


def bring_five(old: str, own: str) -> None:
    """Copy the 5-minute bot's records in. The bot itself goes last: it marks a finished copy."""
    os.makedirs(own, exist_ok=True)
    for name in FIVE_FILES:
        src = os.path.join(old, name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(own, name + ".part"))
            os.replace(os.path.join(own, name + ".part"), os.path.join(own, name))


# ---------------------------------------------------------------- moving to the Ironwood folder
def new_home(folder):
    """Where an app still in "Polymarket 15M AI" belongs, or None when it is already home."""
    folder = Path(folder)
    if folder.name.lower() != OLD_HOME.lower():
        return None
    return folder.parent if folder.parent.name.lower() == HOME.lower() else folder.parent / HOME


def log_time(folder) -> float:
    try:
        return os.path.getmtime(os.path.join(str(folder), "btc_15m_calls_log.csv"))
    except OSError:
        return 0.0


def moved_already(folder) -> bool:
    """True when the app in Ironwood is the one in use, so this old copy must not run or copy over it."""
    home = new_home(folder)
    if home is None or not (home / EXE).exists():
        return False
    return (Path(folder) / MOVED).exists() or log_time(home) > log_time(folder) + 1


def open_new_home_if_moved() -> None:
    """An old shortcut opened the old copy: open Ironwood instead."""
    if not ONE or "--self-test" in sys.argv:
        return
    folder = Path(sys.executable).parent
    if moved_already(folder):
        launch(new_home(folder) / EXE)
        sys.exit(0)


def launch(exe, args=()) -> None:
    import updater
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(exe), *args], cwd=str(Path(exe).parent), close_fds=True, creationflags=flags,
                     env=updater.clean_env())


def copy_home(folder, exe) -> Path:
    """Copy the program and every record to Ironwood; settings.json last. Returns the new program."""
    folder, home = Path(folder), new_home(folder)
    home.mkdir(parents=True, exist_ok=True)
    tmp = home / (EXE + ".part")
    shutil.copy2(exe, tmp)
    os.replace(tmp, home / EXE)
    if (folder / "research").is_dir():
        shutil.copytree(folder / "research", home / "research", dirs_exist_ok=True)
    names = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in (".csv", ".log", ".json", ".jsonl")),
                   key=lambda p: p.name.lower() == "settings.json")
    for p in names:
        shutil.copy2(p, home / p.name)
    return home / EXE


def finish_move(folder) -> None:
    """The new copy has taken over: leave a note here and put a shortcut on the desktop."""
    home = new_home(folder)
    (Path(folder) / MOVED).write_text(
        f"Ironwood now lives in:\n{home}\n\nThis old folder is only a backup. You can delete it, together with the old\n"
        "\"5M Poly AI\" folder, once you've seen that your history is all there.\n", encoding="utf-8")
    if sys.platform != "win32":
        return
    target = str(home / EXE).replace("'", "''")
    ps = ("$d=[Environment]::GetFolderPath('Desktop');$s=(New-Object -ComObject WScript.Shell).CreateShortcut($d+'\\Ironwood.lnk');"
          f"$s.TargetPath='{target}';$s.WorkingDirectory='{str(home).replace(chr(39), chr(39) * 2)}';$s.Save()")
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], creationflags=0x08000000)
    except OSError:
        pass


class Mover:
    """Copies in the background, then starts the new copy, which asks this one for the handover."""
    def __init__(self, folder):
        self.folder, self.state, self.err, self.tries, self.last = folder, "", "", 0, 0.0
        self.needed = ONE and new_home(folder) is not None

    def go(self, flush=lambda: None) -> bool:
        if not self.needed or self.state in ("copying", "opened") or self.tries >= 3 or time.time() - self.last < 600 * bool(self.tries):
            return False
        self.state, self.tries, self.last = "copying", self.tries + 1, time.time()

        def work():
            try:
                flush()
                launch(copy_home(self.folder, sys.executable), ["--updated"])
                self.state = "opened"
            except Exception as e:  # noqa: BLE001  - keep running here; try again later
                self.state, self.err = "failed", f"{type(e).__name__}: {e}"
        threading.Thread(target=work, daemon=True).start()
        return True
