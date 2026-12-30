"""Keeps Caster up to date from GitHub Releases.

check()    -> is a newer release out? (once at launch, then every few hours)
install()  -> download the DMG for this Mac, verify the app inside, swap it in, relaunch.
"""
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import ssl
import urllib.request

import certifi

from caster import __version__

REPO = "ebrahimdev/caster"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
BUNDLE_ID = "io.github.caster.app"
CHECK_EVERY = 3600            # GitHub allows 60 unauthenticated checks an hour
# Use the certificates we ship: the bundled OpenSSL looks for them where the build
# machine keeps them, which doesn't exist on people's Macs.
TLS = ssl.create_default_context(cafile=certifi.where())
UPDATE_DIR = os.path.expanduser("~/Library/Caches/Caster/update")


def _version(tag):
    try:
        return tuple(int(x) for x in tag.lstrip("v").split("."))
    except ValueError:
        return (0,)


def _arch_label():
    return "arm64" if platform.machine() == "arm64" else "intel"


def current_app():
    """Path of the running Caster.app, or None when running from source."""
    if not getattr(sys, "frozen", False):
        return None
    path = os.path.abspath(sys.executable)          # .../Caster.app/Contents/MacOS/Caster
    while path != "/" and not path.endswith(".app"):
        path = os.path.dirname(path)
    return path if path.endswith(".app") else None


def _install_target(app):
    """Where the new version goes: in place, unless we're running from somewhere temporary."""
    temporary = (not app or "/AppTranslocation/" in app or app.startswith("/Volumes/")
                 or not os.access(os.path.dirname(app), os.W_OK))
    return "/Applications/Caster.app" if temporary else app


def _team_id(app):
    out = subprocess.run(["codesign", "-dv", app], capture_output=True, text=True).stderr
    for line in out.splitlines():
        if line.startswith("TeamIdentifier="):
            team = line.split("=", 1)[1].strip()
            return None if team == "not set" else team
    return None


class Updater:
    def __init__(self):
        self._lock = threading.Lock()
        self._s = {"available": False, "version": None, "notes_url": None,
                   "state": "idle", "progress": 0, "error": None,
                   "checking": False, "check": None}   # check: None, "ok" or "offline"
        self._asset = None
        self._last_check = 0

    def info(self):
        with self._lock:
            s = dict(self._s)
        s["current"] = __version__
        s["can_install"] = current_app() is not None
        return s

    def _set(self, **kw):
        with self._lock:
            self._s.update(kw)

    # ---- checking

    def check_soon(self):
        if time.time() - self._last_check < CHECK_EVERY:
            return
        self.check_now()

    def check_now(self):
        """Ask GitHub right away (the "Check for updates" link)."""
        if self._s["state"] != "idle" or self._s["checking"]:
            return
        self._last_check = time.time()
        self._set(checking=True)
        threading.Thread(target=self._check, daemon=True).start()

    def _check(self):
        try:
            self._ask_github()
            self._set(checking=False, check="ok")
        except Exception:
            self._set(checking=False, check="offline")   # offline or GitHub unreachable: try again later

    def _ask_github(self):
        req = urllib.request.Request(LATEST, headers={"Accept": "application/vnd.github+json",
                                                      "User-Agent": "Caster-updater"})
        with urllib.request.urlopen(req, timeout=10, context=TLS) as r:
            rel = json.load(r)
        if rel.get("draft") or rel.get("prerelease"):
            return
        tag = rel.get("tag_name", "")
        want = f"Caster-{_arch_label()}.dmg"
        asset = next((a for a in rel.get("assets", []) if a.get("name") == want), None)
        if asset and _version(tag) > _version(__version__):
            self._asset = asset
            self._set(available=True, version=tag.lstrip("v"), notes_url=rel.get("html_url"))

    # ---- installing

    def install(self):
        if not self._asset or self._s["state"] not in ("idle", "failed"):
            return
        self._set(state="downloading", progress=0, error=None)
        threading.Thread(target=self._install, daemon=True).start()

    def _install(self):
        mount = None
        try:
            os.makedirs(UPDATE_DIR, exist_ok=True)
            dmg = os.path.join(UPDATE_DIR, self._asset["name"])
            req = urllib.request.Request(self._asset["browser_download_url"],
                                         headers={"User-Agent": "Caster-updater"})
            with urllib.request.urlopen(req, timeout=30, context=TLS) as r, open(dmg + ".part", "wb") as f:
                total = int(r.headers.get("Content-Length") or self._asset.get("size") or 0)
                done = 0
                while True:
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if total:
                        self._set(progress=min(99, int(done * 100 / total)))
            os.replace(dmg + ".part", dmg)

            self._set(state="installing", progress=100)
            mount = tempfile.mkdtemp(prefix="caster-update-")
            subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen",
                            "-mountpoint", mount, dmg], check=True, capture_output=True)
            new_app = os.path.join(mount, "Caster.app")
            self._verify(new_app)

            app = current_app()
            target = _install_target(app)
            staged = target + ".new"
            old = target + ".old"
            for p in (staged, old):
                shutil.rmtree(p, ignore_errors=True)
            subprocess.run(["ditto", new_app, staged], check=True, capture_output=True)
            if os.path.exists(target):
                os.rename(target, old)
            os.rename(staged, target)
            shutil.rmtree(old, ignore_errors=True)
        except Exception as e:
            self._set(state="failed", error=f"Couldn't update: {e}"[:200])
            return
        finally:
            # clean up before we announce the restart: the app quits right after that
            if mount:
                subprocess.run(["hdiutil", "detach", "-quiet", mount], capture_output=True)
                shutil.rmtree(mount, ignore_errors=True)
            shutil.rmtree(UPDATE_DIR, ignore_errors=True)
        self._relaunch(target)
        self._set(state="restarting")

    def _relaunch(self, target):
        """Open the new version once this one has quit (and make sure it does)."""
        script = ('p=$1; i=0; while kill -0 "$p" 2>/dev/null && [ $i -lt 50 ]; do sleep 0.2; i=$((i+1)); done; '
                  'kill -9 "$p" 2>/dev/null; sleep 0.3; open -n "$2"')
        subprocess.Popen(["/bin/sh", "-c", script, "relaunch", str(os.getpid()), target],
                         start_new_session=True)

    def _verify(self, new_app):
        plist = os.path.join(new_app, "Contents", "Info.plist")

        def read(key):
            return subprocess.run(["/usr/libexec/PlistBuddy", "-c", f"Print :{key}", plist],
                                  capture_output=True, text=True).stdout.strip()

        if read("CFBundleIdentifier") != BUNDLE_ID:
            raise RuntimeError("the download isn't Caster")
        if _version(read("CFBundleShortVersionString")) <= _version(__version__):
            raise RuntimeError("the download isn't newer")
        if subprocess.run(["codesign", "--verify", "--deep", "--strict", new_app],
                          capture_output=True).returncode != 0:
            raise RuntimeError("the download is damaged")
        # Once releases are signed with a Developer ID, only accept the same developer.
        mine = _team_id(current_app()) if current_app() else None
        if mine and _team_id(new_app) != mine:
            raise RuntimeError("the download is signed by someone else")

    def restarting(self):
        return self._s["state"] == "restarting"
