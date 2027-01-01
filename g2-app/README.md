# Clai for Even G2

An Even Hub app that puts TALOS on Even G2 glasses: talk to Clai, watch agents
work, see cards it puts on the display, answer its questions, and switch things
at home. A widget and alerts cover the time when the app is closed.

It has its own server API (`src/g2_api.py`, `/api/g2/*`) and its own pairing.
It shares nothing with the Meta glasses app in `android/`.

## Run it

1. Update and start TALOS as usual.

2. Put the app on your glasses, either way:

   **From this Mac, for development.** Phone and Mac on the same Wi-Fi:

   ```bash
   cd g2-app
   npm install
   npm run dev
   npm run qr -- --url http://<mac-ip>:5173   # in a second terminal; scan it in the Even app
   ```

   **Installed.** TALOS must be reachable over HTTPS, such as its Tailscale address:

   ```bash
   TALOS_URL=https://my-mac.tailnet.ts.net npm run pack
   npx evenhub login
   npx evenhub create clai.ehpk --name Clai --tagline "TALOS on your glasses"
   ```

   For the dashboard widget and alerts, add the key from the dashboard,
   under **Settings → Even G2**: `TALOS_URL=… TALOS_KEY=… npm run pack`. The key is stored in
   the package, and whoever has it can read Clai's status and alerts, so keep
   such a build to yourself. They need Even Realities App 2.5 or newer.

   The Even app only lets a package reach the hosts it was packed for, so pack
   again if the address changes. A build stays private to your account until you
   promote it.

3. On the TALOS dashboard, open **Settings → Even G2** and get a pairing code. Enter it in
   the Clai app on your phone.

## Controls

| Gesture | Home | Agents working | Talking | Reading, cards | Question | Smart home |
|---|---|---|---|---|---|---|
| Tap | Pick the marked line, "Talk" at first | Talk | Done | Talk | Pick the marked answer | Switch |
| Swipe | Move the mark | Switch agent | | Turn page, then the next card | Move between pages and answers | Move the mark |
| Double-tap | Close | Close | Cancel | Back | Leave it unanswered | Back |

Tap, then hold opens a menu anywhere: read full output, stop everything.

While you talk, your words appear as TALOS hears them and the bars show how
loud you are. Nothing is sent until you confirm the text.

Questions start on "no" and ignore taps for the first second, so a stray tap
can't approve anything.

## Cards

Clai puts lists, tables, bars, big numbers, line charts, text and small drawings
on the display with its `glasses_show` tool: ask it to show you something. A card
opens by itself, and the last ten stay under **Cards** until TALOS restarts.
Cards sent to the Panel appear here too. Drawings and Panel cards need Chrome or
Chromium on the TALOS machine.

## Smart home

**Smart home** appears once Home Assistant is set up in TALOS. It lists lights,
scenes, switches, fans, helpers and scripts, up to 60.

## Widget and alerts

The widget shows what Clai is doing and its last answer. Alerts arrive when Clai
needs an answer, when a run of over a minute finishes, and when Clai marks a card
as worth interrupting for. The Even app fetches both about once a minute while it
is running, so a question with a short time limit can expire first.

After installing: add the widget to the glasses dashboard in the Even app, and
allow notifications for Clai when it asks.

## Settings

`G2_REPLY_TELEGRAM=0` in TALOS's `.env` stops replies to glasses messages from
also going to Telegram. Links, photos and files can't be opened on the glasses,
so with it off you won't receive them anywhere.

## Tests

```bash
npm test                                             # app
cd ../src && venv/bin/python -m pytest tests/test_g2_api.py   # server
```
