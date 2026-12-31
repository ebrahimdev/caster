"""Caster: the app window. HTML interface in ui/, logic in engine.py."""
import os
import signal
import subprocess
import sys
import threading
import time
import webbrowser

import webview
from webview.dom import DOMEventHandler

from caster.engine import FFMPEG, FFPROBE, Engine
from caster.library import Library
from caster.thumbs import Thumbs
from caster.updater import Updater

REPO_URL = "https://github.com/ebrahimdev/caster"

VIDEO_TYPES = ("Videos (*.mkv;*.mp4;*.m4v;*.avi;*.mov;*.webm;*.ts;*.wmv;*.flv;*.mpg;*.mpeg)",
               "All files (*.*)")


def ui_path():
    base = getattr(sys, "_MEIPASS", os.path.join(os.path.dirname(__file__), ".."))
    return os.path.join(base, "ui", "index.html")


class Api:
    """Methods the page can call as window.pywebview.api.<name>()."""

    def __init__(self, engine, library, updater, thumbs=None):
        self._engine = engine   # leading underscore: not exposed to the page
        self._library = library
        self._updater = updater
        self._thumbs = thumbs
        self._quitting = False
        self._window = None

    # ---- updates

    def update_info(self):
        self._updater.check_soon()
        info = self._updater.info()
        if info["state"] == "restarting" and not self._quitting:
            # the new version is in place and opens the moment this one is gone
            self._quitting = True
            threading.Thread(target=self._quit_for_update, daemon=True).start()
        return info

    def _quit_for_update(self):
        time.sleep(0.5)                      # let "Restarting…" show for a moment
        done = threading.Thread(target=self._engine.shutdown, daemon=True)
        done.start()
        done.join(3)                         # never wait on a TV or the network for long
        os._exit(0)

    # ---- the "star on GitHub" note, shown once someone has finished a video

    def star_info(self):
        show = self._library.star_state() is None and self._engine.watched_count() >= 1
        return {"show": show}

    def star(self, action):
        if action == "open":
            webbrowser.open(REPO_URL)
            self._library.set_star_state("opened")
        elif action == "dismiss":
            self._library.set_star_state("dismissed")

    def check_update(self):
        self._updater.check_now()

    def install_update(self):
        self._updater.install()

    # ---- library

    def videos(self, query=""):
        self._library.rescan(if_older_than=60)  # pick up new downloads
        res = self._library.videos(query or "")
        for item in res["items"]:
            item["watch"] = self._engine.watch_info(item["path"])
        if self._thumbs:
            self._thumbs.annotate(res["items"])
        return res

    def thumbs(self, keys):
        return self._thumbs.images(list(keys or [])) if self._thumbs else {}

    def refresh(self):
        self._library.rescan()

    def play(self, path):
        self._engine.open(path)

    def folders(self):
        return {"folders": self._library.folders()}

    def add_folder(self):
        picked = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        if picked:
            self._library.add_folder(picked[0] if isinstance(picked, (list, tuple)) else picked)

    def remove_folder(self, path):
        self._library.remove_folder(path)

    # ---- playback

    def state(self):
        return self._engine.state()

    def devices(self):
        return self._engine.devices()

    def select_device(self, uuid):
        self._engine.select(uuid)

    def choose_file(self):
        picked = self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=VIDEO_TYPES)
        if picked:
            self._engine.open(picked[0])

    def toggle(self):
        self._engine.toggle()

    def seek(self, seconds):
        self._engine.seek(seconds)

    def skip(self, delta):
        self._engine.skip(delta)

    def set_subs(self, on):
        self._engine.set_subs(on)

    def restart(self):
        self._engine.restart()

    def stop(self):
        self._engine.stop()

    def cancel(self):
        self._engine.cancel()


def _close_other_copies():
    """Only one Caster at a time. An older version that didn't quit after an update
    would otherwise stay open next to this one."""
    if not getattr(sys, "frozen", False):
        return
    out = subprocess.run(["pgrep", "-f", sys.executable], capture_output=True, text=True).stdout
    others = [int(p) for p in out.split() if p.isdigit() and int(p) != os.getpid()]
    for pid in others:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.time() + 3
    for pid in others:
        while time.time() < deadline:
            try:
                os.kill(pid, 0)
            except OSError:
                break
            time.sleep(0.1)
        else:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def main():
    _close_other_copies()
    engine = Engine()
    library = Library(FFPROBE)
    library.rescan()
    updater = Updater()
    api = Api(engine, library, updater, Thumbs(FFMPEG))
    window = webview.create_window(
        "Caster", ui_path(), js_api=api, width=460, height=660,
        resizable=False, background_color="#17181B")
    api._window = window

    def on_drop(e):
        files = (e.get("dataTransfer") or {}).get("files") or []
        for f in files:
            path = f.get("pywebviewFullPath")
            if path:
                engine.open(path)
                break

    def wire_up():
        doc = window.dom.document
        doc.events.dragover += DOMEventHandler(lambda e: None, True, True)
        doc.events.drop += DOMEventHandler(on_drop, True, True)

    window.events.closed += engine.shutdown
    webview.start(wire_up)


if __name__ == "__main__":
    main()
