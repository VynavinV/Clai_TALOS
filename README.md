# Clai TALOS

<p align="center">
<img src="Banner.png" alt="Clai TALOS banner">
</p>

Clai (Conversational language Artificial Intelligence) version: TALOS is a free, self-hosted AI assistant focused on practical automation through Telegram and a local web dashboard.

It is intentionally a single-process Python system: easy to run, easy to debug, and easy to modify.

If you are searching for an easier OpenClaw alternative, a free Claude Cowork alternative for personal use, or a simple AI assistant that does not require platform-level setup, Clai TALOS is built for that use case.

## Quick Install

One-command install for all platforms:

**Linux / macOS:**

```bash
curl -fsSL https://raw.githubusercontent.com/VynavinV/Clai_TALOS/master/scripts/install.sh | bash
```

**Windows (PowerShell):**

```powershell
irm https://raw.githubusercontent.com/VynavinV/Clai_TALOS/master/scripts/install.ps1 | iex
```

The installer auto-detects your OS and architecture, downloads the correct binary, and sets up PATH.

### Pre-built binaries (v0.1.0)

| Platform | Asset | Install method |
|----------|-------|----------------|
| **Linux x64** | `clai-talos-0.1.0-linux-x64.tar.gz` (120 MB) | `curl -fsSL .../install.sh \| bash` or extract manually |
| **Windows x64** | `ClaiTALOS-windows-x64.zip` (94 MB) | `irm .../install.ps1 \| iex` or extract and run `ClaiTALOS.exe` |
| **macOS (universal)** | `clai-talos_0.1.0.dmg` | `curl -fsSL .../install.sh \| bash` or open `.dmg` and drag to Applications |
| **macOS arm64** | `ClaiTALOS-0.1.0-macos-arm64.tar.gz` | `curl -fsSL .../install.sh \| bash` or extract manually |
| **macOS .pkg** | `clai-talos_0.1.0.pkg` | `sudo installer -pkg clai-talos_0.1.0.pkg -target /` |

Download from: [GitHub Releases](https://github.com/VynavinV/Clai_TALOS/releases/tag/v0.1.0)

### Manual install from releases

**Linux:**

```bash
# Download and extract
curl -fsSL -o clai-talos.tar.gz https://github.com/VynavinV/Clai_TALOS/releases/download/v0.1.0/clai-talos-0.1.0-linux-x64.tar.gz
mkdir -p ~/.local/lib/clai-talos && tar -xzf clai-talos.tar.gz -C ~/.local/lib/clai-talos --strip-components=1
ln -sf ~/.local/lib/clai-talos/clai-talos ~/.local/bin/clai-talos
# Ensure ~/.local/bin is in PATH, then:
clai-talos
```

**Windows:**

```powershell
# Download and extract
Invoke-WebRequest -Uri "https://github.com/VynavinV/Clai_TALOS/releases/download/v0.1.0/ClaiTALOS-windows-x64.zip" -OutFile "$env:TEMP\clai-talos.zip"
Expand-Archive "$env:TEMP\clai-talos.zip" "$env:LOCALAPPDATA\Clai_TALOS"
# Run
& "$env:LOCALAPPDATA\Clai_TALOS\ClaiTALOS.exe"
```

**macOS:**

```bash
# Option A: DMG (drag to Applications)
curl -fsSL -o clai-talos.dmg https://github.com/VynavinV/Clai_TALOS/releases/download/v0.1.0/clai-talos_0.1.0.dmg
hdiutil attach clai-talos.dmg
cp -R "/Volumes/Clai TALOS"*/Clai\ TALOS.app /Applications/
hdiutil detach "/Volumes/Clai TALOS"*
open "/Applications/Clai TALOS.app"

# Option B: .pkg (system-wide with launchd service)
curl -fsSL -o clai-talos.pkg https://github.com/VynavinV/Clai_TALOS/releases/download/v0.1.0/clai-talos_0.1.0.pkg
sudo installer -pkg clai-talos.pkg -target /
sudo launchctl kickstart -k system/com.claitalos.service
```

## Installation (Fast Start)

### Manual (Clone and Run)

Download or clone this repository, then open a terminal in the project folder:

```bash
cd Clai_TALOS
```

Run one script:

Linux/macOS:

```bash
./start.sh
```

Windows:

```cmd
start.bat
```

> **Windows status:** Supported for local runtime and EXE preview builds.
> Linux/macOS remain the most-tested platforms.

Open the dashboard:

Go to `http://localhost:8080` and complete signup + onboarding.

### Use Releases (.deb / .pkg / .app / .dmg)

For users who want the fastest install from a GitHub Release asset.

Linux/Ubuntu (.deb):

```bash
# Run in the folder where you downloaded the .deb
sudo apt install ./clai-talos_<version>_amd64.deb
sudo systemctl enable --now clai-talos
sudo systemctl status clai-talos --no-pager
```

If install fails with unmet dependencies like `python3-venv` or `python3-pip` not installable:

```bash
sudo add-apt-repository -y universe
sudo apt update
sudo apt install ./clai-talos_<version>_amd64.deb
```

macOS (.pkg):

```bash
# Run in the folder where you downloaded the .pkg
sudo installer -pkg ./clai-talos_<version>.pkg -target /

# Start and check background service
sudo launchctl kickstart -k system/com.claitalos.service
sudo launchctl print system/com.claitalos.service

# Optional: stop service
sudo launchctl bootout system /Library/LaunchDaemons/com.claitalos.service.plist

# Optional: tail logs
tail -f /usr/local/var/clai-talos/logs/stderr.log
```

macOS (.app / .dmg):

```bash
# If you downloaded the .app directly:
open "./Clai TALOS.app"

# If you downloaded the .dmg:
hdiutil attach ./clai-talos_<version>.dmg
cp -R "/Volumes/Clai TALOS <version>/Clai TALOS.app" /Applications/
hdiutil detach "/Volumes/Clai TALOS <version>"
open "/Applications/Clai TALOS.app"

# Optional: logs for the app bundle runtime
tail -f ~/.clai-talos/logs/stderr.log
```

Open the dashboard at `http://localhost:8080`.

### Use Docker

Use either local build mode (for development) or image mode (no source build).

Local build mode (from repository root):

```bash
# Build and start
docker compose up -d --build

# View logs
docker compose logs -f talos

# Stop
docker compose down
```

Image mode (pull from GitHub Container Registry) aka Docker compose:

```bash
services:
  clai-talos:
    image: ghcr.io/vynavinv/clai-talos:sha-5532fd6
    container_name: clai-talos
    restart: unless-stopped
    ports:
      - "3000:8080"
```

Open the dashboard at `http://localhost:8080`.

Notes:

- Runtime data is persisted in the Docker volume `talos-data`.
- The container sets `TALOS_DATA_DIR=/data`.
- If port `8080` is occupied, set `WEB_PORT` before launch:

```bash
WEB_PORT=8090 docker compose up -d --build
```

In image mode, use:

```bash
WEB_PORT=8090 docker compose -f docker-compose.release.yml up -d
```

If `docker: command not found` appears:

- On Windows: install Docker Desktop and enable WSL integration.
- On Linux: install Docker Engine + Compose plugin, then restart the terminal.

### Headless / SSH mode

For servers or remote machines without a browser:

```bash
./start.sh --headless
```

Windows also supports headless mode:

```cmd
start.bat --headless
```

When no config exists, headless mode offers:

1. **Tailscale + browser path** - Connect Tailscale, start Funnel, and finish onboarding from any device.
2. **Terminal-only path** - Configure Telegram, model provider, API keys, and optional services directly in terminal.

### Upgrade Older Copied Installs (Pre-OTA)

If you have an older copied TALOS folder that predates OTA support, use the legacy updater:

```bash
python scripts/update_legacy_copy.py --target /path/to/old/Clai_TALOS --channel stable
```

Windows example:

```powershell
python scripts/update_legacy_copy.py --target "C:\path\to\old\Clai_TALOS" --channel stable
```

One-command curl updater (Linux/macOS/Git Bash):

```bash
curl -fsSL https://raw.githubusercontent.com/VynavinV/Clai_TALOS/master/scripts/update_via_curl.sh | bash -s -- --target /path/to/old/Clai_TALOS --channel stable
```

Optional prerelease channel:

```bash
curl -fsSL https://raw.githubusercontent.com/VynavinV/Clai_TALOS/master/scripts/update_via_curl.sh | bash -s -- --target /path/to/old/Clai_TALOS --channel prerelease
```

Use `--channel prerelease` if you want preview builds.

This updater preserves runtime/user data in the target copy (for example `.env`, credentials, API keys, Telegram token, logs, database, projects, and local service configs) while overlaying updated code.

## OTA Updates

Clai TALOS includes an over-the-air (OTA) update system that pulls the latest code from the git remote and restarts the bot. Updates are source-git-only using `git pull --ff-only` and `clai restart`.

### Checking for Updates

**Telegram:** `/checkupdate`
**Web Dashboard:** Settings → Over-the-Air Updates → "Check for Updates"
**AI Agent:** Ask "Can you check for updates?"

### Applying Updates

**Telegram:** `/update`
**Web Dashboard:** Settings → Over-the-Air Updates → "Download and Apply"
**AI Agent:** Ask "Can you apply the update?"

The update process:
1. Creates a rollback tag at the current HEAD (e.g., `talos-rollback-20260905-143022`)
2. Pulls latest code from git (`git pull --ff-only`)
3. Installs Python dependencies (`pip install -r requirements.txt`)
4. Restarts the bot via `clai restart`
5. Best-effort health check with auto-rollback if it fails

The bot will be unavailable for ~15 seconds during restart.

### Rolling Back

If an update causes issues, you can rollback to the previous version:

**Telegram:** `/rollback`
**Web Dashboard:** Settings → Over-the-Air Updates → "Rollback to Previous Version"
**AI Agent:** Ask "Can you rollback the update?"

The rollback process:
1. Verifies the rollback tag exists (created by last `apply_update`)
2. Resets git HEAD to the rollback tag (hard reset)
3. Reinstalls Python dependencies
4. Restarts the bot via `clai restart`
5. Deletes the rollback tag and metadata

### Configuration

Environment variables:
- `OTA_ENABLED=1` — Set to `0` to disable all OTA operations
- `TALOS_VERSION` — Override the reported version string
- `OTA_HEALTH_CHECK_URL` — URL to check after restart (default: `http://localhost:{PORT}/`)
- `OTA_HEALTH_CHECK_TIMEOUT_S` — Health check timeout in seconds (default: 30)

### Safety

- Updates use `git pull --ff-only` to avoid merge conflicts
- A rollback tag is created before every update
- All API endpoints require authentication and CSRF protection
- The AI agent will always confirm with the user before applying or rolling back updates
- Health check runs after restart with automatic rollback if it fails

### API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/updates/check` | Check for updates (returns update status + rollback availability) |
| POST | `/api/updates/apply` | Apply update (requires auth + CSRF) |
| POST | `/api/updates/rollback` | Rollback to previous version (requires auth + CSRF) |

### Automatic Update Checks

To set up automatic OTA notifications, create a cron job via the `/cron` Telegram command with a self-prompt:

```
self:check for OTA updates and notify me if one is available
```

The `ota_auto_check()` function in `src/cron_jobs.py` can also be called programmatically.

## What startup does automatically

The startup scripts (`start.sh`, `start.bat`) automatically:

1. Ensure required directories exist (`projects`, `logs/...`).
2. Verify a supported Python runtime (3.10 to 3.13).
3. Create/validate a virtual environment.
4. Install dependencies from `requirements.txt`.
5. Run `setup.py` checks (env defaults, package checks, browser defaults).
6. Launch dashboard and bot runtime.
7. On Linux, `start.sh` may configure passwordless sudo for TALOS setup tasks.

`start.sh` (Linux/macOS) also attempts best-effort Tailscale + Funnel setup.

## Sudoers Behavior (Linux)

TALOS currently uses an opinionated setup path for Linux convenience.

On Linux, `start.sh` can create `/etc/sudoers.d/clai-talos` containing a rule equivalent to:

```text
<current-user> ALL=(ALL) NOPASSWD: ALL
```

This is used so setup steps can run non-interactively.

If this is not acceptable in your environment, review `start.sh` before running TALOS.

To remove the sudoers file later:

```bash
sudo rm -f /etc/sudoers.d/clai-talos
sudo -k
```

This behavior is Linux-specific.

## Table of Contents

- [Quick Install](#quick-install)
- [Who This Is For](#who-this-is-for)
- [Why TALOS Instead of Heavy Platforms](#why-talos-instead-of-heavy-platforms)
- [The Evolution of CLAI (2020-2026)](#the-evolution-of-clai-2020-2026)
- [Capability Overview](#capability-overview)
- [Repository Layout](#repository-layout)
- [Architecture](#architecture)
- [Sudoers Behavior (Linux)](#sudoers-behavior-linux)
- [First Boot and Onboarding](#first-boot-and-onboarding)
- [Upgrade Older Copied Installs (Pre-OTA)](#upgrade-older-copied-installs-pre-ota)
- [OTA Updates](#ota-updates)
- [What startup does automatically](#what-startup-does-automatically)
- [Dashboard Guide](#dashboard-guide)
- [HTTP Routes and API Reference](#http-routes-and-api-reference)
- [Configuration Reference (.env)](#configuration-reference-env)
- [Built-in Tool Reference](#built-in-tool-reference)
- [Multi-Agent Orchestration](#multi-agent-orchestration)
- [Long-Running Tasks](#long-running-tasks)
- [Advanced File Support](#advanced-file-support)
- [Google Ecosystem Integration](#google-ecosystem-integration)
- [Himalaya Email Integration](#himalaya-email-integration)
- [Companion App](#companion-app)
- [Apple Watch App](#apple-watch-app)
- [Browser Automation Notes](#browser-automation-notes)
- [Projects Gateway](#projects-gateway)
- [Data Storage and Persistence](#data-storage-and-persistence)
- [Security Model](#security-model)
- [Operational Notes](#operational-notes)
- [Troubleshooting](#troubleshooting)
- [Development Workflow](#development-workflow)
- [Contributing](#contributing)
- [Security Reporting](#security-reporting)
- [Changelog](#changelog)
- [Documentation Map](#documentation-map)
- [License](#license)

## Who This Is For

Clai TALOS is a good fit if you want:

- a free personal AI assistant that you can self-host
- a simpler alternative to platform-style assistant stacks
- fast setup with one script and a guided onboarding flow
- local control (SQLite + files) instead of distributed infrastructure
- loud errors and straightforward debugging when something fails

It is not aimed at multi-channel enterprise orchestration, large plugin marketplaces, or microservice-heavy deployments.

## Why TALOS Instead of Heavy Platforms

The project philosophy comes from `src/docs/philosophy.md`: simplicity over features, fail loudly, and avoid architecture that hides failure points.

| Common platform pattern | Clai TALOS approach |
|-------------------------|---------------------|
| Multi-channel abstractions | Telegram first + local web dashboard |
| Gateway + nodes + plugin layers | Single Python process |
| Complex registries/config DSLs | File-based tools + straightforward config |
| Silent retries/fallback behavior | Explicit errors and visible logs |
| "Everything" feature scope | Focused personal automation |

If you need broad team collaboration or many messaging channels, OpenClaw or Claude Cowork style stacks may be a better fit. If you want a personal assistant that is easier to set up and maintain, TALOS is designed for that.

## The Evolution of CLAI (2020-2026)

CLAI began in 2020 as a personal experiment in automated interaction: a simple Discord bot built on legacy chatterbot-style architecture.

Over six years, the project evolved through repeated real-world failures, rewrites, and architectural simplification.

- 2020 (v1): Built as a reactive, Discord-based roasting bot to explore basic natural language parsing.
- 2021-2025 (v2-v3): Shifted into iterative chatbot experimentation focused on state management and response latency.
- Early 2026 (v4): Adopted early agentic framework patterns (including OpenClaw-style workflows), which exposed limitations in bloated, vision-heavy, and black-box orchestration.
- 2026 (v5 / TALOS): Rebuilt for reliability first. TALOS uses a high-density core prompt architecture, ephemeral tool injection, and a hybrid-automation design aimed at long-term maintainability.

TALOS is designed as the practical infrastructure this project needed from the beginning: user-first, inspectable, and sustainable for personal AI automation.

## Capability Overview

| Area | Capability | Main Modules |
|------|------------|--------------|
| Conversational interface | Telegram bot + web chat dashboard + WhatsApp + Discord | `src/telegram_bot.py`, `src/whatsapp_bot.py`, `src/discord_bot.py`, `src/bot_handlers.py`, `src/core.py` |
| Orchestration | Tool-calling agent loop, parallel and background subagent delegation, mid-run interrupts, long-task continuations | `src/AI.py`, `src/interrupt_hub.py` |
| Skill ecosystem | Claistore GitHub-backed skill marketplace + community hub | `src/claistore.py`, `src/community_hub/` |
| Persistence | SQLite settings/history/summaries | `src/db.py` |
| Memory | Keyword extraction, relevance ranking | `src/memory.py` |
| Terminal execution | Commands and workflows with safeguards | `src/terminal_tools.py` |
| Scheduling | Cron jobs using croniter | `src/cron_jobs.py` |
| Web search/scrape | Search plus local Scrapy scraping | `src/websearch.py`, `src/scrapy_scraper.py` |
| Browser automation | CDP-driven Chrome automation | `src/browser_automation.py` |
| Google bridge | OAuth + Google action execution | `src/google_integration.py` |
| Email bridge | Himalaya CLI operations | `src/email_tools.py` |
| Your computers | Commands, apps, links and files on your Mac, Windows and Linux computers | `src/companion_api.py`, `companion/` |
| Advanced file support | XLSX and DOCX operations | `src/spreadsheet_tools.py`, `src/docx_tools.py` |
| Live projects | Static project serving + registration | `src/gateway.py` |

## Repository Layout

TALOS keeps all source code under `src/` for a clean repository layout. Python modules, tool docs, web assets, and build scripts all live inside `src/`.

Structure overview:

- Source modules live in `src/` (`AI.py`, `core.py`, `telegram_bot.py`, `model_router.py`, etc.).
- Tool docs and usage references live in `src/tools/`.
- Dashboard pages and static assets live in `src/web/`.
- Additional documentation lives in `src/docs/`.
- Runtime-generated data stays local and ignored (`logs/`, `projects/`, `talos.db`, `.env`, `.credentials`).

## Architecture

### High-level flow

```text
Telegram/Web Request
        |
        v
  core.process_message
        |
        v
    AI.respond
        |
        v
  Tool Selection + Execution
        |
        +--> terminal_tools / browser_automation / websearch / ...
        |
        +--> db + memory persistence
        |
        v
Response back to Telegram or Dashboard chat
```

### Runtime component responsibilities

- `telegram_bot.py`
- Owns the aiohttp web app, auth, onboarding, dashboard APIs, and Telegram runtime lifecycle.
- `core.py`
- Receives user messages, handles simple fast paths, calls `AI.respond`, and streams progress when configured.
- `AI.py`
- Central orchestrator that builds the system prompt, exposes tool schemas, executes tool calls, and manages subagent behavior.
- `db.py`
- Manages SQLite initialization, settings, chat history, and summaries.
- `memory.py`
- Handles long-term memory storage and relevance retrieval.

## First Boot and Onboarding

Unlike older versions, first run is now onboarding-first through the dashboard.

### Step 1: Create admin credentials

If no credentials exist, root route redirects to signup.

- Open `http://localhost:8080`
- Create username/password (stored in `.credentials`)
- Password is stored as bcrypt hash

### Step 2: Onboarding wizard

If `TELEGRAM_BOT_TOKEN` is missing, authenticated users are redirected to onboarding.

Onboarding endpoints support:

- Telegram token + bot name
- model provider + API key + model selection (OpenAI, Anthropic, Gemini, ZhipuAI, NVIDIA, Cerebras, OpenRouter, or Ollama)
- Gemini key
- optional Gmail/Himalaya setup
- optional Google credentials
- Tailscale status check

### Step 3: Operating mode

TALOS can run in two modes:

- Full mode: dashboard + Telegram bot connected
- Web-only mode: dashboard available, Telegram not connected yet

If Telegram startup fails, TALOS continues in web-only mode with explicit console notice.

## Dashboard Guide

Base URL: `http://localhost:8080`

Main pages:

- `/`
- Root router that redirects to signup, login, onboarding, or dashboard based on state.
- `/signup`
- First-time credential creation page.
- `/dashboard`
- Primary control panel and status view.
- `/panel`
- Always-on panel for tablets (system resources with configurable tiles, system checks, live agents, scheduled tasks, model output, and Home Assistant controls). Works on old iPads (iOS 12 Safari); use Safari's "Add to Home Screen" to run it like an app. The agent can also push popups here for yes/no decisions or temporary HTML cards (diagrams) via the `panel_popup` tool.
- `/keys`
- API key management UI.
- `/settings`
- Bot/runtime/integration configuration UI, including Home Assistant connection and recovery/timeout knobs.
- `/companion`
- Downloads for the companion app and the computers connected with it.
- `/tools`
- Toggle built-in tool permissions (`.tools_config`).
- `/projects`
- Project gateway page for generated web projects.
- `/static/chat.html`
- Native web chat UI.

## HTTP Routes and API Reference

### Auth and session routes

| Method | Route | Purpose |
|--------|-------|---------|
| GET | `/` | Root state router |
| GET | `/signup` | Signup page |
| POST | `/api/signup` | Create first credentials |
| POST | `/login` | Login |
| POST | `/logout` | Logout |

### Onboarding routes

| Method | Route | Purpose |
|--------|-------|---------|
| GET | `/onboarding` | Onboarding page |
| POST | `/api/onboarding/telegram` | Save token/name and start Telegram runtime |
| GET | `/api/onboarding/tailscale` | Check Tailscale status |
| POST | `/api/onboarding/model` | Save provider key + model preferences |
| POST | `/api/onboarding/gemini` | Save Gemini key |
| POST | `/api/onboarding/email` | Optional Gmail/Himalaya setup |
| POST | `/api/onboarding/google` | Save Google credentials |

### Dashboard API routes

| Method | Route | Purpose |
|--------|-------|---------|
| GET | `/api/status` | Runtime health summary |
| GET | `/api/keys` | Read managed key states |
| POST | `/api/keys` | Update managed keys |
| GET | `/api/settings` | Read settings values |
| POST | `/api/settings` | Persist settings values |
| GET | `/api/context-usage` | Context utilization meter |
| GET | `/api/google/status` | Google auth status |
| POST | `/api/google/connect` | Start OAuth flow |
| GET | `/oauth/google/callback` | OAuth callback |
| POST | `/api/google/disconnect` | Disconnect Google auth |
| POST | `/api/google/test` | Test Google integration |
| GET | `/api/tools` | Read enabled tool map |
| POST | `/api/tools` | Update tool map |
| GET | `/api/models` | List models |
| POST | `/api/models/fetch` | Refresh provider model list |
| POST | `/api/ollama/setup` | Install and set Ollama model |
| GET | `/api/laya/status` | Decision model health + configuration |
| POST | `/api/laya/test` | Run one test decision |
| POST | `/api/laya/install` | Pull the laya model via Ollama (NDJSON progress) |
| POST | `/api/ollama/upgrade` | Upgrade Ollama and pull the decision model (NDJSON progress) |
| POST | `/api/chat` | Web chat message endpoint |
| POST | `/api/reload` | Hot reload env + clients |
| POST | `/api/restart` | Process restart |

### Panel and Home Assistant routes

| Method | Route | Purpose |
|--------|-------|---------|
| GET | `/panel` | Always-on tablet panel page |
| GET | `/api/tasks` | List scheduled tasks (cron jobs) |
| GET | `/api/system` | System resources: CPU, memory, temps, GPUs, and per-disk storage |
| GET | `/api/activity/history` | Recent activity events |
| GET | `/api/activity/stream` | Live activity events (SSE) |
| GET | `/api/homeassistant/status` | Home Assistant connection check |
| GET | `/api/homeassistant/states` | Home Assistant entity states |
| POST | `/api/homeassistant/service` | Call a Home Assistant service (toggle/run) |
| GET | `/api/panel/popups` | Pending agent popups for open Panel tabs (poll) |
| GET | `/api/panel/popups/content/{id}` | Popup HTML page (same-origin iframe source) |
| POST | `/api/panel/popups/respond` | Answer a yes/no popup (first answer wins) |
| POST | `/api/panel/popups/dismiss` | Dismiss an HTML popup |
| GET | `/api/qr?data=...` | Local QR code generator (PNG) |

#### Setting up the Panel on an iPad (grandma edition)

1. Open `http://<your-computer-ip>:8080/panel` in Safari on the iPad (same Wi-Fi).
2. Tap Share → "Add to Home Screen" → Add. It now opens full screen like an app.
3. To add smart home controls: open Home Assistant, copy the address (e.g. `http://homeassistant.local:8123`), create a long-lived access token (Profile → Security → Long-lived access tokens), and paste both into the Panel's "Home Assistant" card or Settings → Home Assistant.

### Static and project serving routes

| Method | Route | Purpose |
|--------|-------|---------|
| GET | `/static/*` | Dashboard static assets |
| GET | `/projects/` | Project index |
| GET | `/projects/{name}/{path:.*}` | Serve project files |
| GET | `/api/projects` | List registered projects |
| POST | `/api/projects/register` | Register a project |
| POST | `/api/projects/unregister` | Unregister a project |

## Configuration Reference (.env)

TALOS reads `.env` and supports hot reload for most runtime settings.

### Core runtime

| Variable | Default | Description |
|----------|---------|-------------|
| `TELEGRAM_BOT_TOKEN` | empty | Telegram bot token |
| `BOT_NAME` | `Clai-TALOS` | Display name in UI |
| `WEB_PORT` | `8080` | Dashboard listen port |
| `PROJECTS_DIR` | repo `projects/` | Optional custom projects directory |

### Model providers and model selection

| Variable | Default | Description |
|----------|---------|-------------|
| `ZHIPUAI_API_KEY` | empty | Zhipu provider key |
| `GEMINI_API_KEY` | empty | Gemini provider key |
| `OPENAI_API_KEY` | empty | OpenAI provider key |
| `ANTHROPIC_API_KEY` | empty | Anthropic provider key |
| `NVIDIA_API_KEY` | empty | NVIDIA provider key |
| `CEREBRAS_API_KEY` | empty | Cerebras provider key |
| `GROQ_API_KEY` | empty | Groq provider key |
| `QWEN_API_KEY` | empty | Qwen provider key |
| `OPENROUTER_API_KEY` | empty | OpenRouter provider key |
| `MAIN_MODEL` | auto best | Preferred text model |
| `IMAGE_MODEL` | auto best | Preferred vision/image model |
| `CLIENT_BASE_URL` | `https://api.z.ai/api/coding/paas/v4` | Zhipu API base URL |
| `NVIDIA_BASE_URL` | `https://integrate.api.nvidia.com/v1` | NVIDIA API base URL |
| `CEREBRAS_BASE_URL` | `https://api.cerebras.ai/v1` | Cerebras API base URL |
| `GROQ_BASE_URL` | `https://api.groq.com/openai/v1` | Groq API base URL |
| `QWEN_BASE_URL` | `https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1` | Qwen API base URL (international) |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | OpenRouter API base URL |

### Ollama (local models)

| Variable | Default | Description |
|----------|---------|-------------|
| `OLLAMA_MODEL` | empty | Ollama model name (e.g. `llama3`, `mistral`) |
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` | Ollama API base URL |

Ollama runs models locally with no API key. Install from [ollama.com](https://ollama.com), start it, then set `OLLAMA_MODEL` to any model name. The model is pulled automatically on first use. Browse available models at [ollama.com/library](https://ollama.com/library).

### Decision model (System One)

Optional fast typed decisions (choice / score / yes-no probability) used by email
triage, memory ranking, context compaction, smart model routing, and the
experimental browser auto-pilot. Auto mode works by itself: it uses the built-in
laya model (runs inside TALOS, installed automatically) when Ollama is too old
for it, local Ollama 0.40+ with the `laya` model when available, or a hosted
Jev key when set. Everything falls back safely when it is off or unavailable.
See `LAYA_DOCS.md` and Settings → Decision Model.

| Variable | Default | Description |
|----------|---------|-------------|
| `LAYA_ENABLED` | `1` | Master switch for the decision layer |
| `LAYA_PROVIDER` | `auto` | `auto`, `local` (built-in), `ollama`, `jev`, `custom` |
| `LAYA_MODEL` | `laya` | Ollama model name (`laya`, `laya-multilingual`, ...) |
| `LAYA_LOCAL_MODEL` | `english` | Built-in checkpoint (`english`, `multilingual`, `typed-decisions`) |
| `LAYA_AUTO_INSTALL` | `1` | Auto-install the `laya` package into the venv when the built-in backend is needed |
| `LAYA_AUTO_UPDATE_OLLAMA` | `1` | Auto-upgrade Ollama itself when it is too old for the decision model |
| `LAYA_BASE_URL` | empty | Custom Jev-compatible `/v1/systemone` endpoint |
| `LAYA_AUTO_PULL` | `1` | Auto `ollama pull laya` when missing |
| `JEV_API_KEY` | empty | Hosted Jev backend key |
| `LAYA_CONFIDENCE_MIN` | `0.75` | Minimum confidence before acting on a decision |
| `LAYA_EMAIL_TRIAGE` | `1` | Email triage feature toggle |
| `LAYA_MEMORY_RERANK` | `1` | Memory relevance ranking toggle |
| `LAYA_CONTEXT_COMPACT` | `1` | Context compaction toggle |
| `LAYA_MODEL_TRIAGE` | `1` | Smart model routing toggle |
| `LAYA_BROWSER_AUTO` | `1` | Browser auto-pilot toggle |

### Google integration

| Variable | Default | Description |
|----------|---------|-------------|
| `GOOGLE_API_KEY` | empty | Optional API key |
| `GOOGLE_OAUTH_CLIENT_ID` | empty | OAuth client id |
| `GOOGLE_OAUTH_CLIENT_SECRET` | empty | OAuth client secret |
| `GOOGLE_OAUTH_REDIRECT_URI` | auto callback URL | Override OAuth callback URL |
| `GOOGLE_APPS_SCRIPT_URL` | empty | Optional Apps Script endpoint |
| `GOOGLE_OAUTH_SCOPES` | internal defaults | Optional explicit scopes |

### Himalaya email integration

| Variable | Default | Description |
|----------|---------|-------------|
| `HIMALAYA_BIN` | `himalaya` | Himalaya executable |
| `HIMALAYA_CONFIG` | empty | Config file path |
| `HIMALAYA_DEFAULT_ACCOUNT` | empty | Default account alias |

### Voice and media

| Variable | Default | Description |
|----------|---------|-------------|
| `PIPER_VOICE` | `en_US-lessac-medium` | TTS voice selector |

### Home Assistant bridge

| Variable | Default | Description |
|----------|---------|-------------|
| `HOMEASSISTANT_URL` | empty | Home Assistant address, e.g. `http://homeassistant.local:8123` |
| `HOMEASSISTANT_TOKEN` | empty | Long-lived access token (Profile → Security → Long-lived access tokens) |
| `HOMEASSISTANT_ENABLED` | `1` | Show/hide smart home controls on the Panel page |

Requests are proxied through the TALOS server, so the token never reaches the browser.

### Orchestrator limits and safety knobs

| Variable | Default | Description |
|----------|---------|-------------|
| `MAX_TOOL_ROUNDS` | `40` | Max think-act-check rounds per budget segment |
| `MAX_TOOL_CALLS_PER_ROUND` | `30` | Cap tool calls in a single round |
| `MAX_COMMAND_TIMEOUT` | `300` | Max seconds for command tools |
| `MAX_WORKFLOW_STEPS` | `30` | Cap workflow step count |
| `MAX_ORCHESTRATOR_WALL_TIMEOUT_S` | `1800` | Idle wall-clock budget for orchestrator run (active work resets it) |
| `ORCHESTRATOR_TIMEOUT_ENABLED` | `1` | `0` disables the processing timeout entirely |
| `MAX_TASK_CONTINUATIONS` | `6` | Fresh round budgets granted while a task keeps making progress (long-running tasks) |
| `MAX_TOOL_RESULT_CHARS` | `12000` | Tool results are truncated to this size in agent context |
| `MAX_RUN_CONTEXT_CHARS` | `160000` | Past this, older tool results inside a run are compacted |
| `BACKGROUND_SUBAGENT_MAX` | `8` | Concurrent background subagents |
| `RAID_BACKGROUND_SUBAGENT_MAX` | `100` | Background subagent cap while raid mode is on |
| `TALOS_FOLLOWUP_WAIT_S` | `120` | How long a follow-up turn waits for the other background subagents from the same run, so they are reported together |
| `TALOS_FOLLOWUP_MAX_CHAIN` | `10` | Follow-up turns in a row without a user message before it pauses and sends the raw results |
| `MODEL_CALL_TIMEOUT_S` | `300` | Idle timeout for one model call (reasoning models think slowly) |
| `MODEL_CALL_RETRIES` | `1` | Retries of the SAME model on timeout before erroring (no mid-task model switch) |
| `MAX_SUBAGENT_TOOL_ROUNDS` | `20` | Subagent tool rounds cap |
| `MAX_SUBAGENT_TOOL_CALLS_PER_ROUND` | `25` | Subagent calls per round cap |
| `MAX_SUBAGENT_WALL_TIMEOUT_S` | `900` | Subagent idle wall-clock budget |
| `SUBAGENT_MAX_TELEGRAM_MESSAGES` | `3` | Max subagent update messages |
| `SUBAGENT_MAX_TELEGRAM_MESSAGE_CHARS` | `260` | Max chars per subagent update |
| `SUBAGENT_MIN_UPDATE_INTERVAL_S` | `30` | Min spacing between subagent updates |
| `MAX_CONTEXT_CHARS` | `200000` | Context threshold shown in dashboard |

### Recovery watchdog (autoinject)

Read live, so Settings changes apply without a restart.

| Variable | Default | Description |
|----------|---------|-------------|
| `TALOS_STUCK_ENABLED` | `1` | `0` turns off autoinject recovery |
| `TALOS_STUCK_CHECK_INTERVAL_S` | `10` | How often the watchdog checks for progress |
| `TALOS_STUCK_THRESHOLD_S` | `90` | Seconds without progress before recovery is injected |
| `TALOS_STUCK_MAX_INTERVENTIONS` | `2` | Recovery message injections per message |
| `TALOS_STUCK_CANCEL_S` | `600` | Stuck time after which the run is cancelled outright |
| `TALOS_STUCK_AUTO_RETRY` | `1` | Automatic restarts of a hung run with a recovery prompt (`0` disables) |

### Core progress notifier knobs

Read live, so Settings changes apply without a restart. During long tasks,
the runtime sends an automatic Telegram status line ("Still working — 12 min
in. Latest: ...") whenever the agent has been quiet for the silence
threshold, so the user is never left staring at a silent bot.

| Variable | Default | Description |
|----------|---------|-------------|
| `TALOS_PROGRESS_ENABLED` | `1` | `0` turns off automatic progress updates |
| `TALOS_PROGRESS_SILENCE_THRESHOLD_S` | `90` | Quiet time before an auto status is sent |
| `TALOS_PROGRESS_MIN_GAP_S` | `300` | Minimum gap between auto updates |
| `TALOS_PROGRESS_CHECK_INTERVAL_S` | `15` | Progress loop tick |
| `TALOS_PROGRESS_MAX_AUTO_UPDATES` | `60` | Cap on auto updates per task (`0` disables) |

Long tasks also earn a larger messaging budget: each round-budget continuation
grants the orchestrator two extra Telegram updates, and subagents with an idle
timeout of 30 minutes or more get a larger update budget automatically.

### Browser automation defaults (set by `setup.py`)

| Variable | Default | Description |
|----------|---------|-------------|
| `BROWSER_CDP_ENDPOINT` | `http://127.0.0.1:9222` | Chrome CDP endpoint |
| `BROWSER_START_IF_NEEDED` | `1` | Launch Chrome debug automatically if needed |
| `BROWSER_AUTO_CONNECT_ON_RUN` | `1` | Auto-connect before steps |
| `BROWSER_ALLOW_ISOLATED_FALLBACK` | `0` | Allow isolated fallback profile |
| `BROWSER_PROFILE_DIRECTORY` | `auto` | Use last-used Chrome profile |
| `BROWSER_STARTUP_TIMEOUT_S` | `20` | Startup timeout |
| `BROWSER_ISOLATED_PROFILE_DIR` | platform-specific | Isolated fallback profile path |
| `BROWSER_CHROME_USER_DATA_DIR` | platform-specific | Main Chrome user data path |

## Built-in Tool Reference

These tools are exposed by the orchestrator and can be toggled in the dashboard.

| Tool ID | Purpose |
|---------|---------|
| `execute_command` | Run one shell command |
| `execute_workflow` | Run multi-step command workflow |
| `schedule_cron` | Create cron schedule |
| `list_cron` | List scheduled jobs |
| `remove_cron` | Remove scheduled job |
| `save_memory` | Persist memory item |
| `search_memories` | Search memory items |
| `list_memories` | List memory items |
| `delete_memory` | Delete memory |
| `update_memory` | Update memory |
| `set_model_prefs` | Set user model preferences |
| `web_search` | Perform web search |
| `scrape_url` | Local Scrapy content extraction |
| `laya_decide` | Ask the fast decision model typed questions (choice/score/noul) and get calibrated answers |
| `google_execute` | Execute Google actions |
| `email_execute` | Execute Himalaya email actions |
| `homeassistant_execute` | Read and control Home Assistant entities |
| `companion_execute` | Use the user's own computers through the companion app |
| `browser_start_chrome_debug` | Launch Chrome with debug port |
| `browser_connect` | Connect to browser CDP |
| `browser_run` | Execute browser action steps |
| `browser_auto` | Experimental goal-driven browser loop powered by the decision model |
| `browser_state` | Inspect browser session state |
| `browser_disconnect` | Disconnect browser session |
| `read_file` | Read text files safely |
| `write_file` | Atomic file write/overwrite |
| `edit_file` | Exact find/replace edit |
| `spreadsheet_execute` | XLSX expert operations |
| `docx_execute` | DOCX expert operations |
| `create_tool` | Create dynamic reusable tool |
| `list_dynamic_tools` | List dynamic tools |
| `delete_tool` | Delete dynamic tool |
| `spawn_subagent` | Delegate task to subagent |
| `send_telegram_message` | Send direct Telegram text |
| `send_telegram_document` | Send any file as a Telegram document |
| `send_voice_message` | Send Telegram voice message |
| `send_telegram_photo` | Send photo to Telegram |
| `send_telegram_screenshot` | Capture and send screenshot |
| `create_project` | Create and register a live web project |
| `migrate_project` | Register an existing file/directory as a live project |
| `list_projects` | List registered projects |
| `read_tool_guide` | Read the full usage guide for any tool |
| `pa_system` | Speak a message through the host machine speakers (local PA announcements) |
| `panel_popup` | Push a popup to open Panel tabs: blocking yes/no decisions or temporary custom HTML cards (diagrams) |
| `subagent_status` | Check on background subagents |

### Additional integrations

Beyond the tools table above, TALOS ships these runtime integrations:

- **WhatsApp bot** - WhatsApp Cloud API webhook (`/whatsapp/webhook`) configured via onboarding (`WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_ENABLED`). See `src/whatsapp_bot.py`.
- **Discord bot** - Discord Gateway (WebSocket receive + REST send) configured via onboarding (`DISCORD_TOKEN`, `DISCORD_APPLICATION_ID`, `DISCORD_ENABLED`). See `src/discord_bot.py`.
- **Claistore / Community Hub** - GitHub-backed decentralized skill marketplace. Skills can be browsed, uploaded, downloaded, installed, and published from the dashboard (`/claistore`, `/community`, `/api/community*`). Installed skills become dynamic tools. Config: `CLAISTORE_GITHUB_REPO`, `CLAISTORE_GITHUB_TOKEN`, `CLAISTORE_GITHUB_BRANCH`. See `src/claistore.py`.
- **Voice output (TTS)** - `src/voice.py` converts text to speech (gTTS) for Telegram voice replies; the `/voice` handler toggle controls it.
- **PA system (local TTS)** - Server-side announcements through the host speakers with backend auto-selection (Windows SAPI, `say`, `spd-say`, `espeak`).
- **Model routing** - `src/model_router.py` picks between cloud providers and local Ollama models with failover.
- **System monitoring** - `src/system_stats.py` and `src/system_prompt.md` expose host health to the dashboard.
- **Interrupt hub** - `src/interrupt_hub.py` delivers messages sent while the agent is mid-run, injected between model/tool rounds instead of queueing behind the task.
- **Activity tracking** - `src/activity_tracker.py` records per-user activity.
- **OTA updates** - `src/ota_update.py` manages git-based over-the-air updates with rollback (see [OTA Updates](#ota-updates)).
- **Universal GUI desktop skill** - optional community skill (`src/community/universal_gui_desktop_operator_skill.md`) for automating GUI apps via pyautogui/pytesseract.

## Multi-Agent Orchestration

The orchestrator can delegate work to subagents with `spawn_subagent` and monitor them with `subagent_status`. See the full guide in `src/tools/subagent.md`.

### Foreground vs background

- **Foreground** (default): the orchestrator blocks until the subagent finishes and gets its result as the tool output. Best for short, focused passes (research, review, planning).
- **Background** (`background: true`): the tool returns immediately with a `subagent_id`. The subagent keeps working detached while the orchestrator continues other work, its final result is delivered automatically between rounds as a `[SUBAGENT RESULT]` message, and progress can be checked any time with `subagent_status`. If the orchestrator's turn is already over, it is woken in a new turn with the results (failures included) to finish the task and report back. Use this for anything expected to run over ~15 minutes (idle timeout up to 86400s; set `timeout_s` explicitly for long jobs, e.g. 3600).

### Parallelism

Multiple `spawn_subagent` calls in a single orchestrator response run in PARALLEL — useful for fanning out independent research or execution tasks. Up to `BACKGROUND_SUBAGENT_MAX` (default 4) background subagents can be in flight at once.

### Subagent behavior

- Each subagent gets its own role label (e.g. researcher, planner, reviewer, executor) and signs Telegram updates with it in brackets.
- Subagents keep the user posted directly on Telegram: one optional start line, one short update per real milestone (or roughly every 10 minutes on long tasks), and one completion summary. Step-by-step log spam is explicitly rejected.
- Long-running subagents (idle timeout >= 30 minutes) get a larger update budget automatically.
- Subagents get their own round budgets with automatic continuations while they make progress, so long subtasks keep going instead of dying at a step cap.
- Subagents cannot spawn other subagents (no recursive delegation).

### Mid-run interrupts

Messages sent while the agent is mid-run are not queued behind the task: `src/interrupt_hub.py` injects them between model/tool rounds so you can redirect, add info, or cancel while work is in progress.

## Long-Running Tasks

TALOS is built to keep working on a task for as long as it takes rather than dying at a step cap.

- **Round budgets and continuations**: an orchestrator run gets fresh round budgets (`MAX_TASK_CONTINUATIONS`, default 6) as long as it keeps making progress. Each continuation also grants two extra Telegram updates.
- **Stuck recovery (autoinject)**: a watchdog checks for progress every `TALOS_STUCK_CHECK_INTERVAL_S` (default 10s). If a run goes quiet for `TALOS_STUCK_THRESHOLD_S` (default 90s), a recovery prompt is injected automatically; if it stays stuck past `TALOS_STUCK_CANCEL_S` (default 600s), the run is cancelled (or auto-restarted, see [Recovery watchdog](#recovery-watchdog-autoinject)).
- **Automatic progress updates**: during long tasks the runtime sends a Telegram status line ("Still working - 12 min in. Latest: ...") whenever the agent has been quiet past the silence threshold (default 90s, minimum 5 min gap between updates). Tune or disable with the progress notifier knobs.
- **Idle wall-clock timeout**: `MAX_ORCHESTRATOR_WALL_TIMEOUT_S` (default 1800s) bounds idle time only - active work resets it, so genuinely busy tasks are never cut off. Set `ORCHESTRATOR_TIMEOUT_ENABLED=0` to disable the timeout entirely.
- **Context hygiene**: tool results are truncated to `MAX_TOOL_RESULT_CHARS`, and past `MAX_RUN_CONTEXT_CHARS` older tool results inside a run are compacted so a long task does not blow the model context window.
- **Model call patience**: reasoning models think slowly, so each model call gets a generous idle timeout (`MODEL_CALL_TIMEOUT_S`, default 300s) with retries of the same model on timeout - no mid-task model switching.

## Advanced File Support

### XLSX via `spreadsheet_execute`

Supported actions:

- `read_with_pandas`
- `edit_with_openpyxl`
- `recalculate_with_libreoffice`
- `verify_formula_errors`
- `apply_financial_color_coding`

Recommended workflow for financial models:

1. Read with pandas (`read_with_pandas`) to inspect data quickly.
2. Edit with openpyxl (`edit_with_openpyxl`) so formulas and formatting are preserved.
3. Recalculate with LibreOffice (`recalculate_with_libreoffice`) using `scripts/recalc.py`.
4. Verify errors (`verify_formula_errors`) and ensure zero formula error tokens.
5. Apply financial color standards (`apply_financial_color_coding`).

Color rules implemented:

- Inputs: blue
- Formulas: black
- External links: red

LibreOffice recalculation requirements:

- LibreOffice installed
- `soffice` accessible on PATH or `LIBREOFFICE_BIN` set

### DOCX via `docx_execute`

Supported actions:

- `create_with_docx_js`
- `edit_xml`
- `track_replace`
- `set_page_size_dxa`
- `set_table_widths_dxa`
- `normalize_text`
- `validate_xml`

DOCX implementation behavior:

- New docs are generated with Node + `docx` package.
- Existing docs are modified by unpacking zip -> editing XML -> repacking.
- Tracked changes use explicit WordprocessingML tags (`w:del`, `w:ins`).
- Page and table sizing uses DXA units.
- Unicode bullets can be normalized to hyphen.
- Smart quotes/apostrophes can be normalized to XML entities.
- XML validation runs after writes.

Node requirement for DOCX creation:

```bash
npm install docx
```

## Google Ecosystem Integration

Google path is centralized via `google_execute`.

Available patterns include:

- calendar reads/creates
- drive listing/exports
- sheets read/append
- custom Apps Script forwarding if `GOOGLE_APPS_SCRIPT_URL` is set

Operational expectations:

- OAuth is required for private user data.
- `GOOGLE_API_KEY` is optional and does not replace OAuth for user-private resources.
- Integration fails loudly on auth/config errors.

## Himalaya Email Integration

Email path is centralized via `email_execute`.

Supported action families:

- account and folder listing
- message listing and reading
- thread retrieval
- send/reply/forward
- move/copy/delete
- inbox triage (`triage_messages`): the decision model classifies messages (urgent, needs reply, spam, phishing, newsletter) and returns a ready-to-read digest, with optional confident-spam folder moves

Onboarding helper can auto-configure Gmail with app password, writing config under `.himalaya/config.toml` and setting env keys.

## Companion App

Lets Clai use your Mac, Windows or Linux computer while TALOS runs somewhere else: run commands, open apps and links on your screen, and work with your files.

### Set up

On the computer you want Clai to use:

1. Turn on [Tailscale](https://tailscale.com/download), signed in to the same account as the TALOS computer.
2. Open **Companion** on your TALOS dashboard and download the app, or paste the command shown there.

   | System | Download | Command |
   |--------|----------|---------|
   | macOS 12+ | `Clai-Companion-macos.zip` | `curl -fsSL https://<your-dashboard>/companion/install.sh \| sh` |
   | Windows 10+ | `Clai-Companion-windows.exe` | `irm https://<your-dashboard>/companion/install.ps1 \| iex` |
   | Linux x64, ARM64 | `clai-companion-linux-*.tar.gz` | `curl -fsSL https://<your-dashboard>/companion/install.sh \| sh` |

3. Open it. The app isn't registered with Apple or Microsoft, so a downloaded copy has to be confirmed once. On a Mac: System Settings → Privacy & Security → **Open Anyway**. On Windows: **More info** → **Run anyway**. The command skips this.
4. Your dashboard opens and asks about the computer. Click **Allow**. On a Mac, also say yes when the system asks about your folders.

It installs itself and starts at login from then on.

### Use

Ask Clai anywhere you already do. Name the computer if you have more than one.

- "Set up a Node project called shop in Documents on my Mac"
- "Open github.com in the browser on my laptop"
- "Send me the PDF on my desktop"

### Control

Once allowed, **Clai can do anything there that you can, without asking each time.** The icon in the menu bar or system tray can pause it, show a log of what Clai did, or remove the app. **Remove** on the Companion page cuts a computer off from the dashboard.

The app connects out to TALOS over Tailscale, so it opens no ports and needs no admin rights or SSH server. The Companion page has help for common problems. How it works and how to build it: `companion/README.md`.

### API

| Method | Route | Purpose |
|--------|-------|---------|
| GET | `/companion` | Downloads, setup steps and connected computers |
| GET | `/companion/install.sh`, `/companion/install.ps1` | One-line installers |
| GET | `/api/companion/devices` | Connected computers and download links |
| POST | `/api/companion/approve`, `/api/companion/remove` | Allow or remove a computer |
| * | `/api/companion/hello`, `pair`, `jobs`, `result`, `leave` | Used by the app |

## Apple Watch App

Talk to Clai from your wrist, and see what it is doing and its latest answer, wherever you asked. Needs watchOS 8 or newer (**Apple Watch Series 3** works) and an iPhone on iOS 15 or newer. It isn't in the App Store: you install it yourself with [WatchBridge](https://github.com/AdminZachary/WatchBridge), a free third-party tool for Windows, Mac and Linux.

1. On a computer, open **Companion** on your dashboard and download `Clai-Watch.ipa`. Also download WatchBridge (on Windows, iTunes too).
2. Connect the iPhone with a cable, keep the watch unlocked on its charger, and sign in to WatchBridge with your Apple ID. Skip its developer mode step on a Series 3, because watchOS 8 has no such switch. Choose the IPA and install.
3. On the iPhone: Settings → General → VPN & Device Management → your Apple ID → **Trust**. On iOS 16 or newer, also turn on Developer Mode under Privacy & Security.
4. Turn on Tailscale on the iPhone, open **Companion** there, tap **Connect This iPhone**, then **Connect** in the app.

On the watch, **Talk** takes dictation and **Activity** shows the current steps, yes/no questions, Stop, and the latest answer. With a free Apple ID the app runs for 7 days at a time; WatchBridge can renew it automatically.

The watch reaches TALOS through the iPhone app, because Tailscale runs on the phone. How it works and how to build it: `watch-app/README.md`.

| Method | Route | Purpose |
|--------|-------|---------|
| GET/POST | `/api/watch/devices`, `pair-code`, `remove` | Used by the Companion page |
| GET/POST | `/api/watch/pair`, `status`, `message`, `prompt`, `stop` | Used by the app |

## Glasses & Mobile App

Say **"Hey Meta, start Clai"** on Ray-Ban Meta glasses, speak a request for as long as you like, then **tap the glasses touchpad to send**. The transcript goes through the normal orchestrator pipeline; replies land on Telegram and in the Android app as always, and when a long-running job finishes (even 10–20 minutes later), the answer is also **spoken in plain English through the glasses**.

The Android app (`android/`, planned) is a WebView of the dashboard plus a native Meta DAT layer: voice invocation, glasses speech recognition, touchpad-tap stop, and text-to-speech back through the glasses.

How the late spoken reply works: Meta exposes no server-to-glasses push, so the phone app is the bridge. `POST /api/mobile/message` returns `202` immediately with a `run_id`; the run executes in the background and every reply event is persisted to a per-device queue. The app long-polls `GET /api/mobile/events?since=<id>` (cursor + ack, survives drops and app restarts) and speaks `speak_text` events through the glasses. Speech is additive — Telegram mirroring and every other channel behave exactly as before.

Pairing: Settings → **📱 Mobile App & Glasses** → pick your glasses model → create a device token → scan the QR in the app. Tokens are sha256-hashed at rest, shown once, rate-limited, and revocable. Full setup walkthrough: `/docs` on your dashboard.

### Mobile API configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `MOBILE_API_ENABLED` | `1` | Master switch for the mobile API |
| `MOBILE_REPLY_TELEGRAM` | `1` | Mirror glasses-run text replies to Telegram |
| `MOBILE_SPEAK_ENABLED` | `1` | Speak glasses-run replies through the glasses |
| `MOBILE_ALLOW_HTTP` | `0` | Allow plain HTTP off-LAN (Tailscale HTTPS is preferred) |
| `MOBILE_MAX_MESSAGE_CHARS` | `4000` | Max message text from the app |
| `MOBILE_SPEAK_MAX_CHARS` | `300` | Cap for spoken replies |
| `MOBILE_EVENT_RETENTION_DAYS` | `7` | How long undelivered events stay queued |
| `MOBILE_RATE_LIMIT_PER_MIN` | `120` | Per-token request limit |

## Browser Automation Notes

Browser automation is CDP-based and can reuse real logged-in Chrome state.

Key behavior:

- Connects to existing Chrome debug endpoint where possible
- Can start Chrome debug mode if configured
- Isolated fallback profile is opt-in (default off)
- Dashboard and tools expose state/connect/run/disconnect operations
- `eval` step evaluates JS in the page and returns JSON — structured DOM reads (grids, datasets, computed values) and synthetic events stay inside browser_run instead of requiring one-off scripts
- Screenshot steps self-heal on animated pages (freeze animations, retry via raw CDP)
- Browser tool calls are audit-logged to `logs/audit.log` alongside terminal commands
- Chromium binary resolution: system Chrome/Chromium first, then Playwright-managed Chromium (`playwright install chromium`) — start.sh sets both up on fresh machines

If Chrome profile lock issues happen:

- close regular Chrome windows
- retry browser connect/start
- only enable isolated fallback if needed

## Projects Gateway

`gateway.py` serves static projects from `projects/` (or `PROJECTS_DIR`).

Main behaviors:

- Register project metadata in `projects/gateway.json`
- Serve project files at `/projects/{name}/...`
- Provide API for listing/registering projects
- Detect Tailscale base URL and produce full share links

## Data Storage and Persistence

### SQLite database

Database file: `talos.db`

Key tables initialized by `db.py`:

- `user_settings`
- `user_profiles`
- `cron_jobs`
- `chat_history`

Memory storage is initialized by `memory.py` in table `memories`.

### Important local files

| Path | Purpose |
|------|---------|
| `.env` | Runtime configuration |
| `.env.example` | Template variables |
| `.credentials` | Username + bcrypt hash |
| `.security.log` | Auth and security events |
| `.tools_config` | Enabled/disabled tool map |
| `.google_oauth.json` | OAuth token cache (if present) |
| `.himalaya/config.toml` | Email backend config (if created) |
| `logs/web_uploads/` | Uploaded dashboard files |
| `logs/browser/` | Browser automation artifacts |
| `projects/gateway.json` | Registered project map |

## Security Model

Implemented controls include:

- bcrypt password hashing in `.credentials`
- session cookies (`HttpOnly`, `SameSite=Strict`)
- CSRF token generation/validation
- login rate limiting and lockout window
- security event logging in `.security.log`
- path restrictions in file tools for protected dirs/secrets
- companion app computers need approval from a logged-in dashboard session; tokens are stored hashed and can be removed

Operational reminders:

- Use a strong unique dashboard username/password at first setup.
- Dashboard signup requires at least 10 characters.
- Linux users: review [Sudoers Behavior (Linux)](#sudoers-behavior-linux), especially on shared or managed systems.
- Do not expose dashboard publicly without proper network controls.
- Review tool permissions in `/tools` before broad usage.

## Operational Notes

### Status checks

`/api/status` reports:

- bot runtime state
- tailscale state
- funnel state
- venv status
- credentials status
- uptime

### Hot reload vs restart

- Hot reload (`/api/reload`): reloads env and clients without process replacement.
- Restart (`/api/restart`): replaces process and restarts runtime.

### Chat context usage

`/api/context-usage` reports current context usage percentage and state (`safe`, `warning`, `critical`) for web chat profile.

## Troubleshooting

### Dashboard works but Telegram bot offline

Likely causes:

- invalid `TELEGRAM_BOT_TOKEN`
- network restrictions
- Telegram startup failure

Actions:

1. Set token in onboarding or settings.
2. Trigger hot reload.
3. Check console output for startup error details.

### Browser automation cannot connect

Likely causes:

- Chrome not running with debug endpoint
- profile lock contention

Actions:

1. Use browser start/connect tools.
2. Close normal Chrome windows and retry.
3. Enable isolated fallback only if needed.

### XLSX recalculation fails

Likely causes:

- LibreOffice missing
- `soffice` not on PATH

Actions:

1. Install LibreOffice.
2. Set `LIBREOFFICE_BIN` if needed.
3. Retry `recalculate_with_libreoffice`.

### DOCX JavaScript creation fails

Likely causes:

- Node not installed
- `docx` package missing

Actions:

1. Install Node.js.
2. Run `npm install docx`.
3. Retry `create_with_docx_js`.

### Email setup fails in onboarding

Likely causes:

- missing cargo/brew for auto-install path
- invalid Gmail app password
- himalaya binary not on PATH

Actions:

1. Install Himalaya manually.
2. Set `HIMALAYA_BIN` and `HIMALAYA_CONFIG` in settings.
3. Verify account with `email_execute` list actions.

### Ollama model not working

Likely causes:

- Ollama not installed or not running
- model name misspelled
- wrong `OLLAMA_BASE_URL`

Actions:

1. Install Ollama from [ollama.com](https://ollama.com).
2. Start Ollama (`ollama serve` or launch the app).
3. Verify with `ollama list` in terminal.
4. Check `OLLAMA_MODEL` and `OLLAMA_BASE_URL` in settings.
5. Use the "Install & Set Model" button in Settings to auto-pull.

## Development Workflow

### Local run options

Recommended:

```bash
./start.sh
```

Manual:

```bash
cd src
python3 setup.py
source venv/bin/activate
python3 telegram_bot.py
```

### Dependency management

Python dependencies are in `src/requirements.txt`.

Current core packages include:

- python-telegram-bot
- aiohttp
- python-dotenv
- bcrypt
- zhipuai
- google-genai
- openai
- anthropic
- httpx
- croniter
- playwright
- gTTS
- scrapy
- pandas
- openpyxl

### Building distributable packages

Use the unified build orchestrator to create packages for any platform:

```bash
# Build for current platform (auto-detect)
./scripts/build.sh

# Build specific targets
./scripts/build.sh -p linux -t deb          # Linux .deb
./scripts/build.sh -p linux -t tarball      # Linux portable tarball
./scripts/build.sh -p mac -t dmg            # macOS .dmg (requires macOS)
./scripts/build.sh -p mac -t pkg            # macOS .pkg (requires macOS)
./scripts/build.sh -p windows -t exe        # Windows .exe (requires Windows)
./scripts/build.sh -p all --clean           # Build everything possible

# With custom version
./scripts/build.sh -p linux -t tarball -v 1.2.0
```

Output goes to `dist/` by default. Use `-o <dir>` to change the output directory.

CI workflows automatically build and publish release assets on `v*` tags:
- `.github/workflows/windows-exe-release.yml` - Windows EXE zip
- `.github/workflows/macos-release.yml` - macOS .app, .dmg, .pkg
- `.github/workflows/docker-image-release.yml` - Docker image

### Build Windows EXE (preview)

Local build (PowerShell):

```powershell
./src/scripts/build_windows_exe.ps1
```

Each run creates a new versioned artifact using `timestamp-gitsha[-dirty]`.
You can also set your own label:

```powershell
./src/scripts/build_windows_exe.ps1 -Version "v0.2.1"
```

This generates:

- `dist/ClaiTALOS-windows-x64-<version>.zip`
- `dist/ClaiTALOS-windows-x64-latest.zip`
- `dist/SHA256SUMS.txt`
- `dist/SHA256SUMS-<version>.txt`
- `dist/build-manifest.json`

When users launch `ClaiTALOS.exe`, it now:

- shows full setup/install output in the CMD console
- automatically runs headless startup via `clai ./start.bat --headless`

CI release build:

- Workflow: `.github/workflows/windows-exe-release.yml`
- Trigger: manual dispatch or git tags matching `v*`
- Tagged builds publish EXE zip + checksums to GitHub Releases

### Build/Publish Docker Image

Docker release image workflow:

- Workflow: `.github/workflows/docker-image-release.yml`
- Registry: `ghcr.io/vynavinv/clai-talos`
- Triggers:
      - Push to `main` (updates `latest`)
      - Tags matching `v*` (publishes version tags)
      - Manual dispatch

Use the image with:

```bash
docker compose -f src/docker-compose.release.yml up -d
```

### Build macOS PKG

On macOS:

```bash
chmod +x src/scripts/build_pkg.sh
./src/scripts/build_pkg.sh 0.1.0
```

This generates:

- `dist/pkg/clai-talos_<version>.pkg`

### Build macOS APP

On macOS:

```bash
chmod +x src/scripts/build_app.sh
./src/scripts/build_app.sh 0.1.0
```

This generates:

- `dist/app/Clai TALOS.app`

### Build macOS DMG

On macOS:

```bash
chmod +x src/scripts/build_dmg.sh
./src/scripts/build_dmg.sh 0.1.0
```

This generates:

- `dist/dmg/clai-talos_<version>.dmg`

### Extending tools

Two paths (see [MAKING_TOOLS.md](src/docs/MAKING_TOOLS.md) for full guide):

- Add native Python tool implementation and register in `src/AI.py`.
- Use dynamic tools (`create_tool`, `list_dynamic_tools`, `delete_tool`) for command-template style tools.

## Contributing

See `CONTRIBUTING.md` for local setup, coding standards, and pull request workflow.

## Security Reporting

See `SECURITY.md` for vulnerability reporting guidance.

## Changelog

See `src/docs/CHANGELOG.md` for release notes and notable changes.

## Documentation Map

Top-level docs:

- `src/docs/philosophy.md` - project philosophy and complexity boundaries
- `companion/README.md` - companion app: how it works, building and releasing
- `watch-app/README.md` - Apple Watch app: how it works, building and releasing
- `CONTRIBUTING.md` - contribution workflow and standards
- `SECURITY.md` - vulnerability reporting policy
- `CODE_OF_CONDUCT.md` - contributor behavior expectations
- `src/docs/CHANGELOG.md` - release history
- `src/tools/*.md` - per-tool usage documentation

Current tool docs:

- `src/docs/MAKING_TOOLS.md`
- `src/tools/browser.md`
- `src/tools/companion.md`
- `src/tools/backup_creator.md`
- `src/tools/cron.md`
- `src/tools/docx_execute.md`
- `src/tools/dynamic_tools.md`
- `src/tools/email.md`
- `src/tools/file_tools.md`
- `src/tools/gateway.md`
- `src/tools/git_commit.md`
- `src/tools/google.md`
- `src/tools/homeassistant.md`
- `src/tools/log_viewer.md`
- `src/tools/memory.md`
- `src/tools/model_prefs.md`
- `src/tools/ota.md`
- `src/tools/pa_system.md`
- `src/tools/port_checker.md`
- `src/tools/presentation.md`
- `src/tools/project_starter.md`
- `src/tools/scrape_url.md`
- `src/tools/spreadsheet_execute.md`
- `src/tools/subagent.md`
- `src/tools/system_info.md`
- `src/tools/telegram.md`
- `src/tools/terminal.md`
- `src/tools/voice.md`
- `src/tools/websearch.md`

## License

MIT (see `LICENSE`).
