# The user's computers

Use the user's own Mac, Windows or Linux computers through `companion_execute`: run commands, open apps and links on their screen, work with their files.

Each computer runs the Clai companion app and stays connected over Tailscale.
The system prompt lists the computers under `[Computers]`. TALOS itself usually
runs on a different machine: `execute_command`, `read_file` and the browser
tools work there, not on the user's computer.

## companion_execute

`computer` takes a name or part of one. Leave it out when only one is connected.

- `list`: every computer, whether it is connected, its home folder and shell.
- `run`: a shell command. `cwd` sets the folder, `timeout_s` the limit (default
  120, max 600). Commands get the same PATH and tools as a new terminal window.
  - `background: true` leaves it running and returns a `pid` and a `log` file.
    Use it for dev servers and anything over 10 minutes, and read the log to
    check on it.
- `open`: `target` is a full URL or a path, `app` is an app name. Give either, or
  both to open the target with that app.
- `read_file`, `write_file`: a text file. `write_file` replaces all of it and
  creates missing folders.
- `copy_from`: bring a file (up to 8 MB) to the TALOS machine. Returns
  `local_path`, which `send_telegram_document` and other tools accept.
- `copy_to`: put `local_path` from the TALOS machine at `path` on theirs.

## Examples

Set up a Node project in their Documents folder:

```json
{"action": "run", "command": "node --version; npm --version; ls ~/Documents"}
{"action": "run", "cwd": "~/Documents", "command": "mkdir my-app && cd my-app && npm init -y && npm install express", "timeout_s": 300}
{"action": "run", "cwd": "~/Documents/my-app", "command": "npm start", "background": true}
{"action": "open", "target": "http://localhost:3000"}
```

Open things:

```json
{"action": "open", "target": "https://github.com"}
{"action": "open", "app": "Spotify"}
{"action": "open", "target": "~/Documents/report.pdf", "app": "Preview"}
```

See their screen on a Mac: run `screencapture -x /tmp/screen.png`, then
`copy_from` it. macOS asks the user for permission the first time.

## Notes

- Look before you act: check that a folder or tool exists first.
- Nobody can answer a prompt. Pass `-y` or similar. `sudo` needs a password the
  user would have to type, so prefer installs that don't need it.
- Windows commands are PowerShell. Use `winget` to install, `;` between commands.
- When a computer is offline it is asleep, off Tailscale or paused. Say so; don't
  retry.
- A `hint` in a result says what the user has to allow on their computer.
- This is the user's own computer with their own files. Ask before deleting or
  overwriting something they didn't mention.
