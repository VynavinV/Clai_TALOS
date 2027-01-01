#!/usr/bin/env bash
# Builds watch-app/dist/Clai-Watch.ipa. Needs a Mac with Xcode.
# It is unsigned: WatchBridge signs it with the user's own Apple ID.
set -euo pipefail
cd "$(dirname "$0")"

rm -rf build dist
mkdir -p build/Payload dist
xcodebuild -quiet -project Clai.xcodeproj -target Clai -configuration Release \
  SYMROOT="$PWD/build" OBJROOT="$PWD/build/obj" CODE_SIGNING_ALLOWED=NO
cp -R build/Release-iphoneos/Clai.app build/Payload/

watch=build/Payload/Clai.app/Watch/ClaiWatch.app
lipo "$watch/ClaiWatch" -verify_arch armv7k arm64_32 # armv7k is the Series 3
[[ "$(plutil -extract MinimumOSVersion raw "$watch/Info.plist")" == 8.0 ]]
(cd build && zip -qr ../dist/Clai-Watch.ipa Payload)
rm -rf build
ls -lh dist
