# Clai Companion

A small background app that lets Clai use your Mac, Windows or Linux computer:
run commands, open apps and links on your screen, and work with your files.

TALOS can keep running on a server at home. Ask "set up a Node project in
Documents on my Mac" and it happens on the Mac.

## Install

1. Have [Tailscale](https://tailscale.com/download) on, signed in to the same
   account as the computer TALOS runs on.
2. Open **Companion** on your TALOS dashboard and download the app, or paste the
   command shown there.
3. Your dashboard opens and asks about this computer. Click **Allow**.

It starts at login from then on. The menu bar or tray icon shows whether it is
connected and can pause it, show what Clai did, or remove it. On a server
without a screen, the command prints the link to open instead, and
`clai-companion --uninstall` removes the app.

The app isn't registered with Apple or Microsoft, so a downloaded copy has to be
confirmed once: on a Mac under System Settings → Privacy & Security → Open
Anyway, on Windows with More info → Run anyway. The pasted command avoids this.

On a Mac, the system asks about your Desktop, Documents and Downloads folders
after you click Allow. Say yes, or Clai can't work there.

## How it works

The app connects out to TALOS and waits for work (`/api/companion` in
`src/companion_api.py`). Nothing listens on your network, and no admin rights or
SSH server are needed. It runs as you, in your desktop session, which is why it
can open things on your screen. Clai uses it through the `companion_execute`
tool.

What keeps it yours:

- Only someone logged in to your dashboard can approve a computer.
- It looks for TALOS only on Tailscale devices you own, not on ones shared with
  you or owned by others in your tailnet.
- It talks over HTTPS or Tailscale, never plain HTTP on other networks.
- Everything Clai does is written to a log on your computer: **Show What Clai
  Did**.

Once approved, **Clai can do anything there that you can, without asking each
time.** Use Pause when you don't want that, or remove the computer on the
Companion page.

## Develop

Needs Go.

```bash
go test ./...
go run . --no-install --server http://127.0.0.1:8080   # without installing it
./build.sh                                             # all downloads, into dist/
```

`os_darwin.go`, `os_windows.go` and `os_linux.go` hold what differs between
systems. The Mac app has to be built on a Mac.

To release, raise the version in `main.go` and in `src/companion_api.py`. GitHub
Actions publishes it once that reaches master.
