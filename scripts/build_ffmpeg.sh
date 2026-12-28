#!/bin/bash
# Build a small, self-contained ffmpeg + ffprobe for the Caster app.
#
# - LGPL only (no x264/x265/GPL parts): encoding uses Apple's built-in
#   VideoToolbox hardware encoder, so we don't need them.
# - Links only to macOS system frameworks, so the binaries run on any Mac.
# - Builds for the machine's own CPU (Intel or Apple Silicon).
#   Pass "universal" to build both and merge them (needs nasm for Intel).
#
# Output: vendor/ffmpeg/bin/{ffmpeg,ffprobe}
set -euo pipefail

VERSION="${FFMPEG_VERSION:-9.1}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WORK="$ROOT/build/ffmpeg"
OUT="$ROOT/vendor/ffmpeg/bin"
MIN_MACOS="${MIN_MACOS:-12.0}"
mkdir -p "$WORK" "$OUT"

TARBALL="$WORK/ffmpeg-$VERSION.tar.xz"
if [ ! -f "$TARBALL" ]; then
  echo "Downloading ffmpeg $VERSION from ffmpeg.org..."
  curl -fL --retry 3 -o "$TARBALL" "https://ffmpeg.org/releases/ffmpeg-$VERSION.tar.xz"
fi

build_arch() {
  local arch="$1"
  local src="$WORK/src-$arch" prefix="$WORK/out-$arch"
  rm -rf "$src" && mkdir -p "$src"
  tar -xf "$TARBALL" -C "$src" --strip-components 1
  cd "$src"

  local extra=()
  if [ "$arch" != "$(uname -m)" ]; then
    extra+=(--enable-cross-compile --target-os=darwin --arch="$arch")
  fi
  if [ "$arch" = "x86_64" ] && ! command -v nasm >/dev/null; then
    extra+=(--disable-x86asm)
  fi

  # PKG_CONFIG_LIBDIR="" stops configure from picking up Homebrew libraries.
  PKG_CONFIG_LIBDIR="" ./configure \
    --prefix="$prefix" \
    --cc="clang -arch $arch" \
    --extra-cflags="-mmacosx-version-min=$MIN_MACOS" \
    --extra-ldflags="-mmacosx-version-min=$MIN_MACOS" \
    ${extra[@]+"${extra[@]}"} \
    --extra-libs=-liconv \
    --disable-autodetect \
    --enable-videotoolbox --enable-audiotoolbox \
    --enable-zlib --enable-bzlib --enable-iconv \
    --disable-network --disable-doc --disable-ffplay --disable-debug \
    --disable-shared --enable-static \
    --disable-devices --disable-indevs --disable-outdevs
  make -j"$(sysctl -n hw.ncpu)"
  make install
}

if [ "${1:-}" = "universal" ]; then
  build_arch x86_64
  build_arch arm64
  for b in ffmpeg ffprobe; do
    lipo -create "$WORK/out-x86_64/bin/$b" "$WORK/out-arm64/bin/$b" -output "$OUT/$b"
  done
else
  arch="$(uname -m)"
  build_arch "$arch"
  cp "$WORK/out-$arch/bin/ffmpeg" "$WORK/out-$arch/bin/ffprobe" "$OUT/"
fi

strip "$OUT/ffmpeg" "$OUT/ffprobe" 2>/dev/null || true
echo "Built:"
file "$OUT/ffmpeg" "$OUT/ffprobe"
echo "Linked libraries (should be system only):"
otool -L "$OUT/ffmpeg"
