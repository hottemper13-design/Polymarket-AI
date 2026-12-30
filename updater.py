# =============================================================================
#  updater.py  -  Self-update for the BTC 15m Caller .exe via GitHub Releases
# -----------------------------------------------------------------------------
#  1. check_latest()   asks the GitHub API for the newest published release
#  2. download()       streams BTC15mCaller.exe next to the running one and
#                      verifies its SHA-256 against the checksum GitHub publishes
#  3. apply_and_restart()  renames the running exe (Windows allows renaming a
#                      running program), moves the new one into its place,
#                      starts it, and lets the old process exit.
# =============================================================================

import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import requests

APP_STEM = "BTC15mCaller"
IS_MAC = sys.platform == "darwin"
MAC_ASSET = f"PolyAI-mac-{'apple-silicon' if platform.machine() == 'arm64' else 'intel'}.zip"
ASSET_NAME = MAC_ASSET if IS_MAC else APP_STEM + ".exe"
CHECKSUM_NAME = ASSET_NAME + ".sha256"
TIMEOUT = 15


class UpdateError(Exception):
    pass


@dataclass
class UpdateInfo:
    version: str
    tag: str
    notes: str
    url: str
    sha256: str
    size: int
    page_url: str


def parse_version(text: str) -> tuple:
    nums = [int(n) for n in re.findall(r"\d+", text or "")[:3]]
    return tuple(nums + [0] * (3 - len(nums)))


def is_newer(remote: str, local: str) -> bool:
    return parse_version(remote) > parse_version(local)


def is_frozen() -> bool:
    """True when running as the packaged .exe (only then can it replace itself)."""
    return bool(getattr(sys, "frozen", False))


def valid_repo(repo: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo or ""))


def _headers(current_version):
    return {"Accept": "application/vnd.github+json",
            "User-Agent": f"{APP_STEM}/{current_version}"}


def check_latest(repo: str, current_version: str):
    """Newest release. Uses github.com's own release pages first (no API rate limit shared
    with other apps on this connection); falls back to the GitHub API."""
    if not valid_repo(repo):
        raise UpdateError("Update source is not set (expected owner/repo).")
    try:
        info = check_latest_web(repo, current_version)
        if info is not None:
            return info
    except Exception:  # noqa: BLE001 - fall back to the API below
        pass
    return check_latest_api(repo, current_version)


def check_latest_web(repo: str, current_version: str):
    hdr = {"User-Agent": f"{APP_STEM}/{current_version}"}
    r = requests.get(f"https://github.com/{repo}/releases/latest", headers=hdr,
                     allow_redirects=False, timeout=TIMEOUT)
    loc = r.headers.get("Location", "")
    m = re.search(r"/releases/tag/([^/?#]+)$", loc)
    if r.status_code not in (301, 302, 303, 307, 308) or not m:
        return None
    tag = m.group(1)
    base = f"https://github.com/{repo}/releases/download/{tag}/"
    t = requests.get(base + CHECKSUM_NAME, headers=hdr, timeout=TIMEOUT)
    if t.status_code != 200:
        return None
    sha = (t.text.strip().split() or [""])[0].lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise UpdateError("Release has no valid SHA-256 checksum; refusing to install it.")
    return UpdateInfo(version=".".join(map(str, parse_version(tag))), tag=tag, notes="",
                      url=base + ASSET_NAME, sha256=sha, size=0,
                      page_url=f"https://github.com/{repo}/releases/tag/{tag}")


def check_latest_api(repo: str, current_version: str):
    r = requests.get(f"https://api.github.com/repos/{repo}/releases/latest",
                     headers=_headers(current_version), timeout=TIMEOUT)
    if r.status_code == 404:
        return None                                     # no releases yet (or repo is private)
    if r.status_code == 403 and "rate limit" in r.text.lower():
        raise UpdateError("GitHub rate limit reached; will retry later.")
    r.raise_for_status()
    j = r.json()
    if j.get("draft") or j.get("prerelease"):
        return None
    assets = {a.get("name"): a for a in j.get("assets") or []}
    exe = assets.get(ASSET_NAME)
    if not exe:
        return None
    sha = ""
    digest = exe.get("digest") or ""
    if digest.startswith("sha256:"):
        sha = digest.split(":", 1)[1]
    elif CHECKSUM_NAME in assets:
        t = requests.get(assets[CHECKSUM_NAME]["browser_download_url"],
                         headers=_headers(current_version), timeout=TIMEOUT)
        t.raise_for_status()
        sha = t.text.strip().split()[0] if t.text.strip() else ""
    sha = sha.lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise UpdateError("Release has no valid SHA-256 checksum; refusing to install it.")
    tag = j.get("tag_name") or ""
    return UpdateInfo(version=".".join(map(str, parse_version(tag))), tag=tag,
                      notes=(j.get("body") or "").strip(), url=exe["browser_download_url"],
                      sha256=sha, size=int(exe.get("size") or 0),
                      page_url=j.get("html_url") or f"https://github.com/{repo}/releases")


def staging_dir() -> Path:
    """Where a new version is downloaded: next to the exe, or a cache folder on a Mac."""
    if not IS_MAC:
        return Path(sys.executable).parent
    d = Path.home() / "Library" / "Caches" / "Poly AI"
    d.mkdir(parents=True, exist_ok=True)
    return d


def discard(path: Path) -> None:
    try:
        shutil.rmtree(path) if Path(path).is_dir() else Path(path).unlink()
    except OSError:
        pass


def unpack_mac(archive: Path) -> Path:
    """Unzip the verified download; returns the new .app inside it."""
    out = archive.parent / "new"
    shutil.rmtree(out, ignore_errors=True)
    r = subprocess.run(["/usr/bin/ditto", "-x", "-k", str(archive), str(out)], capture_output=True)
    discard(archive)
    apps = list(out.glob("*.app"))
    if r.returncode != 0 or len(apps) != 1:
        raise UpdateError("Couldn't unpack the update.")
    return apps[0]


def mac_bundle() -> Path:
    return Path(sys.executable).parents[2]        # Poly AI.app/Contents/MacOS/Poly AI


def apply_mac(new_app: Path, extra_args=()) -> None:
    app = mac_bundle()
    if "/AppTranslocation/" in str(app) or not os.access(app.parent, os.W_OK):
        raise UpdateError("Move Poly AI into your Applications folder, reopen it, then update.")
    old = staging_dir() / f"old-{int(time.time())}.app"
    shutil.move(str(app), str(old))
    try:
        shutil.move(str(new_app), str(app))
    except OSError:
        shutil.rmtree(app, ignore_errors=True)
        shutil.move(str(old), str(app))           # roll back
        raise
    subprocess.Popen(["/usr/bin/open", "-n", str(app), "--args", *extra_args], env=clean_env())


def download(info: UpdateInfo, dest_dir: Path, current_version: str, progress=None) -> Path:
    """Download to dest_dir/<app>.new.exe and verify size + SHA-256."""
    dest_dir = Path(dest_dir)
    part = dest_dir / f"{APP_STEM}.new.exe.part"
    final = dest_dir / f"{APP_STEM}.new.exe"
    h, got = hashlib.sha256(), 0
    try:
        with requests.get(info.url, headers=_headers(current_version), stream=True,
                          timeout=TIMEOUT) as r:
            r.raise_for_status()
            total = info.size or int(r.headers.get("Content-Length") or 0)
            with open(part, "wb") as fh:
                for chunk in r.iter_content(chunk_size=1 << 16):
                    if not chunk:
                        continue
                    fh.write(chunk)
                    h.update(chunk)
                    got += len(chunk)
                    if progress and total:
                        progress(min(100, int(got * 100 / total)))
        if info.size and got != info.size:
            raise UpdateError(f"Download incomplete ({got} of {info.size} bytes).")
        if h.hexdigest() != info.sha256:
            raise UpdateError("Downloaded file failed its checksum check; discarded.")
        os.replace(part, final)
        return unpack_mac(final) if IS_MAC else final
    except Exception:
        try:
            part.unlink()
        except OSError:
            pass
        raise


def clean_env() -> dict:
    """Environment for launching another copy of this onefile exe. Without the reset,
    PyInstaller makes the child reuse this process's temp folder, which is deleted
    when we exit, so the new version crashes on startup."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI_") and k != "_MEIPASS2"}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def self_test(exe: Path, timeout: int = 240) -> None:
    """Run `exe --self-test`; raise UpdateError unless it exits cleanly."""
    if IS_MAC:
        exe = Path(exe) / "Contents" / "MacOS" / mac_bundle().stem
        exe = exe if exe.exists() else next(exe.parent.iterdir())
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        r = subprocess.run([str(exe), "--self-test"], env=clean_env(), timeout=timeout,
                           creationflags=flags, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise UpdateError("The new version didn't finish its startup self-test.") from None
    if r.returncode != 0:
        raise UpdateError(f"The new version failed its startup self-test (code {r.returncode}).")


def apply_and_restart(new_exe: Path, extra_args=()) -> None:
    """Swap the running exe for new_exe and launch it. Caller must then quit."""
    if not is_frozen():
        raise UpdateError("Self-install only works in the packaged .exe.")
    if IS_MAC:
        return apply_mac(Path(new_exe), extra_args)
    exe = Path(sys.executable)
    new_exe = Path(new_exe)
    old = exe.with_name(f"{exe.stem}.old-{int(time.time())}.exe")
    os.replace(exe, old)                     # renaming a running exe is allowed on Windows
    try:
        os.replace(new_exe, exe)
    except OSError:
        os.replace(old, exe)                 # roll back
        raise
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([str(exe), *extra_args], cwd=str(exe.parent), close_fds=True,
                     creationflags=flags, env=clean_env())


def cleanup_old_versions() -> None:
    """Delete leftovers from a previous update (runs at startup)."""
    if not is_frozen():
        return
    if IS_MAC:
        for f in staging_dir().glob("*"):
            discard(f)
        return
    folder = Path(sys.executable).parent
    for pattern in (f"{APP_STEM}.old-*.exe", f"{Path(sys.executable).stem}.old-*.exe", f"{APP_STEM}.new.exe.part", f"{APP_STEM}.new.exe"):
        for f in folder.glob(pattern):
            try:
                f.unlink()
            except OSError:
                pass                         # still locked by the exiting old process; next time
