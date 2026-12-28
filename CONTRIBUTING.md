# Contributing to Caster

Thanks for helping! Caster's goal is narrow on purpose: **play any video from a
Mac on a TV, free, with zero setup.** Changes that keep it simple, fast and
reliable are the most welcome.

## Good first contributions

- **Bug reports** with your Mac model, macOS version, TV / Chromecast model and,
  if a file won't play, the output of `ffprobe yourfile.mkv` (no need to share the
  file itself).
- **Device testing**: tell us whether it works on your Chromecast, Google TV or TV
  with Chromecast built in. Open an issue titled `Works on: <device>` or
  `Broken on: <device>`.
- **Title cleanup**: filenames that come out wrong in the list
  (see `pretty_title` in `caster/library.py`).
- **Subtitle language picks** that choose the wrong track.

Please open an issue to discuss before starting anything large (new device types,
new screens, big refactors), so your time isn't wasted.

## Running it locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python main.py
```

It uses the `ffmpeg`/`ffprobe` on your PATH (e.g. `brew install ffmpeg`) unless
you've built the bundled one with `scripts/build_ffmpeg.sh`.

## Where things live

| Path | What |
|---|---|
| `caster/engine.py` | Finding TVs, deciding what to convert, serving the file, playback |
| `caster/library.py` | Scanning folders, durations, cleaning up titles |
| `caster/progress.py` | Remembering where you stopped |
| `caster/app.py` | The window and the functions the page can call |
| `ui/index.html` | The whole interface (plain HTML/CSS/JS) |
| `scripts/` | Building ffmpeg, the app and the DMG |

## Pull requests

1. Fork the repo and make a branch from `main`.
2. Keep each PR to one change, and describe how you tested it (which Mac, which TV).
3. UI changes: include a screenshot.
4. No new dependencies without discussing in an issue first. The app is bundled
   for people who will never open a terminal, and every dependency makes it
   bigger and more fragile.
5. No telemetry, accounts, ads or upsells. Caster stays free with no limits.

All pull requests are reviewed and merged by the maintainer
([@ebrahimdev](https://github.com/ebrahimdev)). Only the maintainer can change
`main`.

## License

By contributing, you agree that your contributions are licensed under the
project's [MIT License](LICENSE).
