"""Convert-while-playing: turns a video into 6-second HLS chunks the TV can start on.

The playlist lists *every* chunk from the start (a normal VOD playlist), so the
TV knows the full length and its seek bar works. Chunks are produced by ffmpeg
in order; when the TV asks for one that doesn't exist and isn't coming soon
(you jumped ahead), ffmpeg is restarted from that chunk. Keyframes are forced
on exact 6-second boundaries so chunks from different runs line up.
"""
import math
import os
import shutil
import subprocess
import threading
import time

SEG = 6.0                 # seconds per chunk
LOOKAHEAD = 4             # a chunk this close to what ffmpeg is producing: just wait for it


class Stream:
    def __init__(self, ffmpeg, src, outdir, duration, vargs, aargs):
        self.ffmpeg, self.src, self.dir = ffmpeg, src, outdir
        self.dur = max(duration, SEG)
        self.n = max(1, math.ceil(self.dur / SEG))
        self.vargs, self.aargs = vargs, aargs
        self.speed = 0.0              # x real time, from ffmpeg
        self.failed = None            # error text if ffmpeg can't convert this file
        self._lock = threading.Lock()
        self._proc = None
        self._run_start = 0
        self._closed = False
        shutil.rmtree(outdir, ignore_errors=True)
        os.makedirs(outdir, exist_ok=True)
        self._write_playlist()

    # ---- files

    @property
    def playlist(self):
        return os.path.join(self.dir, "playlist.m3u8")

    def seg_path(self, i):
        return os.path.join(self.dir, f"seg_{i}.ts")

    def has(self, i):
        return os.path.exists(self.seg_path(i))

    def _write_playlist(self):
        lines = ["#EXTM3U", "#EXT-X-VERSION:3", f"#EXT-X-TARGETDURATION:{math.ceil(SEG)}",
                 "#EXT-X-MEDIA-SEQUENCE:0", "#EXT-X-PLAYLIST-TYPE:VOD", "#EXT-X-INDEPENDENT-SEGMENTS"]
        for i in range(self.n):
            length = min(SEG, self.dur - i * SEG)
            lines += [f"#EXTINF:{length:.3f},", f"seg_{i}.ts"]
        lines.append("#EXT-X-ENDLIST")
        with open(self.playlist, "w") as f:
            f.write("\n".join(lines) + "\n")

    # ---- what's ready

    def produced(self):
        return sum(1 for i in range(self.n) if self.has(i))

    def complete(self):
        return all(self.has(i) for i in range(self.n))

    def ready_from(self, seconds):
        """How far (in seconds) the video is ready, continuously, from `seconds` on."""
        i = min(self.n - 1, max(0, int(seconds // SEG)))
        if not self.has(i):
            return seconds
        while i < self.n and self.has(i):
            i += 1
        return min(self.dur, i * SEG)

    def remaining_seconds(self):
        """Rough time until every chunk exists."""
        missing = self.n - self.produced()
        return missing * SEG / self.speed if self.speed > 0 else None

    # ---- converting

    def start(self, seg=0):
        """(Re)start ffmpeg so it produces chunks from `seg` onwards."""
        with self._lock:
            if self._closed:
                return
            self._kill()
            self._run_start = seg
            t0 = seg * SEG
            cmd = [self.ffmpeg, "-y", "-v", "error", "-ss", f"{t0:.3f}", "-i", self.src,
                   "-map", "0:v:0", "-map", "0:a:0?", *self.vargs,
                   "-force_key_frames", f"expr:gte(t,n_forced*{SEG})", *self.aargs,
                   "-f", "hls", "-hls_time", str(SEG), "-hls_list_size", "0",
                   "-hls_segment_type", "mpegts", "-hls_flags", "temp_file+independent_segments",
                   "-start_number", str(seg), "-output_ts_offset", f"{t0:.3f}",
                   "-hls_segment_filename", os.path.join(self.dir, "seg_%d.ts"),
                   "-progress", "pipe:1", "-nostats", os.path.join(self.dir, "run.m3u8")]
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self._proc = proc
        threading.Thread(target=self._watch, args=(proc,), daemon=True).start()

    def _watch(self, proc):
        for line in proc.stdout:
            if line.startswith("speed="):
                try:
                    self.speed = float(line.split("=")[1].strip().rstrip("x")) or self.speed
                except ValueError:
                    pass
        err = proc.stderr.read()
        code = proc.wait()
        with self._lock:
            if self._proc is not proc or self._closed:
                return            # replaced by a newer run, or we're done
            self._proc = None
        if code != 0:
            self.failed = (err.strip().splitlines() or ["ffmpeg failed"])[-1][:160]
            return
        # This run reached the end. Fill any gaps left by jumping ahead earlier.
        missing = next((i for i in range(self.n) if not self.has(i)), None)
        if missing is not None:
            self.start(missing)

    def running(self):
        return self._proc is not None

    def ensure(self, i, timeout=45):
        """Called when the TV asks for chunk i: make sure it's coming, then wait for it."""
        if i < 0 or i >= self.n:
            return False
        if self.has(i):
            return True
        with self._lock:
            ahead = self._run_start
            while self.has(ahead):
                ahead += 1
            coming = self._proc is not None and self._run_start <= i <= ahead + LOOKAHEAD
        if not coming:
            self.start(i)
        end = time.time() + timeout
        while time.time() < end and not self._closed:
            if self.has(i):
                return True
            if self.failed:
                return False
            time.sleep(0.1)
        return self.has(i)

    def finalize(self, mp4):
        """Join all chunks into one normal MP4 (for instant replays). Returns True on success."""
        if not self.complete():
            return False
        tmp = mp4 + ".part"
        r = subprocess.run([self.ffmpeg, "-y", "-v", "error", "-i", self.playlist, "-c", "copy",
                            "-bsf:a", "aac_adtstoasc", "-movflags", "+faststart", "-f", "mp4", tmp],
                           capture_output=True)
        if r.returncode == 0:
            os.replace(tmp, mp4)
            return True
        if os.path.exists(tmp):
            os.remove(tmp)
        return False

    def _kill(self):
        if self._proc:
            try:
                self._proc.terminate()
            except Exception:
                pass
            self._proc = None

    def close(self, delete=True):
        with self._lock:
            self._closed = True
            self._kill()
        if delete:
            shutil.rmtree(self.dir, ignore_errors=True)
