#!/usr/bin/env bash
# Builds the downloads for every platform into companion/dist.
# Needs Go, and a Mac for the Mac app (its menu bar code is not plain Go).
set -euo pipefail
cd "$(dirname "$0")"

version="$(sed -n 's/^const version = "\(.*\)"$/\1/p' main.go)"
rm -rf dist build
mkdir -p dist build

build() { # os arch output [linker flags]
  GOOS="$1" GOARCH="$2" go build -trimpath -ldflags "-s -w ${4:-}" -o "$3" .
}

linux() {
  mkdir -p "build/linux-$1"
  CGO_ENABLED=0 build linux "$2" "build/linux-$1/clai-companion"
  tar -czf "dist/clai-companion-linux-$1.tar.gz" -C "build/linux-$1" clai-companion
}

windows() {
  # Icon and version details; picked up by the build from its file name.
  go run github.com/tc-hib/go-winres@v0.3.3 simply --arch amd64 --icon icons/app.ico --manifest gui \
    --product-name "Clai Companion" --file-description "Clai Companion" \
    --product-version "$version" --file-version "$version"
  CGO_ENABLED=0 build windows amd64 dist/Clai-Companion-windows.exe "-H=windowsgui"
  rm -f rsrc_windows_*.syso
}

macos() {
  local app="build/Clai Companion.app" icons="build/app.iconset"
  mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources" "$icons"
  export MACOSX_DEPLOYMENT_TARGET=12.0 CGO_ENABLED=1
  build darwin arm64 build/mac-arm64 &
  CC="clang -arch x86_64" build darwin amd64 build/mac-amd64
  wait $!
  lipo -create -output "$app/Contents/MacOS/clai-companion" build/mac-arm64 build/mac-amd64
  sed "s/VERSION/$version/" packaging/Info.plist > "$app/Contents/Info.plist"
  for size in 16 32 128 256; do
    sips -z $size $size icons/app.png --out "$icons/icon_${size}x${size}.png" > /dev/null
    sips -z $((size * 2)) $((size * 2)) icons/app.png --out "$icons/icon_${size}x${size}@2x.png" > /dev/null
  done
  iconutil -c icns -o "$app/Contents/Resources/app.icns" "$icons"
  # Signed without a certificate, which is enough for macOS to remember the
  # permissions the user gives it.
  codesign --force --sign - "$app"
  codesign --verify --strict "$app"
  ditto -c -k --keepParent "$app" dist/Clai-Companion-macos.zip
}

jobs=()
linux x64 amd64 & jobs+=($!)
linux arm64 arm64 & jobs+=($!)
windows & jobs+=($!)
if [[ "$(uname -s)" == Darwin ]]; then macos & jobs+=($!); else echo "[skip] the Mac app can only be built on a Mac"; fi
for job in "${jobs[@]}"; do wait "$job"; done
rm -rf build
ls -lh dist
