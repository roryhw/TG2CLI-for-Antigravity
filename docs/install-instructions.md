# TG2CLI for Antigravity — Installation Instructions

These instructions cover a full installation of TG2CLI for Antigravity on a Linux machine (Ubuntu/Debian).

Throughout this guide, replace `miniadmin` with your actual OS user account.

---

## Prerequisites

### 1. A Linux machine
The machine must be running when you want to use the bot (e.g. VPS, home server, or desktop).

### 2. Python 3.11 or newer
Verify your Python version:
```bash
python3 --version
```
If not installed:
```bash
sudo apt update && sudo apt install -y python3 python3-venv python3-pip
```

### 3. A Telegram bot token
1. Open Telegram and message [@BotFather](https://t.me/BotFather).
2. Send `/newbot` and follow the prompts to choose a name and username.
3. Save the token provided (e.g. `1234567890:ABCdef...`). Keep this private!

### 4. Your Telegram user ID
Only allowed users can interact with the bot:
1. Message [@userinfobot](https://t.me/userinfobot) on Telegram.
2. It will reply with your numeric ID (e.g. `8541714969`).

### 5. Antigravity CLI (`agy`)
Ensure that the `agy` tool is installed in `/home/miniadmin/.local/bin/agy` and is fully authenticated with your Google account credentials.

---

## Installation Steps

### Step 1 — Verify Project Files
The project directory should be located at `/home/miniadmin/TG2CLI-for-Antigravity/` and contain:
```
/home/miniadmin/TG2CLI-for-Antigravity/
├── main.py
├── db.py
├── logger.py
├── requirements.txt
├── .env
├── tg2cli-antigravity.service
├── hooks.json
├── hooks/
│   └── pre_tool_hook.py
├── docs/
│   ├── install-instructions.md
│   └── spec.md
├── logexplorer/
│   ├── main.py
│   ├── config.py
│   └── tg2cli-web-antigravity.service
└── workspace/
```

### Step 2 — Create the Environment File
Create `/home/miniadmin/TG2CLI-for-Antigravity/.env` and insert your tokens:
```ini
BOT_TOKEN=8242192909:AAEPuIhZ2XE5fFT0Psg7ct0V1qPJeHN0KAk
ALLOWED_USER_IDS=8541714969
ANTIGRAVITY_MODEL=gemini-3.5-flash
```

Secure the `.env` file:
```bash
chmod 600 /home/miniadmin/TG2CLI-for-Antigravity/.env
```

### Step 3 — Install Python virtual environment
Initialize the virtual environment and install the dependencies:
```bash
cd /home/miniadmin/TG2CLI-for-Antigravity
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
```

### Step 4 — Register global hooks in Antigravity
The global `PreToolUse` hook configuration must be set in `~/.gemini/config/hooks.json` to enable command gating:
```json
{
  "hooks": {
    "PreToolUse": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "/home/miniadmin/TG2CLI-for-Antigravity/hooks/pre_tool_hook.py",
            "timeout": 65
          }
        ]
      }
    ]
  }
}
```

---

## Service Configuration & Autostart

We run both the bot and the Log Explorer as systemd system-level services.

### Step 1 — Copy systemd service units
Copy the service files to the system configuration directory:
```bash
sudo cp /home/miniadmin/TG2CLI-for-Antigravity/tg2cli-antigravity.service /etc/systemd/system/
sudo cp /home/miniadmin/TG2CLI-for-Antigravity/logexplorer/tg2cli-web-antigravity.service /etc/systemd/system/
```

### Step 2 — Enable and start the services
Reload systemd to detect the new services, enable them to start on boot, and start them now:
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now tg2cli-antigravity
sudo systemctl enable --now tg2cli-web-antigravity
```

### Step 3 — Verify the services are running
Check the bot status:
```bash
sudo systemctl status tg2cli-antigravity
```

Check the Log Explorer status:
```bash
sudo systemctl status tg2cli-web-antigravity
```

To view live logs from the bot:
```bash
journalctl -u tg2cli-antigravity -f
```

---

## Log Explorer Web Interface

The Log Explorer web UI is running on port `8082`.
- Open your browser and navigate to `http://localhost:8082` (or `http://<server-ip>:8082`).
- **Security Warning:** The Log Explorer has no built-in authentication. Do not expose port `8082` to the public internet. Use an SSH tunnel or keep it on your local LAN only.
