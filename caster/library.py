"""Find the user's videos in their chosen folders, newest first."""
import json
import os
import re
import subprocess
import threading
import time

SUPPORT_DIR = os.path.expanduser("~/Library/Application Support/Caster")
SETTINGS = os.path.join(SUPPORT_DIR, "settings.json")
DURATIONS = os.path.join(SUPPORT_DIR, "durations.json")

VIDEO_EXT = {".mkv", ".mp4", ".m4v", ".avi", ".mov", ".webm", ".ts", ".m2ts",
             ".wmv", ".flv", ".mpg", ".mpeg", ".divx", ".ogv"}
SKIP_DIRS = {"node_modules", "__pycache__", "Library", "Applications"}
MIN_SECONDS = 5 * 60
MIN_BYTES = 20 * 1024 * 1024     # anything smaller is never a 5+ minute video worth listing
MAX_DEPTH = 6
MAX_PROBE = 400                   # newest files we check durations for


# ---------------------------------------------------------------- titles

_CUT = re.compile(
    r"\b(S\d{1,2}E\d{1,3}|\d{1,2}x\d{2}|(19|20)\d{2}|2160p|1080p|720p|480p|4k|uhd|hdr|"
    r"web[- ]?dl|webrip|bluray|blu[- ]?ray|brrip|bdrip|dvdrip|hdtv|x26[45]|h\.?26[45]|hevc|"
    r"aac|ac3|ddp?5|atmos|remux|proper|repack|extended|unrated|multi)\b", re.I)


def pretty_title(path):
    """'Harry.Potter.S01E01.720p.HEVC.x265-MeGusta[EZTVx.to]' -> title + extras."""
    name = os.path.splitext(os.path.basename(path))[0]
    name = re.sub(r"\[[^\]]*\]|\{[^}]*\}", " ", name)          # [EZTVx.to]
    spaced = re.sub(r"[._]+", " ", name).strip()
    ep = re.search(r"\bS(\d{1,2})E(\d{1,3})\b", spaced, re.I) or re.search(r"\b(\d{1,2})x(\d{2})\b", spaced)
    year = re.search(r"\b((?:19|20)\d{2})\b", spaced)
    res = re.search(r"\b(2160p|1080p|720p|480p|4k)\b", spaced, re.I)
    m = _CUT.search(spaced)
    title = spaced[:m.start()] if m and m.start() > 0 else spaced
    title = re.sub(r"[\s\-()]+$", "", title).strip() or spaced
    extras = []
    if ep:
        extras.append(f"S{int(ep.group(1)):02d}E{int(ep.group(2)):02d}")
    elif year and year.start() > 0:
        extras.append(year.group(1))
    if res:
        extras.append(res.group(1).lower().replace("4k", "4K"))
    return title, extras


# ---------------------------------------------------------------- storage


def _load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def _save(path, data):
    os.makedirs(SUPPORT_DIR, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


# ---------------------------------------------------------------- library


class Library:
    def __init__(self, ffprobe):
        self._ffprobe = ffprobe
        self._lock = threading.Lock()
        settings = _load(SETTINGS, {})
        default = [os.path.expanduser("~/Downloads")]
        self._folders = [f for f in settings.get("folders", default)]
        self._hide_short = False  # every video in the folders is listed, whatever its length
        self._star = settings.get("star")   # None, "opened" or "dismissed": the GitHub star note
        self._durations = _load(DURATIONS, {})
        self._items = []
        self._scanning = False
        self._scanned_once = False
        self._last_scan = 0

    # ---- folders

    def folders(self):
        home = os.path.expanduser("~")
        with self._lock:
            return [{"path": f, "label": f.replace(home, "~", 1), "missing": not os.path.isdir(f)}
                    for f in self._folders]

    def add_folder(self, path):
        path = os.path.abspath(path)
        with self._lock:
            if path in self._folders:
                return
            self._folders.append(path)
            self._save_settings()
        self.rescan()

    def remove_folder(self, path):
        with self._lock:
            self._folders = [f for f in self._folders if f != path]
            self._save_settings()
        self.rescan()

    def hide_short(self):
        return self._hide_short

    def set_hide_short(self, on):
        with self._lock:
            self._hide_short = bool(on)
            self._save_settings()
        self.rescan()

    def star_state(self):
        return self._star

    def set_star_state(self, state):
        with self._lock:
            self._star = state
            self._save_settings()

    def _save_settings(self):
        _save(SETTINGS, {"folders": self._folders, "hide_short": self._hide_short, "star": self._star})

    # ---- scanning

    def rescan(self, if_older_than=0):
        with self._lock:
            if self._scanning or time.time() - self._last_scan < if_older_than:
                return
            self._scanning = True
        threading.Thread(target=self._scan, daemon=True).start()

    def _walk(self, root):
        root_depth = root.rstrip(os.sep).count(os.sep)
        for dirpath, dirnames, filenames in os.walk(root, onerror=lambda e: None):
            if dirpath.count(os.sep) - root_depth >= MAX_DEPTH:
                dirnames[:] = []
            dirnames[:] = [d for d in dirnames if not d.startswith(".")
                           and d not in SKIP_DIRS and not d.endswith((".app", ".photoslibrary", ".bundle"))]
            for fn in filenames:
                if fn.startswith(".") or os.path.splitext(fn)[1].lower() not in VIDEO_EXT:
                    continue
                if fn.endswith(".cast.mp4") or ".part" in fn or fn.endswith(".crdownload"):
                    continue
                yield os.path.join(dirpath, fn)

    def _duration(self, path, st):
        key = f"{path}|{st.st_size}|{int(st.st_mtime)}"
        if key in self._durations:
            return self._durations[key]
        try:
            out = subprocess.run([self._ffprobe, "-v", "error", "-show_entries", "format=duration",
                                  "-of", "csv=p=0", path], capture_output=True, text=True, timeout=10)
            d = float(out.stdout.strip() or 0)
        except Exception:
            d = 0.0
        self._durations[key] = d
        return d

    def _scan(self):
        try:
            with self._lock:
                folders = list(self._folders)
            found = {}
            for root in folders:
                if not os.path.isdir(root):
                    continue
                for p in self._walk(root):
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    if self._hide_short and st.st_size < MIN_BYTES:
                        continue
                    added = getattr(st, "st_birthtime", st.st_mtime)
                    found[p] = (max(added, st.st_mtime), st)
            newest = sorted(found.items(), key=lambda kv: kv[1][0], reverse=True)[:MAX_PROBE]
            items = []
            for p, (added, st) in newest:
                d = self._duration(p, st)
                if d <= 0 or (self._hide_short and d < MIN_SECONDS):
                    continue
                title, extras = pretty_title(p)
                items.append({"path": p, "title": title, "extras": extras, "duration": d,
                              "added": added, "size": st.st_size, "mtime": st.st_mtime,
                              "folder": os.path.basename(os.path.dirname(p))})
                if len(items) % 20 == 0:  # show results as they come in
                    with self._lock:
                        self._items = list(items)
            # forget durations of files that are gone
            live = {f"{p}|{st.st_size}|{int(st.st_mtime)}" for p, (_, st) in found.items()}
            self._durations = {k: v for k, v in self._durations.items() if k in live}
            _save(DURATIONS, self._durations)
            with self._lock:
                self._items = items
        finally:
            with self._lock:
                self._scanning = False
                self._scanned_once = True
                self._last_scan = time.time()

    def videos(self, query=""):
        with self._lock:
            items, scanning, once = list(self._items), self._scanning, self._scanned_once
        q = query.strip().lower()
        if q:
            words = q.split()
            items = [i for i in items
                     if all(w in (i["title"] + " " + " ".join(i["extras"]) + " " + os.path.basename(i["path"])).lower()
                            for w in words)]
        return {"items": items[:200], "scanning": scanning or not once, "total": len(items)}
