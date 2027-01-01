# Clai for Apple Watch and iPhone

Two screens on the watch: **Talk** and **Activity**. Setup steps for users are on the Companion page of the dashboard and in the main README.

## How it works

    watch  --WatchConnectivity-->  iPhone app  --HTTPS over Tailscale-->  /api/watch

Tailscale runs on the phone, so the watch never talks to TALOS itself. iOS wakes the iPhone app when the watch needs it. The login stays in the iPhone's keychain.

| Path | Contents |
|------|----------|
| `Shared/` | The data model, the Activity screen and the icon, used by both apps |
| `Watch/` | The watch app |
| `iPhone/` | The iPhone app: connecting, chat, and passing on the watch's requests |
| `../src/watch_api.py` | The server side |

## Build

On a Mac with Xcode and its watchOS component:

    watch-app/build.sh

This makes `dist/Clai-Watch.ipa`. It is unsigned; WatchBridge signs it with the user's Apple ID. Two things keep it running on a Series 3: the `armv7k` architecture and the watchOS 8.0 target. The build fails if either is missing.

## Release

Raise `MARKETING_VERSION` in `Clai.xcodeproj/project.pbxproj` and `VERSION` in `src/watch_api.py`, then push to master. `.github/workflows/watch-release.yml` builds and publishes it.
