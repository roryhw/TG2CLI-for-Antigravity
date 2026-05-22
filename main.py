#!/usr/bin/env python3
import asyncio
import logging
import os
import re
import secrets
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from pydantic import BaseModel
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    MessageHandler,
    filters,
)

import db
from logger import logger

load_dotenv()

# ── Config ────────────────────────────────────────────────────────────────────

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
ALLOWED_USER_IDS: set[str] = set(
    filter(None, os.getenv("ALLOWED_USER_IDS", "").split(","))
)

WORKSPACE = str(Path(__file__).resolve().parent / "workspace")
SAVE_DIR = str(Path(__file__).resolve().parent / "data" / "sessions")
TIMEOUT = 300  # seconds before warning/cancelling

# ── ANSI Stripping Helper ─────────────────────────────────────────────────────

ansi_escape = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')

def strip_ansi(text: str) -> str:
    """Strip ANSI color codes from string."""
    return ansi_escape.sub('', text)

# ── Markdown helpers ──────────────────────────────────────────────────────────

async def _send_md(chat_id: int, text: str):
    """Send a message with Markdown, falling back to plain text on any send failure."""
    try:
        return await application.bot.send_message(
            chat_id=chat_id, text=text, parse_mode="Markdown"
        )
    except Exception as e:
        logger.debug(f"Markdown send failed, retrying plain: {e}")
        return await application.bot.send_message(chat_id=chat_id, text=text)


async def _edit_md(msg, text: str):
    """Edit a message with Markdown, falling back to plain text on any edit failure."""
    try:
        await msg.edit_text(text, parse_mode="Markdown")
    except Exception as e:
        if "Message is not modified" in str(e):
            return
        logger.debug(f"Markdown edit failed, retrying plain: {e}")
        try:
            await msg.edit_text(text)
        except Exception as e2:
            if "Message is not modified" not in str(e2):
                logger.debug(f"Plain edit also failed: {e2}")

# ── Per-user state ─────────────────────────────────────────────────────────────

user_queues: dict[str, asyncio.Queue] = {}
user_workers: dict[str, asyncio.Task] = {}
user_processing: set[str] = set()
user_subprocesses: dict[str, asyncio.subprocess.Process] = {}
approval_futures: dict[str, asyncio.Future] = {}  # approval_id → Future
_rejected_cooldown: dict[str, float] = {}  # user_id → last alert timestamp

REJECTED_ALERT_COOLDOWN = 60  # seconds between Telegram alerts per unknown user_id

application: Application = None  # set in main()

# ── FastAPI Application ───────────────────────────────────────────────────────

app = FastAPI(title="TG2CLI Permission Server")

class PermissionRequest(BaseModel):
    conversation_id: str
    command_line: str

@app.post("/permission")
async def gate_permission(req: PermissionRequest):
    conversation_id = req.conversation_id
    command_line = req.command_line

    logger.info(f"Received permission request for conversation {conversation_id}: {command_line}")

    # Map conversation_id to user_id
    user_id = await db.get_user_by_session(conversation_id)
    if not user_id:
        logger.warning(f"No user session found for conversation ID {conversation_id}")
        return {"approved": False, "reason": "No user session found for this conversation ID."}

    approval_id = secrets.token_hex(16)
    future = asyncio.get_running_loop().create_future()
    approval_futures[approval_id] = future

    # Truncate very long commands
    display_cmd = command_line
    if len(display_cmd) > 1500:
        display_cmd = display_cmd[:1500] + "\n… (truncated)"

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Approve", callback_data=f"approve::{approval_id}"),
        InlineKeyboardButton("❌ Deny", callback_data=f"deny::{approval_id}")
    ]])

    text = (
        f"🔐 *Permission Request*\n\n"
        f"Tool: `run_command`\n\n"
        f"```\n{display_cmd}\n```"
    )

    try:
        msg = await application.bot.send_message(
            chat_id=int(user_id),
            text=text,
            parse_mode="Markdown",
            reply_markup=keyboard
        )
    except Exception as e:
        logger.error(f"Failed to send permission request to {user_id}: {e}")
        approval_futures.pop(approval_id, None)
        return {"approved": False, "reason": f"Failed to send Telegram message: {e}"}

    # Wait for the user callback (60.0s timeout)
    approved = False
    try:
        approved = await asyncio.wait_for(future, timeout=60.0)
    except asyncio.TimeoutError:
        approved = False
        try:
            await msg.edit_reply_markup(reply_markup=None)
        except:
            pass
        try:
            await application.bot.send_message(
                chat_id=int(user_id),
                text="⏱ Permission request timed out (auto-denied)."
            )
        except:
            pass

    approval_futures.pop(approval_id, None)
    return {
        "approved": approved,
        "reason": "Command approved by user." if approved else "Command denied by user."
    }

# ── Helpers ───────────────────────────────────────────────────────────────────

def is_allowed(user_id: str) -> bool:
    return user_id in ALLOWED_USER_IDS


def _user_display(user) -> str:
    """Format a Telegram User object as a readable name string."""
    parts = [user.first_name or ""]
    if user.last_name:
        parts.append(user.last_name)
    name = " ".join(p for p in parts if p)
    if user.username:
        return f"{name} (@{user.username})" if name else f"@{user.username}"
    return name or f"id:{user.id}"


async def _record_user(user, is_approved: bool = True):
    """Upsert Telegram user metadata into the users table."""
    await db.upsert_user(
        str(user.id),
        user.first_name or "",
        user.last_name,
        user.username,
        is_approved,
    )


async def _handle_rejected(user, kind: str, content: str = ""):
    """Log and alert approved users when an unknown ID contacts the bot."""
    user_id = str(user.id)
    display = _user_display(user)
    logger.warning(
        f"rejected message from user_id={user_id} name={display!r} kind={kind}"
    )
    log_content = f"{kind}: {content}" if content else kind
    await db.add_log(user_id, "in", "rejected", log_content)
    await _record_user(user, is_approved=False)

    now = time.monotonic()
    if now - _rejected_cooldown.get(user_id, 0) < REJECTED_ALERT_COOLDOWN:
        return
    _rejected_cooldown[user_id] = now

    snippet = content[:200].replace("`", "'") if content else "(no content)"
    text = (
        f"⚠️ *Rejected contact attempt*\n\n"
        f"User ID: `{user_id}`\n"
        f"Name: {display}\n"
        f"Type: {kind}\n"
        f"Content: `{snippet}`"
    )
    for uid in ALLOWED_USER_IDS:
        try:
            await application.bot.send_message(
                chat_id=int(uid),
                text=text,
                parse_mode="Markdown",
            )
        except Exception as e:
            logger.error(f"Failed to send rejection alert to {uid}: {e}")

# ── Telegram Handlers ─────────────────────────────────────────────────────────

async def approval_callback(update: Update, context):
    user_id = str(update.effective_user.id)
    if not is_allowed(user_id):
        query = update.callback_query
        await _handle_rejected(
            update.effective_user, "callback", query.data or ""
        )
        return

    await _record_user(update.effective_user)
    query = update.callback_query
    await query.answer()

    parts = (query.data or "").split("::")
    if len(parts) != 2 or parts[0] not in ("approve", "deny"):
        return

    action, approval_id = parts
    approved = action == "approve"

    # Resolve the blocked policy handler Future
    future = approval_futures.get(approval_id)
    if future and not future.done():
        future.set_result(approved)

    outcome = "✅ Approved" if approved else "❌ Denied"
    try:
        await query.edit_message_text(
            (query.message.text or "") + f"\n\n{outcome}",
            parse_mode="Markdown",
        )
    except Exception:
        pass

    kind = "approval" if approved else "denial"
    await db.add_log(user_id, "in", kind, f"tool=run_command id={approval_id}")


async def message_handler(update: Update, context):
    user_id = str(update.effective_user.id)
    if not is_allowed(user_id):
        await _handle_rejected(
            update.effective_user, "text", (update.message.text or "").strip()
        )
        return

    await _record_user(update.effective_user)
    text = (update.message.text or "").strip()
    if not text:
        return

    # Ensure queue + worker exist for this user
    if user_id not in user_queues:
        user_queues[user_id] = asyncio.Queue()
        user_workers[user_id] = asyncio.create_task(worker(user_id))

    is_busy = user_id in user_processing or not user_queues[user_id].empty()
    await user_queues[user_id].put({"type": "text", "text": text})

    if is_busy:
        await update.message.reply_text(
            "⏳ Queued — will process after current response."
        )


# ── Worker: sequential per-user message processing ────────────────────────────

async def worker(user_id: str):
    while True:
        payload = await user_queues[user_id].get()
        user_processing.add(user_id)
        try:
            await process_message(user_id, payload)
        except Exception as e:
            logger.error(
                f"Unhandled error processing message for {user_id}: {e}",
                exc_info=True,
            )
            try:
                await application.bot.send_message(
                    chat_id=int(user_id), text=f"❌ Internal error: {e}"
                )
            except Exception:
                pass
        finally:
            user_processing.discard(user_id)
            user_queues[user_id].task_done()


async def _typing_loop(chat_id: int):
    """Keep the Telegram typing indicator alive until cancelled."""
    try:
        while True:
            await application.bot.send_chat_action(
                chat_id=chat_id, action=ChatAction.TYPING
            )
            await asyncio.sleep(4)
    except asyncio.CancelledError:
        pass


async def process_message(user_id: str, payload):
    session_id = await db.get_session(user_id)
    chat_id = int(user_id)

    # 1. Parse payload type
    file_path = None
    if isinstance(payload, dict) and payload.get("type") == "multimodal":
        file_path = payload["file_path"]
        text_prompt = payload["text"]
    else:
        text_prompt = payload if isinstance(payload, str) else payload.get("text", "")

    logger.info(f"inbound message from {user_id}: {text_prompt[:80]!r}")
    await db.add_log(user_id, "in", "message", text_prompt, session_id)

    # 2. Show typing indicator
    typing_task = asyncio.create_task(_typing_loop(chat_id))

    # 3. Configure the subprocess environment
    env = os.environ.copy()
    model_override = os.getenv("ANTIGRAVITY_MODEL")
    if model_override:
        env["ANTIGRAVITY_MODEL"] = model_override

    # Construct the agy CLI execution command
    cmd = [
        str(Path.home() / ".local/bin" / "agy"),
        "-p", text_prompt,
        "--log-file", "/dev/stderr"
    ]
    if session_id:
        cmd += ["--conversation", session_id]

    buffer = ""
    last_send_time = 0.0
    last_send_len = 0
    msg = None
    conversation_id = session_id

    async def send_update(force: bool = False):
        nonlocal msg, last_send_time, last_send_len
        clean_text = strip_ansi(buffer)
        if not clean_text.strip():
            return

        now = asyncio.get_event_loop().time()
        if (
            not force
            and (now - last_send_time < 0.6)
            and (len(clean_text) - last_send_len < 30)
        ):
            return

        chunks = [clean_text[i : i + 4096] for i in range(0, len(clean_text), 4096)]

        try:
            if msg is None:
                typing_task.cancel()
                msg = await _send_md(chat_id, chunks[0])
            else:
                await _edit_md(msg, chunks[0])
            
            # Note: We stream into the first message. In case of massive responses, 
            # additional overflow chunks can be handled, but typically printmode outputs fit in one message.
            last_send_time = asyncio.get_event_loop().time()
            last_send_len = len(clean_text)
        except Exception as e:
            logger.error(f"Failed to update Telegram message: {e}")

    try:
        # Spawn agy
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=WORKSPACE,
            env=env
        )
        user_subprocesses[user_id] = proc

        # Concurrently read stdout (for response streaming) and stderr (for logs and conversation ID parsing)
        async def read_stdout():
            nonlocal buffer
            while True:
                chunk = await proc.stdout.read(4096)
                if not chunk:
                    break
                buffer += chunk.decode("utf-8", errors="ignore")
                await send_update()

        async def read_stderr():
            nonlocal conversation_id
            while True:
                line = await proc.stderr.readline()
                if not line:
                    break
                line_str = line.decode("utf-8", errors="ignore")
                logger.debug(f"[agy stderr] {line_str.strip()}")
                
                # Parse created conversation ID
                if "Created conversation" in line_str:
                    parts = line_str.split("Created conversation")
                    if len(parts) > 1:
                        cid = parts[1].strip().split()[0]
                        conversation_id = cid
                        await db.set_session(user_id, cid)
                        logger.info(f"Mapped user {user_id} to new conversation {cid}")
                elif "conversation=" in line_str:
                    parts = line_str.split("conversation=")
                    if len(parts) > 1:
                        cid = parts[1].split(",")[0].split()[0]
                        conversation_id = cid
                        await db.set_session(user_id, cid)
                        logger.info(f"Mapped user {user_id} to conversation {cid}")

        await asyncio.gather(read_stdout(), read_stderr())
        await proc.wait()

    except asyncio.CancelledError:
        logger.info(f"Agent turn cancelled for user {user_id}")
        p = user_subprocesses.get(user_id)
        if p:
            try:
                p.terminate()
                await p.wait()
            except Exception as e:
                logger.error(f"Error terminating agy subprocess: {e}")
        buffer += "\n\n🛑 *Turn cancelled.*"
        raise
    except Exception as err:
        buffer += f"\n\n❌ *Error during execution:* {err}"
        logger.error(f"Agent execution error for user {user_id}: {err}", exc_info=True)
    finally:
        typing_task.cancel()
        user_subprocesses.pop(user_id, None)

    await send_update(force=True)

    if not buffer.strip():
        await application.bot.send_message(
            chat_id=chat_id, text="*(no response)*"
        )

    await db.add_log(user_id, "out", "message", buffer[:8000], conversation_id)

# ── Commands ──────────────────────────────────────────────────────────────────

async def cmd_new(update: Update, context):
    user_id = str(update.effective_user.id)
    if not is_allowed(user_id):
        await _handle_rejected(update.effective_user, "cmd", "/new")
        return
    await _record_user(update.effective_user)
    await db.clear_session(user_id)
    await update.message.reply_text(
        "🆕 New session started. Previous context cleared."
    )
    await db.add_log(user_id, "in", "system", "/new")


async def cmd_cancel(update: Update, context):
    user_id = str(update.effective_user.id)
    if not is_allowed(user_id):
        await _handle_rejected(update.effective_user, "cmd", "/cancel")
        return
    await _record_user(update.effective_user)
    
    proc = user_subprocesses.get(user_id)
    if proc:
        try:
            proc.terminate()
            await update.message.reply_text("🛑 Cancelling the active task…")
        except Exception as e:
            await update.message.reply_text(f"Error cancelling: {e}")
    else:
        await update.message.reply_text("Nothing is running.")
    await db.add_log(user_id, "in", "system", "/cancel")


async def cmd_status(update: Update, context):
    user_id = str(update.effective_user.id)
    if not is_allowed(user_id):
        await _handle_rejected(update.effective_user, "cmd", "/status")
        return
    await _record_user(update.effective_user)
    session_id = await db.get_session(user_id)

    running = "⚙️ Running" if user_id in user_subprocesses else "💤 Idle"
    text = (
        f"📊 *Session Status*\n\n"
        f"State: {running}\n"
        f"Conversation ID: `{session_id or 'none'}`\n"
        f"Model: `{os.getenv('ANTIGRAVITY_MODEL', 'gemini-3.5-flash')}`"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


async def cmd_history(update: Update, context):
    user_id = str(update.effective_user.id)
    if not is_allowed(user_id):
        await _handle_rejected(update.effective_user, "cmd", "/history")
        return
    await _record_user(update.effective_user)
    n = 20
    if context.args:
        try:
            n = max(1, min(int(context.args[0]), 100))
        except ValueError:
            pass
    entries = await db.get_history(user_id, n)
    if not entries:
        await update.message.reply_text("No history found.")
        return
    lines = []
    for e in entries:
        arrow = "→" if e["direction"] == "in" else "←"
        ts = (e["ts"] or "")[:16]
        kind = e["kind"]
        snippet = (e["content"] or "").replace("\n", " ")[:120]
        lines.append(f"`{ts}` {arrow} [{kind}] {snippet}")
    text = "\n".join(lines)
    if len(text) > 4096:
        text = text[:4090] + "…"
    await update.message.reply_text(text, parse_mode="Markdown")


async def cmd_help(update: Update, context):
    user_id = str(update.effective_user.id)
    if not is_allowed(user_id):
        await _handle_rejected(update.effective_user, "cmd", "/help")
        return
    await _record_user(update.effective_user)
    text = (
        "*TG2CLI for Antigravity — Commands*\n\n"
        "Just send any message to talk to the agent.\n\n"
        "/new — Start a fresh session, clear context\n"
        "/cancel — Stop the current running task\n"
        "/status — Session ID, token usage, context %\n"
        "/history `[n]` — Last n log entries (default 20)\n"
        "/restart — Restart the bot process\n"
        "/help — Show this message\n\n"
        "_Shell commands proposed by the agent will require your approval before running._"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


async def photo_handler(update: Update, context):
    user_id = str(update.effective_user.id)
    if not is_allowed(user_id):
        caption = (update.message.caption or "").strip()
        await _handle_rejected(
            update.effective_user,
            "photo",
            f"caption={caption}" if caption else "",
        )
        return

    await _record_user(update.effective_user)
    photo = update.message.photo[-1]  # highest resolution
    caption = (update.message.caption or "").strip()

    now = datetime.now()
    upload_dir = Path(WORKSPACE) / "uploads" / now.strftime("%Y-%m-%d")
    upload_dir.mkdir(parents=True, exist_ok=True)
    filename = f"image_{now.strftime('%H%M%S')}.jpg"
    filepath = upload_dir / filename

    try:
        tg_file = await context.bot.get_file(photo.file_id)
        await tg_file.download_to_drive(str(filepath))
    except Exception as e:
        logger.error(f"Failed to download photo: {e}")
        await update.message.reply_text(f"Failed to download image: {e}")
        return

    # Formulate message instruction for the CLI
    prompt = f"I have uploaded an image in the workspace at uploads/{now.strftime('%Y-%m-%d')}/{filename}. Please read and analyze it."
    if caption:
        prompt += f"\n\nCaption: {caption}"

    if user_id not in user_queues:
        user_queues[user_id] = asyncio.Queue()
        user_workers[user_id] = asyncio.create_task(worker(user_id))

    is_busy = user_id in user_processing or not user_queues[user_id].empty()
    await user_queues[user_id].put({"type": "text", "text": prompt})

    if is_busy:
        await update.message.reply_text(
            "⏳ Queued — will process after current response."
        )


async def document_handler(update: Update, context):
    user_id = str(update.effective_user.id)
    if not is_allowed(user_id):
        doc = update.message.document
        caption = (update.message.caption or "").strip()
        name = doc.file_name or ""
        await _handle_rejected(
            update.effective_user,
            "document",
            f"{name} caption={caption}" if caption else name,
        )
        return

    await _record_user(update.effective_user)
    doc = update.message.document
    caption = (update.message.caption or "").strip()

    now = datetime.now()
    upload_dir = Path(WORKSPACE) / "uploads" / now.strftime("%Y-%m-%d")
    upload_dir.mkdir(parents=True, exist_ok=True)
    original = doc.file_name or ""
    safe_name = (
        "".join(c for c in original if c.isalnum() or c in "._-")
        or f"file_{now.strftime('%H%M%S')}"
    )
    filepath = upload_dir / safe_name

    try:
        tg_file = await context.bot.get_file(doc.file_id)
        await tg_file.download_to_drive(str(filepath))
    except Exception as e:
        logger.error(f"Failed to download document: {e}")
        await update.message.reply_text(f"Failed to download file: {e}")
        return

    # Formulate message instruction for the CLI
    prompt = f"I have uploaded a document in the workspace at uploads/{now.strftime('%Y-%m-%d')}/{safe_name}. Please read and process it."
    if caption:
        prompt += f"\n\nCaption: {caption}"

    if user_id not in user_queues:
        user_queues[user_id] = asyncio.Queue()
        user_workers[user_id] = asyncio.create_task(worker(user_id))

    is_busy = user_id in user_processing or not user_queues[user_id].empty()
    await user_queues[user_id].put({"type": "text", "text": prompt})

    if is_busy:
        await update.message.reply_text(
            "⏳ Queued — will process after current response."
        )


async def non_text_handler(update: Update, context):
    user_id = str(update.effective_user.id)
    if not is_allowed(user_id):
        await _handle_rejected(
            update.effective_user, "media", "unsupported media type"
        )
        return
    await _record_user(update.effective_user)
    await update.message.reply_text(
        "I can only process text, images, and documents — audio, video, and other media types aren't supported."
    )


async def cmd_restart(update: Update, context):
    user_id = str(update.effective_user.id)
    if not is_allowed(user_id):
        await _handle_rejected(update.effective_user, "cmd", "/restart")
        return
    await _record_user(update.effective_user)

    # Terminate active subprocess first
    proc = user_subprocesses.pop(user_id, None)
    if proc:
        try:
            proc.terminate()
            await proc.wait()
        except:
            pass

    await update.message.reply_text("🔄 Restarting…")
    await db.add_log(user_id, "in", "system", "/restart")
    await asyncio.sleep(0.5)

    os.execv(sys.executable, [sys.executable] + sys.argv)


# ── Main ──────────────────────────────────────────────────────────────────────

async def main():
    global application

    if not BOT_TOKEN:
        logger.error("BOT_TOKEN not set")
        sys.exit(1)
    if not ALLOWED_USER_IDS:
        logger.error("ALLOWED_USER_IDS not set")
        sys.exit(1)

    Path(__file__).parent.joinpath("data").mkdir(exist_ok=True)
    Path(WORKSPACE).mkdir(exist_ok=True)

    await db.init_db()

    application = Application.builder().token(BOT_TOKEN).build()
    application.add_handler(CommandHandler("new", cmd_new))
    application.add_handler(CommandHandler("cancel", cmd_cancel))
    application.add_handler(CommandHandler("status", cmd_status))
    application.add_handler(CommandHandler("history", cmd_history))
    application.add_handler(CommandHandler("restart", cmd_restart))
    application.add_handler(CommandHandler("help", cmd_help))
    application.add_handler(CallbackQueryHandler(approval_callback))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, message_handler)
    )
    application.add_handler(MessageHandler(filters.PHOTO, photo_handler))
    application.add_handler(
        MessageHandler(filters.Document.ALL, document_handler)
    )
    application.add_handler(
        MessageHandler(
            ~filters.TEXT
            & ~filters.COMMAND
            & ~filters.PHOTO
            & ~filters.Document.ALL,
            non_text_handler,
        )
    )

    logger.info(f"TG2CLI started — allowed users: {ALLOWED_USER_IDS}")
    await db.add_log("system", "out", "system", "Bot started")

    # Start Telegram bot polling
    await application.initialize()
    await application.start()
    await application.updater.start_polling(drop_pending_updates=True)
    logger.info("Telegram polling started")

    # Run FastAPI / Uvicorn server in the same event loop
    config = uvicorn.Config(app=app, host="127.0.0.1", port=5115, log_level="info")
    server = uvicorn.Server(config)
    
    try:
        await server.serve()
    finally:
        logger.info("Shutting down Telegram bot...")
        await application.updater.stop()
        await application.stop()
        await application.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
