#!/bin/bash
# Print the GitHub release notes for a version: its CHANGELOG.md section plus install steps.
#   scripts/release_notes.sh 0.2.0 > notes.md
# Fails if CHANGELOG.md has no section for that version, so a release can't go out without notes.
set -euo pipefail
V="${1#v}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

SECTION="$(awk -v v="$V" '
  $0 ~ "^## " { if (found) exit; found = ($2 == v); next }
  found { print }
' "$ROOT/CHANGELOG.md")"

if [ -z "$(echo "$SECTION" | tr -d '[:space:]')" ]; then
  echo "CHANGELOG.md has no notes for $V. Add a '## $V' section first." >&2
  exit 1
fi

cat <<EOF
**Play any video from your Mac on your TV. Free, no limits, no account.**

$SECTION

### Install
1. Download the DMG for your Mac below:
   - **Caster-arm64.dmg**: Apple Silicon (M1, M2, M3, M4… most Macs from 2021 on)
   - **Caster-intel.dmg**: Intel Macs

   Not sure? Apple menu → About This Mac: "Chip: Apple M…" means arm64, "Processor: Intel" means intel.
2. Open it and drag **Caster** onto **Applications**. Then open Caster from your Applications folder.
3. **First launch:** macOS will say *"Apple could not verify Caster…"* because Caster is free and not registered with Apple yet. Click **Done**, then open **System Settings → Privacy & Security**, scroll to the bottom and click **Open Anyway**. You only do this once.
4. When Caster asks, **Allow** it to find devices on your local network and to accept incoming connections: that's how your TV gets the video.

From 0.2.2 on, Caster offers new versions by itself: no need to come back here.
EOF
