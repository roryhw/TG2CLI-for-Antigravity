# TG2CLI for Antigravity — User Guide

## What is TG2CLI for Antigravity?

TG2CLI for Antigravity is a Telegram bot running on your server that gives you full access to a Google Antigravity coding agent from your phone or any Telegram client. You can hold full conversations with the agent, ask it to run shell commands, edit files, and more — all from Telegram.

---

## Getting Started

Open Telegram, find your private bot, and send any message to start a conversation with the agent. 

The agent will respond just as it would in the terminal, with one key difference: if it wants to run a shell command, it will send a permission approval request with inline buttons. Nothing executes on your server until you approve it.

---

## Sending Messages

Just type and send. The agent responds by streaming its generation in real-time, allowing you to see its output progressively.

**Examples:**
- `what files are in the workspace?`
- `write a python script that parses a CSV and prints a summary`
- `check if nginx is running and show me the last 20 log lines`
- `create a new file called hello.py and make it print hello world`

---

## Permission Approvals

Whenever the agent wants to execute a shell command, you will receive a message like this before it runs:

```
🔐 Permission Request

Tool: run_command

`ls -la /etc/nginx/`

[✅ Approve]  [❌ Deny]
```

- Tap **Approve** to let the agent run the command.
- Tap **Deny** to block it. The agent will receive a denial response and may suggest an alternative.
- If you do not respond within **60 seconds**, the request is automatically denied.

---

## Commands

### `/new` — Start a fresh session
Clears the agent's memory of the current conversation. Use this when you want to start a completely new task unrelated to what you were doing before.
```
/new
→ 🆕 New session started. Previous context cleared.
```

### `/cancel` — Stop what the agent is doing
If the agent is in the middle of a long task and you want to stop it immediately, use `/cancel`. It cancels the active agent task.
```
/cancel
→ 🛑 Cancelling the active task…
```

### `/status` — See session info
Shows the current running state, active Antigravity session ID, and model configuration:
```
/status
→ 📊 Session Status

   State: 💤 Idle
   Conversation ID: `abc123f...`
   Model: `gemini-3.5-flash`
```

### `/history [n]` — View conversation log
Shows the last `n` messages and events from the conversation log (default 20, max 100).
```
/history 10
```

### `/restart` — Restart the bot process
Restarts the bot. Use this if the process becomes unresponsive.
```
/restart
→ 🔄 Restarting…
```

### `/help` — Show available commands
Lists all commands with a short description.

---

## Sending Images

You can send photos directly to the bot. The agent will analyze them using its vision capability:
- Send a photo with no caption — the agent will describe and analyze it.
- Send a photo with a caption — the caption is treated as your instruction.

```
[photo of a chart]
Caption: what trend does this show?
```

Images are saved to the workspace at `uploads/YYYY-MM-DD/image_HHMMSS.jpg` and the agent reads them using its visual analysis tools.

---

## Sending Documents

You can send PDFs, text files, code files, and other documents directly to the bot.
- Send a document with no caption — the agent reads and summarizes it.
- Send a document with a caption — the caption is your instruction.

```
[report.pdf]
Caption: summarise the key findings
```

Files are saved to the workspace at `uploads/YYYY-MM-DD/` using their original filename. The agent can read them directly using its file utilities.

---

## Working Directory

By default, the agent runs in `/home/<username>/TG2CLI-for-Antigravity/workspace/`. This is where files it creates will be placed.

File read/write tools are confined to the workspace directory. To work on other parts of the system, run commands or copy files relative to the workspace.

---

## Managing the Service from the Shell

Since the bot is managed as a Systemd service, you can run these commands from the server's terminal:

```bash
sudo systemctl start tg2cli-antigravity      # start bot
sudo systemctl stop tg2cli-antigravity       # stop bot
sudo systemctl restart tg2cli-antigravity    # restart bot
sudo systemctl status tg2cli-antigravity     # check service status
```

View live logs:
```bash
journalctl -u tg2cli-antigravity -f
```

---

## Troubleshooting

**The bot is not responding**
- Check if the service is running: `sudo systemctl status tg2cli-antigravity`
- Check the log for authentication or permission issues: `journalctl -u tg2cli-antigravity -f`. Ensure the `BOT_TOKEN` is correctly set in `/home/<username>/TG2CLI-for-Antigravity/.env` and the `agy` tool is authenticated.

**Approval buttons do not appear**
- Permission requests apply strictly to shell commands (`run_command`). Safe actions like reading or writing files do not require permission prompts.
