"""A small picture for each video: a real frame from about 10% in.

Frames are grabbed in the background, one at a time, and kept in the cache so each
video is only done once (again only if the file changes).
"""
import base64
import hashlib
import os
import subprocess
import threading

THUMB_DIR = os.path.expanduser("~/Library/Caches/Caster/thumbs")
W, H = 192, 132          # 3x the 64x44 tile, so it stays sharp on Retina screens
KEEP = 1500              # most pictures we keep; the oldest go first


def key_for(item):
    raw = f"{item['path']}|{item['size']}|{int(item.get('mtime') or 0)}"
    return hashlib.sha1(raw.encode()).hexdigest()[:20]


class Thumbs:
    def __init__(self, ffmpeg):
        self._ffmpeg = ffmpeg
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._queue = []          # (key, path, duration), in the order they're shown
        self._queued = set()
        self._failed = set()      # files ffmpeg can't read: don't keep retrying them
        os.makedirs(THUMB_DIR, exist_ok=True)
        threading.Thread(target=self._work, daemon=True).start()

    def _file(self, key):
        return os.path.join(THUMB_DIR, key + ".jpg")

    def annotate(self, items):
        """Give each item a `thumb` key when its picture is ready; queue the rest.
        Long videos first: short ones sit folded away at the bottom of the list."""
        todo = []
        for item in items:
            k = key_for(item)
            if os.path.exists(self._file(k)):
                item["thumb"] = k
            else:
                item["thumb"] = None
                if k not in self._failed:
                    todo.append((item["duration"] < 300, k, item["path"], item["duration"]))
        if todo:
            todo.sort(key=lambda t: t[0])            # stable: keeps list order within each group
            with self._lock:
                fresh = [(k, p, d) for _, k, p, d in todo if k not in self._queued]
                # what's on screen now matters more than what was asked for earlier
                self._queue = fresh + [q for q in self._queue if q[0] not in {f[0] for f in fresh}]
                self._queued.update(k for k, _, _ in fresh)
            self._wake.set()
        return items

    def images(self, keys):
        """Picture data the page can show directly, for the keys it doesn't have yet."""
        out = {}
        for k in keys[:60]:
            if not k or not k.isalnum():
                continue
            try:
                with open(self._file(k), "rb") as f:
                    out[k] = "data:image/jpeg;base64," + base64.b64encode(f.read()).decode()
            except OSError:
                pass
        return out

    # ---- background

    def _work(self):
        self._prune()
        while True:
            self._wake.wait()
            with self._lock:
                if not self._queue:
                    self._wake.clear()
                    continue
                key, path, duration = self._queue.pop(0)
            ok = self._grab(path, duration, self._file(key))
            with self._lock:
                self._queued.discard(key)
                if not ok:
                    self._failed.add(key)

    def _grab(self, path, duration, out):
        at = duration * 0.10 if duration > 20 else 0     # past intros and studio logos
        tmp = out + ".tmp.jpg"
        vf = (f"thumbnail=3,scale={W}:{H}:force_original_aspect_ratio=increase,"
              f"crop={W}:{H},setsar=1")
        cmd = [self._ffmpeg, "-v", "error", "-y", "-skip_frame", "nokey", "-ss", f"{at:.2f}",
               "-i", path, "-map", "0:v:0", "-an", "-sn", "-dn", "-vf", vf,
               "-frames:v", "1", "-q:v", "5", tmp]
        try:
            subprocess.run(cmd, capture_output=True, timeout=30)
            if os.path.getsize(tmp) > 0:
                os.replace(tmp, out)
                return True
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False

    def _prune(self):
        try:
            files = [os.path.join(THUMB_DIR, f) for f in os.listdir(THUMB_DIR)]
        except OSError:
            return
        for f in files:
            if f.endswith(".tmp.jpg"):
                os.remove(f)
        pics = sorted((f for f in files if f.endswith(".jpg") and not f.endswith(".tmp.jpg")),
                      key=os.path.getmtime, reverse=True)
        for f in pics[KEEP:]:
            os.remove(f)
