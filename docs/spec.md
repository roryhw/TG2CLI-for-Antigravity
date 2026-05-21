# TG2CLI for Antigravity — Technical Specification

## Overview

TG2CLI for Antigravity is a Telegram bot that provides interactive access to a Google Antigravity coding agent from any device. This version runs the agent by wrapping the native **Antigravity CLI** (`agy`) as a subprocess, maintaining conversation continuity across turns, and gating command execution (`run_command` tool) using a local FastAPI permission server and a global CLI `PreToolUse` hook.

---

## Filesystem Layout

```
/home/<username>/TG2CLI-for-Antigravity/
├── main.py                     # Telegram bot service & FastAPI permission server
├── db.py                       # SQLite database helper
├── logger.py                   # Rotating logger setup
├── requirements.txt            # Python dependencies
├── .env                        # BOT_TOKEN, ALLOWED_USER_IDS, ANTIGRAVITY_MODEL
├── .venv/                      # Python virtual environment
├── hooks.json                  # Workspace hook configuration (reference)
├── hooks/
│   └── pre_tool_hook.py        # Global hook script executed by agy
├── docs/
│   ├── install-instructions.md # Installation instructions
│   ├── spec.md                 # Technical specification (this file)
│   └── userguide.md            # User guide
└── workspace/                  # Subprocess CWD / Workspace for the agent
    └── uploads/                # Directory for uploaded images/documents
```

---

## Security Model

### User Allowlist
- `ALLOWED_USER_IDS` in `.env` — comma-separated Telegram user IDs.
- Every incoming update (messages, button callbacks, commands) is verified at the entrypoint.
- Non-allowlisted users receive zero response (fail-silent) to prevent discovery.
- `.env` permission bits: `600`.

### Rejected-User Logging and Alerting
When an unapproved user ID contacts the bot, `_handle_rejected()` is called:
1. **File log**: emits `WARNING rejected message from user_id=<id> ...` to `data/tg2cli.log`.
2. **SQLite log**: inserts a row into the `log` table with `direction="in"`, `kind="rejected"`, `content="<kind>: <snippet>"`.
3. **Telegram alert**: sends a Markdown message to every ID in `ALLOWED_USER_IDS` reporting the contact attempt (rate-limited to at most once per 60 seconds per unknown user ID).

### Sudo Access
- Since the bot is run by the host user (`<username>`), the agent inherits the host user's system privileges.
- Every command execution tool call (`run_command`) still requires explicit Telegram button approval before it is allowed to run.

---

## Hook Architecture & Permission Server

Command gating is implemented using the `PreToolUse` hook protocol supported by the Antigravity CLI:

1. **Global Hook Registration**: The hook is registered globally in `~/.gemini/config/hooks.json`.
2. **Command Interception**: When `agy` plans to run a tool, it spawns `pre_tool_hook.py` and feeds it JSON details on `stdin`.
3. **Tool Gating**:
   - For all non-command tools (e.g. file reads/writes), `pre_tool_hook.py` instantly outputs `{"decision": "allow"}` and exits.
   - For `run_command` tools, `pre_tool_hook.py` halts execution and sends a `POST` request to `http://localhost:5115/permission` containing the command line and conversation ID.
4. **Approval Routing**:
   - `main.py` receives the request at `/permission`.
   - It queries `sessions` to resolve the `conversation_id` back to the owner's Telegram ID.
   - It sends an inline keyboard to Telegram with `✅ Approve` / `❌ Deny` buttons.
   - It blocks the REST request using an `asyncio.Future` for up to 60 seconds.
5. **Callback Resolution**:
   - Tapping **Approve** resolves the Future to `True` → REST returns `{"approved": true}` → hook prints `{"decision": "allow"}` → `agy` runs the command.
   - Tapping **Deny** or timeout (60s) resolves the Future to `False` → REST returns `{"approved": false}` → hook prints `{"decision": "deny", "reason": "..."}` → `agy` aborts the tool call.

---

## Subprocess Execution and Streaming

The bot calls `agy` as an asynchronous subprocess:
```bash
/home/<username>/.local/bin/agy -p "<prompt>" [--conversation <id>]
```

- **CWD**: The subprocess is executed within `/home/<username>/TG2CLI-for-Antigravity/workspace/` so that it is isolated from the main bot scripts.
- **Environment**: Environment variables are passed through, propagating the `ANTIGRAVITY_MODEL` override if configured in the environment.
- **Output Streaming**:
  - `stdout` is captured and streamed back to the Telegram chat. Updates are throttled to a minimum of `600ms` and `30` characters to respect Telegram rate limits.
  - `stderr` is parsed line-by-line to monitor logs and capture the conversation ID string when a session is created or resumed (e.g. `Created conversation <id>`).
- **Session Continuity**: Captured conversation IDs are stored in the SQLite `sessions` table and supplied on subsequent turns via the `--conversation` argument.

---

## Multimodal Handling

Because `agy` operates in the workspace directory, multimodal inputs are handled natively via workspace placement:

1. **Upload**: Photos and documents sent to Telegram are downloaded and saved to:
   `/home/<username>/TG2CLI-for-Antigravity/workspace/uploads/YYYY-MM-DD/<filename>`
2. **Context Delivery**: The bot sends a text instruction directing the agent to read the file:
   `"I have uploaded a file in the workspace at uploads/YYYY-MM-DD/<filename>. Please read and process it. Caption: <caption_text>"`
3. **Execution**: The agent uses its built-in file view or browser tools to inspect the file from the workspace directory.
