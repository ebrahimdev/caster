#!/usr/bin/env python3
"""cast.py - cast a video file to your Chromecast.

Usage:  python3 cast.py movie.mkv      (or no argument to pick a file)
Needs:  pip3 install pychromecast   and   ffmpeg (brew install ffmpeg)

If the Chromecast can't play the file as-is (HEVC, Dolby audio, ...), it is
converted once to "<name>.cast.mp4" next to the original; later runs reuse it.
Pause/seek from the Google Home app on your phone. Ctrl+C here stops.
"""
import http.server, json, os, re, shutil, socket, subprocess, sys, tempfile, threading, time, urllib.parse

try:
    import pychromecast
except ImportError:
    sys.exit("Run this first:  pip3 install pychromecast")


# ---------- check / convert the file ----------
def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "stream=codec_type,codec_name,pix_fmt:format=duration",
                          "-of", "json", path], capture_output=True, text=True, check=True).stdout
    info = json.loads(out)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), {})
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), {})
    return v, a, float(info["format"].get("duration", 0))


# ---------- English subtitles ----------
TEXT_SUBS = ("subrip", "ass", "ssa", "mov_text", "webvtt", "text")
ENGLISH = set("the you and to of a is it that what i in this we he be for not "
              "are have was my me your on with do don't just all".split())


def english_subs(path):
    """Extract the English subtitle track as WebVTT. Returns a file path or None."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "s", "-show_entries",
                          "stream=index,codec_name:stream_tags=language:stream_disposition=forced",
                          "-of", "json", path], capture_output=True, text=True).stdout
    subs = [s for s in json.loads(out or "{}").get("streams", []) if s.get("codec_name") in TEXT_SUBS]
    if not subs:
        return None
    tagged = [s for s in subs if (s.get("tags", {}).get("language") or "").lower() in ("eng", "en")
              and not s.get("disposition", {}).get("forced")]
    # No language tags? Extract every track and pick the one that reads most like English.
    candidates = tagged[:1] or subs
    tmp = tempfile.mkdtemp(prefix="cast-subs-")
    args = []
    for s in candidates:
        args += ["-map", f"0:{s['index']}", os.path.join(tmp, f"{s['index']}.vtt")]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", path, *args], check=False)

    best, best_key = None, None
    for s in candidates:
        f = os.path.join(tmp, f"{s['index']}.vtt")
        if not os.path.exists(f):
            continue
        text = open(f, encoding="utf-8", errors="ignore").read()
        words = re.findall(r"\w+", re.sub(r"\d\d:\d\d\S*", "", text).lower())
        score = sum(w in ENGLISH for w in words) / max(1, len(words))
        if score < 0.15:
            continue
        key = text.count("[")  # prefer plain subs over ones with [sound descriptions]
        if best_key is None or key < best_key:
            best, best_key = f, key
    return best


def castable(path):
    """Return a path the Chromecast can play, converting if needed."""
    v, a, duration = probe(path)
    video_ok = v.get("codec_name") == "h264" and v.get("pix_fmt") == "yuv420p"
    audio_ok = a.get("codec_name") in ("aac", "mp3")
    if video_ok and audio_ok and path.lower().endswith(".mp4"):
        return path

    out = os.path.splitext(path)[0] + ".cast.mp4"
    if os.path.exists(out):
        print("Using already-converted file.")
        return out

    print(f"Converting for Chromecast (video: {'copy' if video_ok else v.get('codec_name')+' -> h264'}, "
          f"audio: {'copy' if audio_ok else a.get('codec_name')+' -> aac'})...")
    vargs = ["-c:v", "copy"] if video_ok else [
        "-c:v", "h264_videotoolbox", "-b:v", "5M", "-profile:v", "high",
        "-pix_fmt", "yuv420p", "-vf", "scale='min(1920,iw)':-2"]
    aargs = ["-c:a", "copy"] if audio_ok else ["-c:a", "aac", "-b:a", "192k", "-ac", "2"]
    tmp = out + ".part"
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", path, "-map", "0:v:0", "-map", "0:a:0?",
           *vargs, *aargs, "-movflags", "+faststart", "-f", "mp4", "-progress", "pipe:1", tmp]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True)
    for line in p.stdout:
        if line.startswith("out_time_us=") and duration:
            try:
                pct = min(100, int(line.split("=")[1]) / 1e6 / duration * 100)
                print(f"\r  {pct:5.1f}%", end="", flush=True)
            except ValueError:
                pass
    if p.wait() != 0:
        sys.exit("\nConversion failed.")
    os.replace(tmp, out)
    print("\r  done.  ")
    return out


# ---------- serve the file (with seeking) ----------
def make_handler(files):
    """files: {"/video.mp4": (path, mime), ...}"""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_HEAD(self): self.serve(False)
        def do_GET(self): self.serve(True)

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "*")
            self.end_headers()

        def serve(self, send_body):
            if self.path not in files:
                self.send_error(404)
                return
            path, mime = files[self.path]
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
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            if not send_body:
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
                pass  # Chromecast drops connections when seeking; normal

        def log_message(self, *a):
            pass
    return Handler


def local_ip_towards(host):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.connect((host, 8009))
    return s.getsockname()[0]


def pick_file():
    out = subprocess.run(["osascript", "-e", 'POSIX path of (choose file with prompt "Pick a video")'],
                         capture_output=True, text=True)
    return out.stdout.strip()


# ---------- main ----------
def main():
    path = sys.argv[1] if len(sys.argv) > 1 else pick_file()
    if not path or not os.path.isfile(path):
        sys.exit("Usage: python3 cast.py <video file>")
    path = os.path.abspath(path)
    # Keep the Mac awake (incl. Wi-Fi) for as long as this script runs.
    try:
        subprocess.Popen(["caffeinate", "-ims", "-w", str(os.getpid())])
    except FileNotFoundError:
        pass
    title =os.path.splitext(os.path.basename(path))[0]

    print("Looking for Chromecasts...")
    casts, browser = pychromecast.get_chromecasts(timeout=6)
    if not casts:
        browser.stop_discovery()
        sys.exit("No Chromecast found. Same Wi-Fi? On macOS, allow Terminal under "
                 "System Settings > Privacy & Security > Local Network.")
    if len(casts) == 1:
        cast = casts[0]
    else:
        for i, c in enumerate(casts, 1):
            print(f"  {i}. {c.cast_info.friendly_name}")
        cast = casts[int(input("Pick one: ")) - 1]

    play_path = castable(path)
    files = {"/video.mp4": (play_path, "video/mp4")}
    vtt = english_subs(path)
    if vtt:
        files["/subs.vtt"] = (vtt, "text/vtt")
        print("English subtitles: on")
    else:
        print("English subtitles: none found")

    server = http.server.ThreadingHTTPServer(("0.0.0.0", 0), make_handler(files))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://{local_ip_towards(cast.cast_info.host)}:{server.server_port}"

    cast.wait()
    browser.stop_discovery()
    mc = cast.media_controller
    mc.play_media(base + "/video.mp4", "video/mp4", title=title,
                  subtitles=base + "/subs.vtt" if vtt else None)
    mc.block_until_active(timeout=30)
    if vtt:
        mc.enable_subtitle(1)
    print(f"Playing on {cast.cast_info.friendly_name}. Keep this window open.")
    print("  click the bar = jump there   space = pause/resume   <- / -> = 30s   q = quit\n")
    controls(mc)
    cast.disconnect()


def fmt(sec):
    sec = int(sec or 0)
    return f"{sec // 3600}:{sec // 60 % 60:02}:{sec % 60:02}"


def controls(mc):
    import select, termios, tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    tty.setcbreak(fd)
    BAR, BAR_COL = 10, 13  # bar width (resized to fit below); column of the bar's first cell
    sys.stdout.write("\x1b[?1000h\x1b[?1006h")  # turn on mouse click reporting
    started = False
    try:
        while True:
            if select.select([sys.stdin], [], [], 0.5)[0]:
                key = os.read(fd, 64)
                st = mc.status
                pos = st.adjusted_current_time or 0
                click = re.search(rb"\x1b\[<0;(\d+);\d+M", key)
                if click:
                    cell = int(click.group(1)) - BAR_COL
                    if 0 <= cell < BAR and st.duration:
                        mc.seek(st.duration * (cell + 0.5) / BAR)
                elif key.startswith(b"\x1b[<"):
                    pass  # other mouse events (release, scroll)
                elif key == b" ":
                    mc.pause() if st.player_state == "PLAYING" else mc.play()
                elif key == b"\x1b[C":
                    mc.seek(pos + 30)
                elif key == b"\x1b[D":
                    mc.seek(max(0, pos - 30))
                elif key in (b"q", b"Q"):
                    raise KeyboardInterrupt

            st = mc.status
            state = st.player_state
            if state in ("PLAYING", "BUFFERING", "PAUSED"):
                started = True
            elif started and state == "IDLE":
                print("\nFinished.")
                return
            pos, dur = st.adjusted_current_time or 0, st.duration or 0
            # Fit the bar to the window so the line never wraps:
            # 13 cols before the bar, "] " + "0:00:00 / 0:00:00" (19) after, 1 spare.
            BAR = max(10, shutil.get_terminal_size().columns - 13 - 19 - 1)
            n = min(BAR, int(BAR * pos / dur)) if dur else 0
            bar = "[" + "#" * n + "-" * (BAR - n) + "] "
            label = {"PLAYING": "Playing", "PAUSED": "Paused", "BUFFERING": "Loading"}.get(state, state or "")
            label = label[:7].ljust(7)  # fixed width so the bar never moves
            print(f"\r\x1b[2K  {label}  {bar}{fmt(pos)} / {fmt(dur)}", end="", flush=True)
    except KeyboardInterrupt:
        mc.stop()
        print("\nStopped.")
    finally:
        sys.stdout.write("\x1b[?1000l\x1b[?1006l")  # mouse reporting off
        sys.stdout.flush()
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


if __name__ == "__main__":
    main()
