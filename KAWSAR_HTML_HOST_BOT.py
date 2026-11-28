#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
KAWSAR HTML → URL Host Bot (Telegram)
=====================================
Flow:
  1) Force-join Telegram channel
  2) User sends .html file
  3) Bot asks for site name / slug (link name)
  4) Bot hosts file and returns public URL

Hosting backends (auto-pick first that works):
  A) EDGEONE_DEPLOY_URL  – your webhook / EdgeOne deploy endpoint (optional)
  B) LOCAL_HOST_DIR + PUBLIC_BASE_URL – VPS/nginx folder (optional)
  C) catbox.moe free upload (works out of the box)

Config via environment variables (recommended) or edit below.
"""

from __future__ import annotations

import html
import json
import os
import re
import tempfile
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

import telebot
from telebot import types

# =========================================================
# CONFIG
# =========================================================

BOT_TOKEN = os.environ.get("BOT_TOKEN", "YOUR_BOT_TOKEN_HERE").strip()
ADMIN_ID = int(os.environ.get("ADMIN_ID", "0") or 0)

# Force join
FORCE_SUB_CHAT = os.environ.get("FORCE_SUB_CHAT", "@TC_COMMIUNITY").strip()
FORCE_SUB_URL = os.environ.get("FORCE_SUB_URL", "https://t.me/TC_COMMIUNITY").strip()

# Optional: your EdgeOne / custom deploy webhook
# POST multipart: file=html, slug=name  → JSON {"url":"https://...."}
EDGEONE_DEPLOY_URL = os.environ.get("EDGEONE_DEPLOY_URL", "").strip()
EDGEONE_DEPLOY_TOKEN = os.environ.get("EDGEONE_DEPLOY_TOKEN", "").strip()

# Optional: save on your VPS and serve via nginx
# Example: LOCAL_HOST_DIR=/var/www/html-host  PUBLIC_BASE_URL=https://host.yourdomain.com
LOCAL_HOST_DIR = os.environ.get("LOCAL_HOST_DIR", "").strip()
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")

MAX_HTML_MB = float(os.environ.get("MAX_HTML_MB", "8"))
USERS_FILE = os.environ.get("USERS_FILE", "host_bot_users.json")

if not BOT_TOKEN or BOT_TOKEN == "YOUR_BOT_TOKEN_HERE":
    raise RuntimeError("BOT_TOKEN সেট করো (env বা ফাইলে)")

bot = telebot.TeleBot(BOT_TOKEN, parse_mode="HTML", threaded=True)

# user_id -> {"html_bytes": bytes, "filename": str, "waiting_slug": bool}
PENDING: dict[int, dict] = {}


# =========================================================
# USERS
# =========================================================

def load_users() -> dict:
    p = Path(USERS_FILE)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_users(data: dict) -> None:
    try:
        Path(USERS_FILE).write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception as e:
        print("save_users:", e)


def register_user(user) -> None:
    data = load_users()
    uid = str(user.id)
    if uid not in data:
        data[uid] = {
            "id": user.id,
            "name": user.first_name or "",
            "username": user.username or "",
            "joined": int(time.time()),
        }
        save_users(data)


# =========================================================
# FORCE JOIN
# =========================================================

def is_subscribed(user_id: int) -> bool:
    if not FORCE_SUB_CHAT or FORCE_SUB_CHAT in ("@YOUR_CHANNEL", ""):
        return True
    if ADMIN_ID and user_id == ADMIN_ID:
        return True
    try:
        m = bot.get_chat_member(FORCE_SUB_CHAT, user_id)
        return m.status in ("creator", "administrator", "member", "restricted")
    except Exception as e:
        print("sub check:", e)
        # If bot is not admin in channel, check fails — allow admin only
        return False


def force_join_kb() -> types.InlineKeyboardMarkup:
    kb = types.InlineKeyboardMarkup(row_width=1)
    kb.add(types.InlineKeyboardButton("📢 JOIN CHANNEL", url=FORCE_SUB_URL))
    kb.add(types.InlineKeyboardButton("✅ CHECK & UNLOCK", callback_data="check_join"))
    return kb


def send_lock(chat_id: int) -> None:
    bot.send_message(
        chat_id,
        "🔒 <b>ACCESS LOCKED</b>\n\n"
        "বট ব্যবহার করতে আগে চ্যানেলে জয়েন করো।\n\n"
        "1️⃣ <b>JOIN CHANNEL</b> চাপো\n"
        "2️⃣ জয়েন শেষে <b>CHECK & UNLOCK</b>\n\n"
        "তারপর HTML ফাইল পাঠাবে।",
        reply_markup=force_join_kb(),
    )


def access_ok(message) -> bool:
    register_user(message.from_user)
    uid = message.from_user.id
    if ADMIN_ID and uid == ADMIN_ID:
        return True
    if not is_subscribed(uid):
        send_lock(message.chat.id)
        return False
    return True


# =========================================================
# SLUG / HOST HELPERS
# =========================================================

def safe_slug(name: str) -> str:
    name = (name or "").strip().lower()
    name = re.sub(r"^https?://", "", name)
    name = name.split("/")[0]
    name = re.sub(r"[^a-z0-9\-]", "-", name)
    name = re.sub(r"-+", "-", name).strip("-")
    if not name:
        name = f"site-{int(time.time())}"
    return name[:48]


def host_via_edgeone_webhook(html_bytes: bytes, filename: str, slug: str) -> str | None:
    """Optional: POST to your EdgeOne deploy webhook."""
    if not EDGEONE_DEPLOY_URL:
        return None
    boundary = f"----KawsarBoundary{int(time.time())}"
    body = []

    def part(name: str, value: bytes, filename: str | None = None):
        body.append(f"--{boundary}\r\n".encode())
        if filename:
            body.append(
                f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'
                f"Content-Type: text/html\r\n\r\n".encode()
            )
            body.append(value)
            body.append(b"\r\n")
        else:
            body.append(
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
            )
            body.append(value)
            body.append(b"\r\n")

    part("slug", slug.encode())
    part("filename", filename.encode())
    part("file", html_bytes, filename=filename)
    body.append(f"--{boundary}--\r\n".encode())
    data = b"".join(body)

    req = urllib.request.Request(
        EDGEONE_DEPLOY_URL,
        data=data,
        method="POST",
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Authorization": f"Bearer {EDGEONE_DEPLOY_TOKEN}" if EDGEONE_DEPLOY_TOKEN else "",
            "User-Agent": "KAWSAR-HTML-Host-Bot/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read().decode("utf-8", "replace")
    try:
        j = json.loads(raw)
        return j.get("url") or j.get("link") or j.get("href")
    except Exception:
        m = re.search(r"https?://[^\s\"']+", raw)
        return m.group(0) if m else None


def host_via_local(html_bytes: bytes, slug: str) -> str | None:
    if not LOCAL_HOST_DIR or not PUBLIC_BASE_URL:
        return None
    root = Path(LOCAL_HOST_DIR)
    site_dir = root / slug
    site_dir.mkdir(parents=True, exist_ok=True)
    out = site_dir / "index.html"
    out.write_bytes(html_bytes)
    return f"{PUBLIC_BASE_URL}/{slug}/"


def host_via_edgeone_mcp(html_bytes: bytes, slug: str = "") -> str:
    """
    Official EdgeOne Pages MCP HTML deploy (no account token required).
    Flow: get_base_url -> POST html -> public share URL
    """
    import uuid

    req = urllib.request.Request(
        "https://mcp.edgeone.site/get_base_url",
        headers={"User-Agent": "KAWSAR-HTML-Host-Bot/1.0"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        meta = json.loads(r.read().decode("utf-8", "replace"))
    base = meta.get("baseUrl") or meta.get("base_url")
    if not base:
        raise RuntimeError("EdgeOne baseUrl missing")

    # Prefer text; if binary issues, decode as utf-8
    try:
        html_text = html_bytes.decode("utf-8")
    except UnicodeDecodeError:
        html_text = html_bytes.decode("utf-8", errors="replace")

    # Optional title stamp with slug
    if slug and "<title>" in html_text.lower():
        pass  # keep original title
    elif slug and "<head>" in html_text.lower():
        html_text = re.sub(
            r"(?i)<head>",
            f"<head><meta name=\"kawsar-slug\" content=\"{slug}\">",
            html_text,
            count=1,
        )

    payload = json.dumps({"value": html_text}, ensure_ascii=False).encode("utf-8")
    inst = str(uuid.uuid4())
    req2 = urllib.request.Request(
        base,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Installation-ID": inst,
            "User-Agent": "KAWSAR-HTML-Host-Bot/1.0",
        },
    )
    with urllib.request.urlopen(req2, timeout=90) as r:
        out = json.loads(r.read().decode("utf-8", "replace"))
    url = out.get("url") or out.get("link")
    if not url:
        raise RuntimeError(f"EdgeOne deploy bad response: {out}")
    return url


def host_via_catbox(html_bytes: bytes, filename: str) -> str:
    """Free public host — works without API key."""
    boundary = f"----Catbox{int(time.time())}"
    chunks = []
    chunks.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="reqtype"\r\n\r\n'
        f"fileupload\r\n".encode()
    )
    chunks.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="fileToUpload"; filename="{filename}"\r\n'
        f"Content-Type: text/html\r\n\r\n".encode()
    )
    chunks.append(html_bytes)
    chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    data = b"".join(chunks)

    req = urllib.request.Request(
        "https://catbox.moe/user/api.php",
        data=data,
        method="POST",
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "User-Agent": "Mozilla/5.0",
        },
    )
    with urllib.request.urlopen(req, timeout=90) as r:
        url = r.read().decode("utf-8", "replace").strip()
    if not url.startswith("http"):
        raise RuntimeError(f"Catbox response: {url[:200]}")
    return url


def host_html(html_bytes: bytes, filename: str, slug: str) -> tuple[str, str]:
    """Returns (url, method_name)."""
    errors = []

    # 1) EdgeOne Pages MCP (primary — real EdgeOne public URL)
    try:
        url = host_via_edgeone_mcp(html_bytes, slug=slug)
        if url:
            return url, "EdgeOne Pages"
    except Exception as e:
        errors.append(f"EdgeOne MCP: {e}")

    # 2) Custom EdgeOne / webhook (if you set EDGEONE_DEPLOY_URL)
    try:
        url = host_via_edgeone_webhook(html_bytes, filename, slug)
        if url:
            return url, "EdgeOne/Webhook"
    except Exception as e:
        errors.append(f"EdgeOne Webhook: {e}")

    # 3) Local VPS folder
    try:
        url = host_via_local(html_bytes, slug)
        if url:
            return url, "Local VPS"
    except Exception as e:
        errors.append(f"Local: {e}")

    # 4) Catbox fallback
    try:
        url = host_via_catbox(html_bytes, f"{slug}.html")
        return url, "Catbox"
    except Exception as e:
        errors.append(f"Catbox: {e}")

    raise RuntimeError("Hosting failed:\n" + "\n".join(errors))


# =========================================================
# HANDLERS
# =========================================================

@bot.message_handler(commands=["start", "help"])
def cmd_start(message):
    register_user(message.from_user)
    if not access_ok(message):
        return
    bot.send_message(
        message.chat.id,
        "👑 <b>KAWSAR HTML HOST BOT</b>\n\n"
        "HTML → পাবলিক লিংক বানিয়ে দিব।\n\n"
        "<b>কীভাবে:</b>\n"
        "1️⃣ একটি <code>.html</code> ফাইল পাঠাও\n"
        "2️⃣ বট লিংক/নাম (slug) চাইবে — যেমন <code>kawsar-panel</code>\n"
        "3️⃣ হোস্ট করে URL দিবে\n\n"
        f"📢 Channel: {html.escape(FORCE_SUB_URL)}\n"
        "⚡ কমান্ড: /host — আবার শুরু",
    )


@bot.message_handler(commands=["host"])
def cmd_host(message):
    if not access_ok(message):
        return
    PENDING.pop(message.from_user.id, None)
    bot.send_message(
        message.chat.id,
        "📁 এখন তোমার <code>.html</code> ফাইলটা Document হিসেবে পাঠাও।",
    )


@bot.message_handler(commands=["cancel"])
def cmd_cancel(message):
    PENDING.pop(message.from_user.id, None)
    bot.send_message(message.chat.id, "❌ ক্যানসেল হয়েছে।")


@bot.callback_query_handler(func=lambda c: c.data == "check_join")
def cb_check_join(call):
    register_user(call.from_user)
    if is_subscribed(call.from_user.id):
        bot.answer_callback_query(call.id, "✅ Verified!")
        try:
            bot.edit_message_text(
                "🔓 <b>ACCESS UNLOCKED</b>\n\nএখন HTML ফাইল পাঠাও।",
                call.message.chat.id,
                call.message.message_id,
            )
        except Exception:
            pass
    else:
        bot.answer_callback_query(call.id, "❌ আগে চ্যানেলে জয়েন করো", show_alert=True)


@bot.message_handler(content_types=["document"])
def on_document(message):
    if not access_ok(message):
        return

    doc = message.document
    name = (doc.file_name or "file.html").strip()
    lower = name.lower()
    if not lower.endswith((".html", ".htm")):
        bot.reply_to(message, "❌ শুধু <code>.html</code> / <code>.htm</code> পাঠাও।")
        return

    if doc.file_size and doc.file_size > MAX_HTML_MB * 1024 * 1024:
        bot.reply_to(message, f"❌ ফাইল বড় (ম্যাক্স {MAX_HTML_MB} MB)।")
        return

    try:
        info = bot.get_file(doc.file_id)
        data = bot.download_file(info.file_path)
    except Exception as e:
        bot.reply_to(message, f"❌ ডাউনলোড ফেল: <code>{html.escape(str(e)[:200])}</code>")
        return

    if len(data) < 20:
        bot.reply_to(message, "❌ ফাইল খালি বা খুব ছোট।")
        return

    PENDING[message.from_user.id] = {
        "html_bytes": data,
        "filename": name,
        "waiting_slug": True,
    }

    suggest = safe_slug(Path(name).stem)
    bot.reply_to(
        message,
        "✅ HTML রিসিভ হয়েছে।\n\n"
        "🔗 এখন <b>লিংক নাম / slug</b> লিখো।\n"
        f"উদাহরণ: <code>{html.escape(suggest)}</code>\n\n"
        "শুধু eng অক্ষর, নাম্বার, হাইফেন।\n"
        "বাতিল: /cancel",
    )


@bot.message_handler(func=lambda m: m.from_user.id in PENDING and PENDING[m.from_user.id].get("waiting_slug"))
def on_slug(message):
    if not access_ok(message):
        return

    text = (message.text or "").strip()
    if text.startswith("/"):
        return

    slug = safe_slug(text)
    item = PENDING.get(message.from_user.id)
    if not item:
        bot.reply_to(message, "⚠️ আগে HTML পাঠাও। /host")
        return

    status = bot.reply_to(
        message,
        f"⏳ হোস্ট হচ্ছে…\n"
        f"📛 Slug: <code>{html.escape(slug)}</code>\n"
        f"📄 {html.escape(item['filename'])}",
    )

    try:
        url, method = host_html(item["html_bytes"], item["filename"], slug)
        PENDING.pop(message.from_user.id, None)

        try:
            bot.delete_message(message.chat.id, status.message_id)
        except Exception:
            pass

        bot.send_message(
            message.chat.id,
            "👑 ━━━━━━━━━━━━━━━\n"
            "✅ <b>HOST SUCCESS</b>\n"
            "👑 ━━━━━━━━━━━━━━━\n\n"
            f"📄 <code>{html.escape(item['filename'])}</code>\n"
            f"🏷 Slug: <code>{html.escape(slug)}</code>\n"
            f"🛠 Method: <code>{html.escape(method)}</code>\n\n"
            f"🔗 <b>URL:</b>\n{html.escape(url)}\n\n"
            "আবার হোস্ট: /host",
            disable_web_page_preview=False,
        )

        if ADMIN_ID:
            try:
                u = message.from_user
                bot.send_message(
                    ADMIN_ID,
                    f"🌐 Host by {html.escape(u.first_name or '')} "
                    f"@{html.escape(u.username or 'N/A')}\n"
                    f"<code>{u.id}</code>\n"
                    f"{html.escape(method)}\n{html.escape(url)}",
                )
            except Exception:
                pass

    except Exception as e:
        err = traceback.format_exc()
        print(err)
        try:
            bot.edit_message_text(
                f"❌ <b>HOST FAILED</b>\n\n<code>{html.escape(str(e)[:800])}</code>",
                message.chat.id,
                status.message_id,
            )
        except Exception:
            bot.send_message(message.chat.id, f"❌ {html.escape(str(e)[:500])}")


@bot.message_handler(commands=["admin"])
def cmd_admin(message):
    if not ADMIN_ID or message.from_user.id != ADMIN_ID:
        bot.reply_to(message, "⛔ Admin only")
        return
    users = load_users()
    bot.send_message(
        message.chat.id,
        f"👑 Users: <code>{len(users)}</code>\n"
        f"Pending: <code>{len(PENDING)}</code>\n"
        f"EdgeOne webhook: <code>{'ON' if EDGEONE_DEPLOY_URL else 'OFF'}</code>\n"
        f"Local host: <code>{'ON' if LOCAL_HOST_DIR and PUBLIC_BASE_URL else 'OFF'}</code>",
    )


@bot.message_handler(func=lambda m: True, content_types=["text"])
def fallback_text(message):
    if not access_ok(message):
        return
    if message.from_user.id in PENDING:
        return
    bot.send_message(
        message.chat.id,
        "📁 HTML ফাইল Document হিসেবে পাঠাও।\nঅথবা /host",
    )


# =========================================================
# MAIN
# =========================================================

if __name__ == "__main__":
    print("KAWSAR HTML HOST BOT starting…")
    print("Force channel:", FORCE_SUB_CHAT)
    print("EdgeOne webhook:", bool(EDGEONE_DEPLOY_URL))
    print("Local host:", bool(LOCAL_HOST_DIR and PUBLIC_BASE_URL))
    while True:
        try:
            bot.infinity_polling(timeout=30, long_polling_timeout=30, skip_pending=True)
        except Exception as e:
            print("poll error:", e)
            time.sleep(3)
