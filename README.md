<p align="center"><img src="assets/icon.png" width="128" alt="Caster icon"></p>

<h1 align="center">Caster</h1>
<p align="center"><b>Play any video from your Mac on your TV. Free. No limits, no account, no setup.</b></p>

<p align="center">
  <a href="https://github.com/ebrahimdev/caster/releases/latest/download/Caster-arm64.dmg"><b>Download for Apple Silicon</b></a> ·
  <a href="https://github.com/ebrahimdev/caster/releases/latest/download/Caster-intel.dmg"><b>Download for Intel Mac</b></a>
  <br><sub>Not sure which? Apple menu → About This Mac. "Chip: Apple M…" = Apple Silicon. "Processor: Intel" = Intel.</sub>
</p>

> [!IMPORTANT]
> **Opening Caster the first time** (takes 30 seconds, only once)
>
> 1. Open the downloaded file and drag **Caster** onto **Applications**. Then open Caster from your Applications folder.
> 2. macOS will say *"Apple could not verify Caster…"*. That's because Caster is free and not registered with Apple yet. Click **Done**.
> 3. Open **System Settings → Privacy & Security**, scroll to the bottom, and click **Open Anyway** next to *"Caster was blocked"*. Confirm with your password or Touch ID.
> 4. When Caster asks, **Allow** it to find devices on your network and to accept incoming connections. That's how your TV gets the video.
>
> From then on, Caster opens like any other app.

<p align="center"><img src="assets/screenshot.png" width="620" alt="Caster window listing recent videos with watch progress, and Living Room TV ready to cast"></p>

---

Many "free" casting apps stop after 5 or 20 minutes, want a subscription, or make
you set up a media server. VLC is free, but in my experience its casting often
stutters and drops subtitles on older Chromecasts. Caster does one thing well:

1. Open Caster. It already shows the newest videos in your **Downloads** folder
   (and any other folders you add), newest first.
2. Click one. It plays on your TV.

That's it.

## What it handles for you

- **Any file.** MKV, MP4, AVI, MOV, WebM… If your TV can't play the video
  (HEVC/x265, Dolby Digital Plus, DTS…), Caster converts it with your Mac's
  hardware encoder. On a Chromecast with most Macs it plays *while it converts*,
  so it starts in seconds; smart TVs (DLNA) and slower Macs wait for the
  conversion first. Either way the result is kept, so the next play is instant.
- **Subtitles, automatically.** Picks your language (or English), even from files
  with dozens of unlabeled tracks.
- **Smart library.** Newest first, with a picture from each video, searches inside subfolders, tidies names like
  `Show.Name.S01E01.720p.HEVC.x265-GROUP` into "Show Name · S01E01".
- **Full quality.** It sends the real video to the TV, not a blurry screen recording.
- **Remembers where you stopped.** Reopen a video and it picks up where you left
  off (with a Start over button). The list shows what's in progress and what you've watched.
- **Controls.** Click-to-seek progress bar, pause, ±30 s, subtitles on/off.
  Space and arrow keys work too.
- **Browse while you watch.** Go back to your videos while one plays or converts, and switch with one click.
- **Updates itself.** When a new version is out, Caster offers to update and restarts in seconds.
- **Keeps your Mac awake** while you watch.

Works with:
- **Chromecast** (all generations), **Google TV**, and TVs with Chromecast built in
- **Smart TVs with DLNA**: most Samsung, LG, Sony, Panasonic and Philips TVs, and many others
- **Fire TV** with the free [AirScreen](https://www.amazon.com/s?k=AirScreen) app open (it makes the Fire TV act as a Chromecast/DLNA receiver). This is the least tested path, so reports are very welcome.

## Download

Get the latest DMG from [Releases](../../releases): `arm64` for Apple Silicon Macs
(M1 and newer), `intel` for older ones. Open it and drag Caster onto Applications.

**First launch:** see *Opening Caster the first time* at the top of this page.

## Run from source

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python main.py           # uses ffmpeg from your PATH if vendor/ isn't built
```

## Build the app

```bash
scripts/build_ffmpeg.sh            # once (~10 min): self-contained LGPL ffmpeg
scripts/build_app.sh dmg           # → dist/Caster.app and dist/Caster-<arch>.dmg
```

See [DISTRIBUTING.md](DISTRIBUTING.md) for signing, notarization and releases.

## How it works

`caster/engine.py` finds Chromecasts with mDNS (via
[pychromecast](https://github.com/home-assistant-libs/pychromecast)) and smart TVs
with DLNA/UPnP (`caster/devices.py`), checks the file
with ffprobe, converts only what the TV can't play, serves the result from a small
local HTTP server with seeking support, and tells the TV to play it.
`caster/library.py` scans your folders. The window is `ui/index.html` running in a
native WebKit view via [pywebview](https://pywebview.flowrl.com).

## Contributing

Bug reports, device reports ("works on my TV") and small focused fixes are very
welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for how to run it locally and what
makes a good pull request.

## License

Caster is MIT licensed. The app bundles [FFmpeg](https://ffmpeg.org), built from
unmodified source under the LGPL v2.1 (no GPL components); see
`scripts/build_ffmpeg.sh` for the exact configuration.
