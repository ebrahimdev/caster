"""Remembers where you stopped in each video."""
import json
import os
import threading
import time

from caster.library import SUPPORT_DIR

FILE = os.path.join(SUPPORT_DIR, "progress.json")
MIN_RESUME = 60        # don't bother resuming in the first minute
END_MARGIN = 0.95      # 95% watched (or the last 3 minutes) counts as finished
END_SECONDS = 180


def key_for(path):
    try:
        return f"{os.path.abspath(path)}|{os.path.getsize(path)}"
    except OSError:
        return os.path.abspath(path)


class Progress:
    def __init__(self):
        self._lock = threading.Lock()
        try:
            with open(FILE) as f:
                self._data = json.load(f)
        except Exception:
            self._data = {}
        self._dirty_at = 0

    def get(self, path):
        with self._lock:
            return dict(self._data.get(key_for(path), {}))

    def resume_point(self, path):
        e = self.get(path)
        pos, dur = e.get("pos", 0), e.get("dur", 0)
        if e.get("watched") or pos < MIN_RESUME or (dur and pos >= dur - 10):
            return 0
        return pos

    def update(self, path, pos, dur, force=False):
        if not path or not dur:
            return
        finished = pos >= dur * END_MARGIN or pos >= dur - END_SECONDS
        with self._lock:
            self._data[key_for(path)] = {"pos": 0 if finished else round(pos, 1), "dur": round(dur, 1),
                                         "watched": finished, "at": time.time()}
            now = time.time()
            if force or now - self._dirty_at > 5:   # write at most every 5 s while playing
                self._dirty_at = now
                self._save()

    def mark_watched(self, path, dur):
        self.update(path, dur, dur, force=True)

    def watched_count(self):
        with self._lock:
            return sum(1 for e in self._data.values() if e.get("watched"))

    def summary(self, path):
        """For the list: fraction watched and whether it's finished."""
        e = self.get(path)
        dur = e.get("dur") or 0
        return {"fraction": (e.get("pos", 0) / dur) if dur else 0,
                "left": max(0, dur - e.get("pos", 0)) if dur else 0,
                "watched": bool(e.get("watched"))}

    def _save(self):
        # keep the 500 most recent entries
        items = sorted(self._data.items(), key=lambda kv: kv[1].get("at", 0), reverse=True)[:500]
        self._data = dict(items)
        os.makedirs(SUPPORT_DIR, exist_ok=True)
        tmp = FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self._data, f)
        os.replace(tmp, FILE)
