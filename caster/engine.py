"""Caster engine: find TVs (Chromecast + DLNA), prepare a video, serve it, control playback.

The UI talks to one Engine object. Everything slow (discovery, conversion,
connecting) runs on background threads; the UI polls `state()`.
"""
import hashlib
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time

import pychromecast

from caster.library import pretty_title
from caster.progress import Progress
from caster.stream import SEG, Stream
from caster.devices import CastDevice, discover_dlna

# ---------------------------------------------------------------- paths


def _find_bin(name):
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = []
    if getattr(sys, "_MEIPASS", None):  # inside the built app
        candidates.append(os.path.join(sys._MEIPASS, "bin", name))
    candidates.append(os.path.join(here, "..", "vendor", "ffmpeg", "bin", name))
    for c in candidates:
        if os.path.exists(c):
            return os.path.abspath(c)
    return shutil.which(name) or name


FFMPEG = _find_bin("ffmpeg")
FFPROBE = _find_bin("ffprobe")
CACHE_DIR = os.path.expanduser("~/Library/Caches/Caster")
KEEP_CACHED = 3  # converted videos to keep around for instant replays
MIN_STREAM_SPEED = 1.2  # converting slower than this (x real time) would stall: convert first

# ---------------------------------------------------------------- media rules

TEXT_SUBS = ("subrip", "ass", "ssa", "mov_text", "webvtt", "text")
ENGLISH_WORDS = set(
    "the you and to of a is it that what i in this we he be for not are have "
    "was my me your on with do don't just all".split())
# ISO 639-1 -> the 639-2 codes video files use
LANG3 = {"en": ("eng",), "fr": ("fre", "fra"), "de": ("ger", "deu"), "es": ("spa",),
         "it": ("ita",), "pt": ("por",), "ru": ("rus",), "ja": ("jpn",),
         "zh": ("chi", "zho"), "ko": ("kor",), "ar": ("ara",), "fa": ("per", "fas"),
         "tr": ("tur",), "pl": ("pol",), "nl": ("dut", "nld"), "sv": ("swe",),
         "da": ("dan",), "no": ("nor", "nob"), "fi": ("fin",), "el": ("gre", "ell"),
         "he": ("heb",), "hi": ("hin",), "uk": ("ukr",), "cs": ("cze", "ces"),
         "hu": ("hun",), "ro": ("rum", "ron"), "vi": ("vie",), "th": ("tha",),
         "id": ("ind",)}


def user_language():
    try:
        out = subprocess.run(["defaults", "read", "-g", "AppleLanguages"],
                             capture_output=True, text=True, timeout=3).stdout
        m = re.search(r'"?([a-z]{2})', out)
        if m:
            return m.group(1)
    except Exception:
        pass
    return "en"


def probe(path):
    out = subprocess.run(
        [FFPROBE, "-v", "error", "-show_entries",
         "stream=index,codec_type,codec_name,pix_fmt,width,height:"
         "stream_tags=language,title:stream_disposition=forced:format=duration",
         "-of", "json", path],
        capture_output=True, text=True)
    if out.returncode != 0:
        raise ValueError("This doesn't look like a video file.")
    info = json.loads(out.stdout)
    streams = info.get("streams", [])
    video = next((s for s in streams if s["codec_type"] == "video"
                  and s.get("codec_name") not in ("mjpeg", "png")), None)
    if not video:
        raise ValueError("This file has no video in it.")
    audio = next((s for s in streams if s["codec_type"] == "audio"), None)
    subs = [s for s in streams if s["codec_type"] == "subtitle"
            and s.get("codec_name") in TEXT_SUBS]
    return {"video": video, "audio": audio, "subs": subs,
            "duration": float(info.get("format", {}).get("duration") or 0)}


def plan_for(path, media, device):
    """Decide what has to happen for the TV to play this file."""
    v, a = media["video"], media["audio"]
    hevc_ok = device.can_play_hevc()
    vcodec, pix = v.get("codec_name"), v.get("pix_fmt", "")
    big = (v.get("width") or 0) > 1920 and not hevc_ok  # old ones top out at 1080p
    video_ok = not big and (
        (vcodec == "h264" and pix in ("yuv420p", "yuvj420p"))
        or (vcodec == "hevc" and hevc_ok and pix in ("yuv420p", "yuv420p10le")))
    audio_ok = a is None or a.get("codec_name") in ("aac", "mp3")
    is_mp4 = path.lower().endswith((".mp4", ".m4v"))
    return {"video_copy": video_ok, "audio_copy": audio_ok,
            "direct": video_ok and audio_ok and is_mp4,
            "height": min(v.get("height") or 1080, 1080)}


def pick_subtitles(media, lang):
    """Choose the subtitle track to show: the user's language, else English."""
    subs = media["subs"]
    if not subs:
        return None, None

    def tagged(codes):
        return [s for s in subs
                if (s.get("tags", {}).get("language") or "").lower() in codes
                and not s.get("disposition", {}).get("forced")]

    for codes in (LANG3.get(lang, ()), ("eng", "en")):
        hits = tagged(codes) if codes else []
        if hits:
            return hits, False
    if any(s.get("tags", {}).get("language") not in (None, "", "und") for s in subs):
        return None, None  # tracks are labeled, none in a language we want
    return subs, True      # untagged: read them and find the English one


def extract_subtitles(path, candidates, guess_english, out_vtt):
    tmpdir = out_vtt + ".d"
    os.makedirs(tmpdir, exist_ok=True)
    args = []
    for s in candidates[:60]:
        args += ["-map", f"0:{s['index']}", os.path.join(tmpdir, f"{s['index']}.vtt")]
    subprocess.run([FFMPEG, "-v", "error", "-y", "-i", path, *args],
                   capture_output=True)
    best, best_key = None, None
    for s in candidates[:60]:
        f = os.path.join(tmpdir, f"{s['index']}.vtt")
        if not os.path.exists(f):
            continue
        text = open(f, encoding="utf-8", errors="ignore").read()
        if text.count("-->") < 5:
            continue
        if guess_english:
            words = re.findall(r"\w+", re.sub(r"\d\d:\d\d\S*", "", text).lower())
            if sum(w in ENGLISH_WORDS for w in words) / max(1, len(words)) < 0.15:
                continue
        key = text.count("[")  # prefer plain subs over [sound descriptions]
        if best_key is None or key < best_key:
            best, best_key = f, key
        if not guess_english:
            break
    if best:
        os.replace(best, out_vtt)
    shutil.rmtree(tmpdir, ignore_errors=True)
    return out_vtt if best else None


def prune_cache(startup=False):
    """Keep the cache small. Chunk folders are only swept at startup: the current
    video may still be playing from its chunks."""
    try:
        files = [os.path.join(CACHE_DIR, f) for f in os.listdir(CACHE_DIR)]
    except FileNotFoundError:
        return
    for f in files:
        if f.endswith(".part"):
            os.remove(f)
        elif startup and f.endswith("-hls") and os.path.isdir(f):
            shutil.rmtree(f, ignore_errors=True)
    videos = sorted((f for f in files if f.endswith(".mp4")),
                    key=os.path.getmtime, reverse=True)
    for f in videos[KEEP_CACHED:]:
        for extra in (f, f[:-4] + ".vtt"):
            if os.path.exists(extra):
                os.remove(extra)


# ---------------------------------------------------------------- file server


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    files = {}  # url path -> (file path, mime)


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.end_headers()

    def do_HEAD(self):
        self._serve(False)

    def do_GET(self):
        self._serve(True)

    def _serve(self, body):
        path = self.path.split("?")[0]
        stream = getattr(self.server, "stream", None)
        if stream and path.startswith("/hls/"):
            name = path[5:]
            if name == "playlist.m3u8":
                entry = (stream.playlist, "application/vnd.apple.mpegurl")
            elif name.startswith("seg_") and name.endswith(".ts"):
                try:
                    i = int(name[4:-3])
                except ValueError:
                    i = -1
                if not stream.ensure(i):
                    self.send_error(404)
                    return
                entry = (stream.seg_path(i), "video/mp2t")
            else:
                entry = None
        else:
            entry = self.server.files.get(path)
        if not entry or not os.path.exists(entry[0]):
            self.send_error(404)
            return
        path, mime = entry
        size = os.path.getsize(path)
        start, end = 0, size - 1
        m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                if m.group(2):
                    end = min(int(m.group(2)), size - 1)
            else:
                start = max(0, size - int(m.group(2)))
            if start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", mime)
        if mime.startswith("video/"):
            # what DLNA TVs look for (harmless for Chromecast)
            self.send_header("transferMode.dlna.org", "Streaming")
            self.send_header("contentFeatures.dlna.org",
                             "DLNA.ORG_OP=01;DLNA.ORG_CI=0;DLNA.ORG_FLAGS=01700000000000000000000000000000")
            if getattr(self.server, "caption_url", None):
                self.send_header("CaptionInfo.sec", self.server.caption_url)
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        if not body:
            return
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the TV drops connections when seeking

    def log_message(self, *a):
        pass


# ---------------------------------------------------------------- engine


class Engine:
    def __init__(self):
        self._lock = threading.Lock()
        self._casts = {}          # device id -> CastDevice / DlnaDevice
        self._selected = None     # device id
        self._cast = None         # the device currently playing
        self._proc = None         # running ffmpeg
        self._session = 0         # bumps on every new video / cancel; stale threads go quiet
        self._stream = None       # convert-while-playing chunks for the current video
        self._pending = (None, 0) # pause/play just requested, shown until the TV confirms
        self._awake = None
        self._seen_active = False
        self._progress = Progress()
        self._src = None            # the original file being watched
        self._resumed_from = 0
        self._lang = user_language()
        self._s = {"screen": "drop", "error": None, "title": None, "info": None,
                   "progress": 0, "eta": None, "has_subs": False, "subs_on": True,
                   "player": None, "pos": 0, "dur": 0}
        os.makedirs(CACHE_DIR, exist_ok=True)
        prune_cache(startup=True)

        self._server = _Server(("0.0.0.0", 0), _Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        # Discovery keeps running for the app's whole life (connections need it).
        self._browser = pychromecast.get_chromecasts(
            blocking=False, callback=lambda cast: self._found(CastDevice(cast)))
        self._alive_dlna = True
        threading.Thread(target=self._dlna_loop, daemon=True).start()

    # ---- discovery

    def _found(self, device):
        with self._lock:
            if device.kind == "dlna":
                # a TV with Chromecast built in can show up both ways: prefer Chromecast
                if any(d.kind == "chromecast" and d.name == device.name for d in self._casts.values()):
                    return
            self._casts[device.id] = device
            if self._selected is None or (device.kind == "chromecast"
                                          and self._casts[self._selected].kind == "dlna"
                                          and self._cast is None):
                self._selected = device.id   # default to a Chromecast when there is one

    def _dlna_loop(self):
        """Look for DLNA TVs now and then (they don't announce themselves like Chromecasts)."""
        delay = 2
        while self._alive_dlna:
            for dev in discover_dlna():
                if dev.id not in self._casts:
                    self._found(dev)
            time.sleep(delay)
            delay = min(60, delay * 2)

    def devices(self):
        with self._lock:
            return [{"id": u, "name": d.name, "model": d.model, "kind": d.kind,
                     "selected": u == self._selected}
                    for u, d in sorted(self._casts.items(), key=lambda kv: kv[1].name.lower())]

    def select(self, uuid):
        with self._lock:
            if uuid in self._casts:
                self._selected = uuid

    # ---- state for the UI

    def state(self):
        with self._lock:
            s = dict(self._s)
            cast = self._casts.get(self._selected)
            s["device"] = cast.name if cast else None
            s["subs_toggle"] = (self._cast or cast).subs_toggle if (self._cast or cast) else True
            s["resumed_from"] = self._resumed_from
            s["src"] = self._src if s["screen"] != "drop" else None
            stream = self._stream
        if stream and s["screen"] != "drop":
            s["stream"] = True
            s["stream_done"] = stream.complete()
            s["stream_left"] = stream.remaining_seconds()
        else:
            s["stream"] = False
        if s["screen"] == "playing" and self._cast:
            st = self._cast.status()
            s["player"] = st.player_state
            want, _ = self._pending_player()
            if want and st.player_state != want:
                s["player"] = want                  # instant feedback while the TV catches up
            elif want:
                self._pending = (None, 0)          # the TV confirmed
            s["pos"] = st.adjusted_current_time or 0
            s["dur"] = st.duration or s["dur"]
            if stream:
                s["ready_upto"] = s["dur"] if s["stream_done"] else stream.ready_from(s["pos"])
            if st.player_state in ("PLAYING", "BUFFERING", "PAUSED"):
                self._seen_active = True
                if s["pos"] > 1 and s["dur"]:
                    self._progress.update(self._src, s["pos"], s["dur"])
            elif (st.player_state == "IDLE" and self._seen_active
                  and st.idle_reason in ("FINISHED", "CANCELLED", "ERROR", "INTERRUPTED")):
                if st.idle_reason == "FINISHED":
                    self._progress.mark_watched(self._src, s["dur"])
                self._finish("The TV couldn't play this video." if st.idle_reason == "ERROR" else None)
                return self.state()
        return s

    def _set(self, token=None, **kw):
        with self._lock:
            if token is not None and token != self._session:
                return  # a video we've since switched away from
            self._s.update(kw)

    def _alive(self, token):
        return token == self._session

    # ---- the main flow

    def open(self, path):
        """Play a video. If another one is playing or getting ready, switch to this one."""
        active = self._s["screen"] != "drop"
        if active and path == self._src:
            return  # already the current video
        if not path or not os.path.isfile(path):
            self._set(error="That file can't be opened.")
            return
        with self._lock:
            cast = self._casts.get(self._selected)
        if not cast:
            self._set(error="No TV found yet. Check it's on and on the same Wi-Fi.")
            return
        if active:
            self._end_current()             # stop the old video (its spot is saved)
        self._session += 1
        token = self._session
        self._src = path
        self._resumed_from = self._progress.resume_point(path)
        name, extras = pretty_title(path)
        title = " · ".join([name] + [e for e in extras if e[:1] == "S" or e.isdigit()])
        self._set(screen="preparing", error=None, title=title, info="Checking the video…",
                  progress=0, eta=None, has_subs=False, subs_on=True, pos=0, dur=0)
        threading.Thread(target=self._prepare_and_play, args=(path, cast, title, token),
                         daemon=True).start()

    def _end_current(self):
        """Stop whatever is playing or converting, remembering where we were."""
        self._save_position()
        self._session += 1                 # old prep thread: everything it does is now ignored
        if self._proc:
            try:
                self._proc.terminate()
            except Exception:
                pass
        if self._cast:
            try:
                self._cast.stop()
            except Exception:
                pass
        self._cast = None
        self._resumed_from = 0
        self._close_stream()

    def _close_stream(self):
        if self._stream:
            self._stream.close()
            self._stream = None
            self._server.stream = None

    def _prepare_and_play(self, path, cast, title, token):
        try:
            self._keep_awake(True)
            media = probe(path)
            plan = plan_for(path, media, cast)
            st = os.stat(path)
            key = hashlib.sha1(f"{path}|{st.st_size}|{st.st_mtime}|{plan}".encode()).hexdigest()[:16]
            base = os.path.join(CACHE_DIR, key)

            vtt = base + ".vtt"
            if not os.path.exists(vtt):
                cands, guess = pick_subtitles(media, self._lang)
                if cands:
                    self._set(token, info="Finding subtitles…")
                    extract_subtitles(path, cands, guess, vtt)
            vtt = vtt if os.path.exists(vtt) else None

            cached = base + ".mp4"
            if plan["direct"]:
                video, hls = path, False
            elif os.path.exists(cached):
                video, hls = cached, False
                os.utime(cached)  # mark as recently used for the cache
            elif plan["video_copy"]:
                # only the audio/container needs fixing: a quick full repackage
                self._convert(path, cached, media, plan, token)
                video, hls = cached, False
            elif cast.supports_hls:
                # the slow case: convert while playing
                video, hls = self._start_stream(path, base, media, plan, token)
            else:
                # TVs that need a whole file (DLNA): convert first
                self._convert(path, cached, media, plan, token)
                video, hls = cached, False
            if not self._alive(token):
                raise _Cancelled()

            self._set(token, screen="starting", info="Starting on your TV…", has_subs=bool(vtt),
                      dur=media["duration"])
            self._play(cast, video, vtt, title, self._resumed_from, token, hls=hls)
            self._set(token, screen="playing", info=None)
            if hls:
                self._finish_stream_later(base + ".mp4", token)
        except _Cancelled:
            pass  # switched to another video or cancelled; that path already updated the UI
        except Exception as e:  # show the problem instead of crashing
            self._finish(str(e) or "Something went wrong.", token)

    def _encode_args(self, plan):
        h = plan["height"]
        rate = "8M" if h > 720 else "5M" if h > 480 else "3M"
        vargs = ["-c:v", "h264_videotoolbox", "-b:v", rate, "-maxrate", rate,
                 "-profile:v", "high", "-pix_fmt", "yuv420p",
                 # fit inside 1920x1080 (older Chromecasts' limit), keep shape, even sizes
                 "-vf", "scale='min(1920,iw)':'min(1080,ih)':force_original_aspect_ratio=decrease"
                        ":force_divisible_by=2"]
        aargs = ["-c:a", "copy"] if plan["audio_copy"] else ["-c:a", "aac", "-b:a", "192k", "-ac", "2"]
        return vargs, aargs

    def _start_stream(self, path, base, media, plan, token):
        """Start converting in chunks. Returns (what to play, is_hls)."""
        vargs, aargs = self._encode_args(plan)
        # TS chunks can't carry every audio codec Chromecast reads; AAC always works
        aargs = ["-c:a", "aac", "-b:a", "192k", "-ac", "2"]
        stream = Stream(FFMPEG, path, base + "-hls", media["duration"], vargs, aargs)
        self._stream = stream
        self._server.stream = stream
        first = int(self._resumed_from // SEG)
        self._set(token, info="Starting quickly", progress=0, eta=None)
        t0 = time.time()
        stream.start(first)
        for k, i in enumerate((first, min(first + 1, stream.n - 1))):
            while not stream.has(i):
                if not self._alive(token):
                    raise _Cancelled()
                if stream.failed:
                    raise RuntimeError("Couldn't convert this video. " + stream.failed)
                time.sleep(0.1)
            self._set(token, progress=50 * (k + 1))
        made = 2 * SEG
        speed = made / max(0.1, time.time() - t0)
        if speed >= MIN_STREAM_SPEED or stream.speed >= MIN_STREAM_SPEED:
            return f"/hls/playlist.m3u8", True
        # This Mac converts slower than the video plays: finish first so it never stalls.
        self._set(token, info="Getting it ready first", progress=0)
        while not stream.complete():
            if not self._alive(token):
                raise _Cancelled()
            if stream.failed:
                raise RuntimeError("Couldn't convert this video. " + stream.failed)
            left = stream.remaining_seconds()
            self._set(token, progress=int(stream.produced() * 100 / stream.n), eta=left)
            time.sleep(0.5)
        if not stream.finalize(base + ".mp4"):
            raise RuntimeError("Couldn't finish converting this video.")
        self._close_stream()
        return base + ".mp4", False

    def _finish_stream_later(self, mp4, token):
        """Once every chunk exists, join them into one file so the next play is instant."""
        def run():
            while self._alive(token) and self._stream:
                if self._stream.complete():
                    self._stream.finalize(mp4)
                    prune_cache()
                    return
                time.sleep(3)
        threading.Thread(target=run, daemon=True).start()

    def _convert(self, src, dst, media, plan, token):
        v_label = "copy" if plan["video_copy"] else "convert"
        a_label = "copy" if plan["audio_copy"] else "convert"
        only_remux = plan["video_copy"] and plan["audio_copy"]
        self._set(token, info="Getting it ready for your TV…" if not only_remux
                  else "Repackaging for your TV…")
        if plan["video_copy"]:
            vargs = ["-c:v", "copy"]
        else:
            h = plan["height"]
            rate = "8M" if h > 720 else "5M" if h > 480 else "3M"
            vargs = ["-c:v", "h264_videotoolbox", "-b:v", rate, "-maxrate", rate,
                     "-profile:v", "high", "-pix_fmt", "yuv420p",
                     # fit inside 1920x1080 (older Chromecasts' limit), keep shape, even sizes
                     "-vf", "scale='min(1920,iw)':'min(1080,ih)':force_original_aspect_ratio=decrease"
                            ":force_divisible_by=2"]
        aargs = ["-c:a", "copy"] if plan["audio_copy"] else ["-c:a", "aac", "-b:a", "192k", "-ac", "2"]
        tmp = dst + ".part"
        cmd = [FFMPEG, "-y", "-v", "error", "-i", src, "-map", "0:v:0", "-map", "0:a:0?",
               *vargs, *aargs, "-movflags", "+faststart", "-f", "mp4",
               "-progress", "pipe:1", "-nostats", tmp]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self._proc = proc
        dur = media["duration"] or 1
        done, speed = 0.0, 0.0
        for line in proc.stdout:
            if line.startswith("out_time_us="):
                try:
                    done = int(line.split("=")[1]) / 1e6
                except ValueError:
                    pass
            elif line.startswith("speed="):
                try:
                    speed = float(line.split("=")[1].strip().rstrip("x"))
                except ValueError:
                    pass
            elif line.startswith("progress="):
                eta = (dur - done) / speed if speed > 0 else None
                self._set(token, progress=max(0, min(99, int(done / dur * 100))), eta=eta)
        err = proc.stderr.read()
        code = proc.wait()
        if self._proc is proc:
            self._proc = None
        if not self._alive(token):
            if os.path.exists(tmp):
                os.remove(tmp)
            raise _Cancelled()
        if code != 0:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise RuntimeError("Couldn't convert this video. " + (err.strip().splitlines() or [""])[-1][:160])
        os.replace(tmp, dst)
        self._set(token, progress=100, eta=0)
        prune_cache()

    def _play(self, dev, video, vtt, title, start=0, token=None, hls=False):
        dev.connect()
        if token is not None and not self._alive(token):
            raise _Cancelled()
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect((dev.host, 8009))
        ip = s.getsockname()[0]
        s.close()
        tag = str(int(time.time()))
        self._server.files = {} if hls else {"/video.mp4": (video, "video/mp4")}
        base = f"http://{ip}:{self._server.server_port}"
        vtt_url = srt_url = None
        self._server.caption_url = None
        if vtt:
            self._server.files["/subs.vtt"] = (vtt, "text/vtt")
            vtt_url = f"{base}/subs.vtt?{tag}"
            if dev.kind == "dlna":
                srt = vtt[:-4] + ".srt"
                if not os.path.exists(srt):
                    subprocess.run([FFMPEG, "-v", "error", "-y", "-i", vtt, srt], capture_output=True)
                if os.path.exists(srt):
                    self._server.files["/subs.srt"] = (srt, "application/x-subrip")
                    srt_url = f"{base}/subs.srt"
                    self._server.caption_url = srt_url     # Samsung reads it from a header
        if hls:
            dev.play(f"{base}/hls/playlist.m3u8", "application/x-mpegURL", title, start,
                     subs_vtt=vtt_url, hls=True)
        else:
            dev.play(f"{base}/video.mp4?{tag}", "video/mp4", title, start,
                     subs_vtt=vtt_url, subs_srt=srt_url)
        if token is not None and not self._alive(token):
            dev.stop()                      # switched away while it was starting
            raise _Cancelled()
        self._seen_active = False
        self._cast = dev

    def _finish(self, error, token=None):
        if token is not None and not self._alive(token):
            return
        self._cast = None
        self._close_stream()
        self._keep_awake(False)
        self._resumed_from = 0
        self._set(screen="drop", error=error, player=None, progress=0, eta=None)

    # ---- controls

    def toggle(self):
        """Pause or resume. Shows the new state right away; the TV confirms a moment later."""
        if self._cast:
            dev = self._cast
            shown = self._pending_player()[0] or dev.status().player_state
            if shown in ("PLAYING", "BUFFERING"):   # loading counts as playing: pause means pause
                dev.pause()
                self._pending = ("PAUSED", time.time())
            else:
                dev.resume()
                self._pending = ("PLAYING", time.time())

    def _pending_player(self):
        """The state we just asked for, until the TV catches up (at most a few seconds)."""
        want, at = self._pending
        return (want, at) if want and time.time() - at < 4 else (None, 0)

    def seek(self, seconds):
        self._resumed_from = 0
        if self._stream and not self._stream.complete():
            i = int(max(0, float(seconds)) // SEG)
            if not self._stream.has(i):
                self._stream.start(i)   # get that part converting right away
        if self._cast:
            dur = self._cast.status().duration or seconds
            self._cast.seek(max(0, min(float(seconds), dur - 1)))

    def skip(self, delta):
        if self._cast:
            pos = self._cast.status().adjusted_current_time or 0
            self.seek(pos + float(delta))

    def restart(self):
        self.seek(0)

    def _save_position(self):
        """Write the current position to disk now (on stop, switch or quit)."""
        if not (self._cast and self._src):
            return
        try:
            st = self._cast.status()
            if st.duration and (st.adjusted_current_time or 0) > 1:
                self._progress.update(self._src, st.adjusted_current_time, st.duration, force=True)
        except Exception:
            pass

    def watch_info(self, path):
        return self._progress.summary(path)

    def set_subs(self, on):
        if self._cast and self._s["has_subs"]:
            self._cast.set_subs(on)
            self._set(subs_on=bool(on))

    def stop(self):
        """Stop casting (or getting ready) and go back to idle."""
        self._end_current()
        self._finish(None)

    def cancel(self):
        self.stop()

    def watched_count(self):
        return self._progress.watched_count()

    def shutdown(self):
        self._save_position()
        self.cancel()
        if self._cast:
            try:
                self._cast.stop()
            except Exception:
                pass
        self._keep_awake(False)
        self._alive_dlna = False
        try:
            self._browser.stop_discovery()
        except Exception:
            pass

    # ---- keep the Mac awake while preparing / playing

    def _keep_awake(self, on):
        if on and not self._awake:
            try:
                self._awake = subprocess.Popen(["caffeinate", "-ims", "-w", str(os.getpid())])
            except FileNotFoundError:
                pass
        elif not on and self._awake:
            self._awake.terminate()
            self._awake = None


class _Cancelled(Exception):
    pass
