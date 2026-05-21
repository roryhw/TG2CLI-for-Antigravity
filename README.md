# TG2CLI for Antigravity CLI

A Telegram bot that gives you full access to a **Google Antigravity** coding agent from your phone. Run it on your own server—send messages via Telegram, the agent responds and executes tasks, and every shell command it wants to run requires your explicit tap to approve before anything happens.

---

## What it does

You send a message to your private Telegram bot. TG2CLI passes it to a native Google Antigravity CLI (`agy`) process, streams the response back to Telegram as the agent generates text, and surfaces any shell command approvals as inline buttons before they execute. Sessions persist across messages—the agent remembers the full conversation until you start a new one.

You can send text, images, and documents. The agent can read them from the workspace.

---

## How it works

```
Telegram  →  main.py (5115)  →  Antigravity CLI (agy)
                ↑                       ↓
          POST /permission        Executes tool (run_command)
                ↑                       ↓
            (Approved?)                 ↓
                ↑                       ↓
            Telegram  ← ← ← ← ← ←  PreToolUse Hook (pre_tool_hook.py)
        Inline buttons
```

This version uses the native **Antigravity CLI** (`agy`) and implements command gating via global CLI hooks:
- **FastAPI / Uvicorn Server**: `main.py` hosts a local REST API endpoint on `localhost:5115` to coordinate tool approvals.
- **Global PreToolUse Hook**: A global hook configured in `~/.gemini/config/hooks.json` intercepts `run_command` tools and makes a POST call to the FastAPI server.
- **Interactive Inline Buttons**: When a hook calls back to `main.py`, the user receives an `Approve / Deny` inline keyboard. The hook waits on the HTTP response, and the CLI proceeds only on approval.
- **Confined Workspace**: All agent files are located in `/home/<username>/TG2CLI-for-Antigravity/workspace`. File reads/writes within this directory are auto-approved.

---

## Features

- **Full Antigravity Agent conversations** from Telegram—same capability as the native CLI.
- **Permission approvals**—every shell tool (`run_command`) gets an ✅ / ❌ button before execution; auto-denied after 60 seconds if unanswered. File tools are allowed automatically inside the workspace.
- **Session continuity**—the agent resumes the same conversation across messages via `conversation_id`; `/new` clears it.
- **Streaming responses**—edits the Telegram message as the agent types, throttled to Telegram's rate limits.
- **Image and document support**—send photos or files with an optional caption as your instruction.
- **Message queue**—if you send while the agent is working, your message is queued and processed next.
- **Rejected-user alerting**—any unknown Telegram user ID that contacts the bot triggers a Telegram alert to you; they receive no response whatsoever.
- **`/cancel`**—cancels the active running agent task immediately.
- **`/status`**—shows current session ID and active configuration.
- **Log Explorer** (optional)—dark-themed web UI at port 8082 with conversation browser, error viewer, live feed, and security table.

---

## Prerequisites

- A Linux server (e.g. Ubuntu/Debian).
- Python 3.11 or newer.
- Antigravity CLI (`agy`) installed and authenticated on the system.
- A Telegram bot token from [@BotFather](https://t.me/BotFather).
- Your numeric Telegram user ID (get it from [@userinfobot](https://t.me/userinfobot)).

---

## Quick start

Full step-by-step instructions are in [`docs/install-instructions.md`](docs/install-instructions.md). The short version:

```bash
# 1. Setup workspace
mkdir -p ~/TG2CLI-for-Antigravity/workspace
cd ~/TG2CLI-for-Antigravity

# 2. Setup .env file
nano .env   # Set BOT_TOKEN, ALLOWED_USER_IDS, and ANTIGRAVITY_MODEL

# 3. Install systemd services
sudo cp tg2cli-antigravity.service /etc/systemd/system/
sudo cp logexplorer/tg2cli-web-antigravity.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now tg2cli-antigravity
sudo systemctl enable --now tg2cli-web-antigravity
```

---

## Commands

| Command | Action |
|---|---|
| `/new` | Clear session and start fresh |
| `/cancel` | Stop the current running task |
| `/status` | Session ID, active model, and running state |
| `/history [n]` | Last n log entries (default 20, max 100) |
| `/restart` | Restart TG2CLI process |
| `/help` | List commands |

---

## Security

- **Allowlist only.** Only Telegram user IDs listed in `ALLOWED_USER_IDS` get any response. Everyone else is silently ignored.
- **Approval required for every shell command.** The agent cannot run shell commands without an inline button tap from you. Auto-denied after 60 seconds.
- **LAN-only log explorer.** The web UI has no authentication. Do not expose port 8082 to the internet.
- **Keep `.env` private.** It contains your bot token and configurations.

---

## Documentation

| File | Contents |
|---|---|
| [`docs/install-instructions.md`](docs/install-instructions.md) | Full installation guide — Linux |
| [`docs/spec.md`](docs/spec.md) | Full technical specification |
| [`docs/userguide.md`](docs/userguide.md) | User Guide |
