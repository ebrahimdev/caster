# Changelog

Each version's section here becomes its release notes on GitHub
(see `scripts/release_notes.sh`). Write for people who use Caster, not for developers.

## Unreleased

### Added
- **A small thank-you note.** After you've finished watching a video, Your videos shows
  one quiet line asking for a star on GitHub, which helps other people find Caster.
  Click Star or ✕ and it never shows again. It never appears while something plays.

## 0.2.5

### Changed
- **A tidier bottom line.** The bottom of Your videos is one line again: "Drop a video
  here, or choose a file…" on the left and your Caster version on the right. Click the
  version to check for updates; it shows "Up to date" for a moment, or "Update to …"
  when there's a new one (never while something is playing).

## 0.2.4

### Fixed
- **Updating leaves one Caster open.** After an update, the old version could stay open
  next to the new one. It now always closes first, and a newly opened Caster closes any
  copy that's still around.
- **Pictures appear right away.** The first time, video pictures only showed up after
  reopening Caster. They now appear as soon as they're ready.

## 0.2.3

### Changed
- **Version at a glance.** Which Caster you have, and "Check for updates", now sit at the
  bottom of Your videos instead of the Folders screen.
- **Real pictures in your list.** Each video now shows a frame from the video itself
  instead of a colored square, so you can tell episodes and phone clips apart at a
  glance. They fill in by themselves in the background the first time.

## 0.2.2

### Added
- **See your version.** The bottom of the Folders screen shows which Caster you have,
  with a "Check for updates" link. (Moved to the bottom of Your videos in 0.2.3.)

### Fixed
- **Automatic updates now work.** Earlier versions couldn't reach GitHub to look for
  updates, so the Update banner never appeared. If you're on 0.2.1 or older, download
  this version once by hand; after that, updates come to you.

### Changed
- **Updates show up sooner.** Caster now looks for a new version every hour instead of
  every 6 hours.

## 0.2.1

### Changed
- **Short videos tucked away.** Videos under 5 minutes (trailers, samples, screen
  recordings) now sit in a "Short videos" section at the bottom of your list, closed by
  default. Click it to see them. Searching still finds everything.

### Fixed
- **Pause responds instantly.** The pause/play button flips the moment you click it,
  instead of waiting for the TV. Pausing while a video was still loading did nothing
  before; now it pauses.

## 0.2.0

### New
- **Smart TVs with DLNA.** Caster now also finds and plays on most Samsung, LG, Sony,
  Panasonic and Philips TVs, and on Fire TV with the free AirScreen app open. They show
  up in the same "Cast to" menu as Chromecasts. Subtitles are sent along (turn them on
  or off with your TV's remote).
- **Starts in seconds.** Videos your TV can't play directly no longer wait for a full
  conversion: Caster converts while it plays, so they start in a few seconds. The
  progress bar shows how much is ready; jump further and Caster gets that part ready
  in a few seconds. On slower Macs it still converts first so playback never stalls.
- **Browse while you watch.** Go back to your videos while one plays or converts. A
  mini player shows what's on, with pause, and you can switch to another video with
  one click (Caster remembers where you were).
- **Updates itself.** When a new version is out, Caster offers to update and restarts
  in seconds. (It never interrupts something you're watching.)

### Changed
- Every video in your folders is listed now, whatever its length.

## 0.1.2

### Changed
- Back to a standard installer: open the DMG and drag Caster onto Applications.

## 0.1.1

### Changed
- Simpler download: a zip that unzips straight to Caster.app.
- Native Apple Silicon build alongside the Intel one.

## 0.1.0

First release.
- Your newest videos from Downloads (and folders you add), with tidy titles and search.
- Plays anything: converts what your TV can't play with your Mac's hardware encoder.
- Picks subtitles automatically, even from files with many unlabeled tracks.
- Remembers where you stopped, with a Start over option.
- Click-to-seek, pause, ±30 s, subtitles on/off; keeps your Mac awake while you watch.
