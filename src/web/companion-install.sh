#!/bin/sh
# Installs the Clai companion app for the current user. No admin rights needed.
set -eu

server='{{SERVER}}'
release='{{RELEASE}}'

fail() { echo "[fail] $1" >&2; exit 1; }

[ "$(id -u)" -ne 0 ] || [ -z "${SUDO_USER:-}" ] || fail "Run this without sudo: the app works as you, not as root."

case "$(uname -s)" in
  Darwin) file='{{MACOS}}' ;;
  Linux)
    case "$(uname -m)" in
      x86_64|amd64) file='{{LINUX}}' ;;
      aarch64|arm64) file='{{LINUX_ARM}}' ;;
      *) fail "There is no companion app for $(uname -m)." ;;
    esac ;;
  *) fail "There is no companion app for $(uname -s)." ;;
esac

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

echo "Downloading the companion app..."
curl -fL --progress-bar -o "$tmp/$file" "$release/$file" || fail "Could not download $release/$file"

if [ "$file" = '{{MACOS}}' ]; then
  ditto -x -k "$tmp/$file" "$tmp"
  app="$tmp/Clai Companion.app/Contents/MacOS/clai-companion"
else
  tar -xzf "$tmp/$file" -C "$tmp"
  app="$tmp/clai-companion"
fi

"$app" --server "$server"
