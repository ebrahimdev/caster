# Getting Caster to people

## The short version

1. **Build a DMG** for each kind of Mac (Intel and Apple Silicon). The GitHub
   Action in `.github/workflows/release.yml` does this for you when you push a tag
   like `v0.1.0`.
2. **Sign and notarize it** with an Apple Developer ID ($99/year). Without this,
   macOS shows *"Caster can't be opened because Apple cannot check it for
   malicious software"* and most people give up.
3. **Publish it** on the repo's Releases page, and link to it from a simple page
   (GitHub Pages works and is free).
4. Optional: a **Homebrew cask** (`brew install --cask caster`) for technical users.

## 1. Builds

| Mac | How |
|---|---|
| Apple Silicon (M1 and later, most Macs sold since 2021) | GitHub runner `macos-15` (arm64) |
| Intel | GitHub runner `macos-15-intel`, or build locally on an Intel Mac |

Push a version tag and the workflow builds ffmpeg + the app on both, then attaches
`Caster-arm64.dmg` and `Caster-intel.dmg` to a draft release:

```bash
# 1. bump caster/__init__.py
# 2. add a "## x.y.z" section to CHANGELOG.md (it becomes the release notes;
#    the build fails without it)
git tag v0.1.0 && git push origin v0.1.0
```

Locally: `scripts/build_ffmpeg.sh && scripts/build_app.sh dmg`.

## 2. Signing and notarization (removes the scary warning)

Without it (free): people must right-click the app → **Open**, or go to
**System Settings → Privacy & Security → Open Anyway**. Fine for friends, a real
barrier for everyone else.

With it ($99/year Apple Developer Program, as an individual):

1. Enroll at <https://developer.apple.com/programs/>.
2. In Xcode → Settings → Accounts, create a **Developer ID Application** certificate.
3. Create an app-specific password at <https://account.apple.com> (Sign-In and Security).
4. Build signed: `CODESIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)" scripts/build_app.sh dmg`
5. Notarize and staple:
   ```bash
   xcrun notarytool submit dist/Caster-intel.dmg --apple-id YOU@example.com \
     --team-id TEAMID --password APP_SPECIFIC_PASSWORD --wait
   xcrun stapler staple dist/Caster-intel.dmg
   ```

For the GitHub Action, add these repository secrets and it will sign + notarize
automatically: `MACOS_CERT_P12` (base64 of the exported .p12), `MACOS_CERT_PASSWORD`,
`CODESIGN_IDENTITY`, `APPLE_ID`, `APPLE_TEAM_ID`, `APPLE_APP_PASSWORD`.

## 3. Where people download it

- **GitHub Releases**: free, unlimited bandwidth for release files, and gives you
  download counts.
- **A one-page site** (GitHub Pages, free): big "Download for Mac" button that
  picks the right DMG, a 20-second screen recording, and the three-step "how it works".
- **Auto-updates** (later): [Sparkle](https://sparkle-project.org) is the standard
  free updater for Mac apps outside the App Store.

The Mac App Store is not a good fit: its sandbox rules make serving files to a
TV and bundling ffmpeg painful, and review can object to the use case.

## 4. Licensing checklist

- Caster: MIT.
- FFmpeg: bundled as separate `ffmpeg`/`ffprobe` executables, LGPL v2.1, built
  without GPL parts (`scripts/build_ffmpeg.sh`). Keep the README credit and
  keep the build script public so anyone can rebuild it, as the LGPL requires.
- pychromecast (MIT), zeroconf (LGPL), pywebview (BSD), protobuf (BSD): fine
  to bundle.
