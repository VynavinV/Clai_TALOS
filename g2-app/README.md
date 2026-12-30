# Clai for Even G2

An Even Hub app that puts TALOS on Even G2 glasses: watch agents work,
talk to Clai, answer its questions, and stop everything.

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

   The Even app only lets a package reach the hosts it was packed for, so pack
   again if the address changes. A build stays private to your account until you
   promote it.

3. On the TALOS dashboard, open **Even G2** and get a pairing code. Enter it in
   the Clai app on your phone.

## Controls

| Gesture | Home | Agents working | Talking | Reading | Question |
|---|---|---|---|---|---|
| Tap | Talk | Talk | Done | Talk | Pick the marked answer |
| Swipe | Open the last answer | Switch agent | | Turn page | Move between pages and answers |
| Double-tap | Close | Close | Cancel | Back | Leave it unanswered |

Tap, then hold opens a menu anywhere: read full output, stop everything.

While you talk, your words appear as TALOS hears them and the bars show how
loud you are. Nothing is sent until you confirm the text.

Questions start on "no" and ignore taps for the first second, so a stray tap
can't approve anything.

## Settings

`G2_REPLY_TELEGRAM=0` in TALOS's `.env` stops replies to glasses messages from
also going to Telegram. Links, photos and files can't be opened on the glasses,
so with it off you won't receive them anywhere.

## Tests

```bash
npm test                                             # app
cd ../src && venv/bin/python -m pytest tests/test_g2_api.py   # server
```
