#!/bin/bash
# Build dist/Caster.app (and dist/Caster-<arch>.dmg with "dmg").
#
#   scripts/build_ffmpeg.sh          # once: makes vendor/ffmpeg/bin/{ffmpeg,ffprobe}
#   scripts/build_app.sh             # app for this Mac's CPU
#   scripts/build_app.sh dmg         # ...and the download (Caster-arm64.dmg / Caster-intel.dmg)
#
# Signing: set CODESIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)"
# to sign for distribution (see DISTRIBUTING.md). Without it the app is
# ad-hoc signed: fine on your own Mac, blocked by Gatekeeper on others.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PY="${PYTHON:-$ROOT/.venv/bin/python}"
VERSION="$("$PY" -c 'import caster; print(caster.__version__)')"
FF="$ROOT/vendor/ffmpeg/bin"

[ -x "$FF/ffmpeg" ] && [ -x "$FF/ffprobe" ] || { echo "Run scripts/build_ffmpeg.sh first."; exit 1; }

# ---- icon
ICONSET="$ROOT/build/Caster.iconset"
rm -rf "$ICONSET" && mkdir -p "$ICONSET"
if [ ! -f assets/icon.png ]; then
  qlmanage -t -s 1024 -o build assets/icon.svg >/dev/null 2>&1
  mv build/icon.svg.png assets/icon.png
fi
for s in 16 32 128 256 512; do
  sips -z $s $s assets/icon.png --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  sips -z $((s*2)) $((s*2)) assets/icon.png --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o build/Caster.icns

# ---- app
rm -rf dist/Caster.app
"$PY" -m PyInstaller --noconfirm --clean --windowed \
  --name Caster \
  --icon "$ROOT/build/Caster.icns" \
  --osx-bundle-identifier "io.github.caster.app" \
  --add-data "$ROOT/ui:ui" \
  --add-binary "$FF/ffmpeg:bin" \
  --add-binary "$FF/ffprobe:bin" \
  --collect-submodules pychromecast \
  --collect-submodules zeroconf \
  --distpath dist --workpath build/pyinstaller --specpath build \
  "$ROOT/main.py"

PLIST="dist/Caster.app/Contents/Info.plist"
pb() { /usr/libexec/PlistBuddy -c "$1" "$PLIST" 2>/dev/null || true; }
pb "Delete :CFBundleShortVersionString"; pb "Add :CFBundleShortVersionString string $VERSION"
pb "Delete :CFBundleVersion";           pb "Add :CFBundleVersion string $VERSION"
pb "Add :LSMinimumSystemVersion string 12.0"
pb "Add :NSHumanReadableCopyright string Free and open source. No limits, no accounts."
# Local network: macOS asks the user once; without these keys it silently blocks discovery.
pb "Add :NSLocalNetworkUsageDescription string Caster looks for TVs and Chromecasts on your Wi-Fi so it can play videos on them."
pb "Add :NSBonjourServices array"
pb "Add :NSBonjourServices:0 string _googlecast._tcp"
pb "Add :NSDownloadsFolderUsageDescription string Caster lists the videos in your Downloads folder so you can play them on your TV."
pb "Add :NSRemovableVolumesUsageDescription string Caster lists videos on drives you add as folders."
pb "Add :NSNetworkVolumesUsageDescription string Caster lists videos on network drives you add as folders."
# Let people open videos with Caster from Finder ("Open With" / drag onto the Dock icon).
pb "Add :CFBundleDocumentTypes array"
pb "Add :CFBundleDocumentTypes:0 dict"
pb "Add :CFBundleDocumentTypes:0:CFBundleTypeName string Video"
pb "Add :CFBundleDocumentTypes:0:CFBundleTypeRole string Viewer"
pb "Add :CFBundleDocumentTypes:0:LSHandlerRank string Alternate"
pb "Add :CFBundleDocumentTypes:0:LSItemContentTypes array"
pb "Add :CFBundleDocumentTypes:0:LSItemContentTypes:0 string public.movie"

# ---- sign (after editing Info.plist)
IDENTITY="${CODESIGN_IDENTITY:--}"
if [ "$IDENTITY" = "-" ]; then
  # ad-hoc: fine on your own Mac; other Macs need "Open Anyway" once
  codesign --force --deep --sign - dist/Caster.app
else
  # Developer ID: sign every program inside first, then the app (what notarization expects)
  sign() { codesign --force --options runtime --timestamp \
             --entitlements scripts/entitlements.plist --sign "$IDENTITY" "$1"; }
  find dist/Caster.app/Contents -type f | while read -r f; do
    if file -b "$f" | grep -q "Mach-O"; then sign "$f"; fi
  done
  sign dist/Caster.app
fi
codesign --verify --deep --strict dist/Caster.app && echo "Signed with: $IDENTITY"

# ---- dmg: what people download. A plain window: Caster -> Applications.
if [ "${1:-}" = "dmg" ]; then
  case "$(lipo -archs dist/Caster.app/Contents/MacOS/Caster)" in
    *arm64*x86_64*|*x86_64*arm64*) LABEL=universal ;;
    *arm64*) LABEL=arm64 ;;
    *) LABEL=intel ;;
  esac
  DMG="dist/Caster-$LABEL.dmg"
  rm -f "$DMG"
  "$PY" -m dmgbuild -s scripts/dmg_settings.py -D app="$ROOT/dist/Caster.app" "Caster" "$DMG"
  if [ "$IDENTITY" != "-" ]; then codesign --sign "$IDENTITY" --timestamp "$DMG"; fi
  echo "Download file: $DMG"
fi
du -sh dist/Caster.app
