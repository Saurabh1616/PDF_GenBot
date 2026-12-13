import asyncio
import hmac
import io
import os
import signal
import time
import img2pdf
from aiohttp import web
from PyPDF2 import PdfMerger
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CallbackQueryHandler, CommandHandler, MessageHandler, filters, ContextTypes
from telegram.error import BadRequest, TelegramError

# --- CONFIGURATION ---
TOKEN = (os.environ.get("BOT_TOKEN") or os.environ.get("TOKEN") or "").strip()
CHANNEL_ID = os.environ.get("CHANNEL_ID", "@Snorlax08").strip()
CHANNEL_LINK = os.environ.get("CHANNEL_LINK", "https://t.me/Snorlax08").strip()
WEBHOOK_URL = (os.environ.get("WEBHOOK_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
WEBHOOK_PATH = "/" + os.environ.get("WEBHOOK_PATH", "/webhook").strip().lstrip("/")
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "").strip()
PORT = int(os.environ.get("PORT", "8080"))

# Storage for user files
user_data = {} # Stores list of bytes (images or PDFs)
pending_files = {} # Stores file_id + type while user joins the channel
pending_done = set() # Users who tapped /done before joining
BOOT_TIME = time.monotonic()

async def is_subscribed(app, user_id):
    try:
        member = await app.bot.get_chat_member(chat_id=CHANNEL_ID, user_id=user_id)
        return member.status in ['member', 'creator', 'administrator']
    except BadRequest:
        return False

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🚀 Snorlax PDF Generator Bot \n\n"
        "1️⃣ Send Photos to make a PDF.\n"
        "2️⃣ Send PDF Files to merge them.\n"
        "3️⃣ Type /done to finish.\n"
        "4️⃣ Type /clear to reset."
    )


async def ping(update: Update, context: ContextTypes.DEFAULT_TYPE):
    t0 = time.perf_counter()
    msg = await update.message.reply_text("🏓 Checking ping...")
    latency_ms = (time.perf_counter() - t0) * 1000.0
    uptime_s = max(0, int(time.monotonic() - BOOT_TIME))
    hrs, rem = divmod(uptime_s, 3600)
    mins, secs = divmod(rem, 60)
    await msg.edit_text(
        f"🏓 <b>Pong!</b>\n⚡ <b>Latency:</b> <code>{latency_ms:.0f} ms</code>\n"
        f"⏱ <b>Uptime:</b> <code>{hrs}h {mins}m {secs}s</code>\n🤖 <b>Status:</b> Active &amp; Online",
        parse_mode="HTML",
    )

async def _build_forcesub_markup():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📢 Join Channel", url=CHANNEL_LINK)],
        [InlineKeyboardButton("🔄 Try Again", callback_data="try_again")],
    ])


async def collect_files(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    if update.message.photo:
        file_id = update.message.photo[-1].file_id
        ext = "photo"
    else:
        file_id = update.message.document.file_id
        ext = "pdf"

    if not await is_subscribed(context.application, user_id):
        pending_files.setdefault(user_id, []).append({"type": ext, "file_id": file_id})
        return await update.message.reply_text(
            f"🚫 Join {CHANNEL_ID} to use this bot!\n"
            f"📥 Saved {len(pending_files[user_id])} item(s) — tap <b>🔄 Try Again</b> after joining so you don't have to resend!",
            parse_mode="HTML",
            reply_markup=await _build_forcesub_markup(),
        )

    if user_id not in user_data:
        user_data[user_id] = []

    file = await context.bot.get_file(file_id)
    file_bytes = await file.download_as_bytearray()
    user_data[user_id].append({"type": ext, "content": bytes(file_bytes)})
    
    await update.message.reply_text(f"📥 Added! Total items: {len(user_data[user_id])}. Send more or /done.")

async def _execute_merge_for_user(user_id: int, reply_target):
    if user_id not in user_data or not user_data[user_id]:
        return await reply_target.reply_text("❌ No files sent!")

    await reply_target.reply_text("⚙️ Processing your request...")
    
    try:
        first_item_type = user_data[user_id][0]['type']
        output_pdf = io.BytesIO()

        if first_item_type == "photo":
            # Image to PDF Logic
            imgs = [item['content'] for item in user_data[user_id]]
            pdf_data = img2pdf.convert(imgs)
            output_pdf.write(pdf_data)
        else:
            # PDF Merging Logic
            merger = PdfMerger()
            for item in user_data[user_id]:
                merger.append(io.BytesIO(item['content']))
            merger.write(output_pdf)
            merger.close()

        output_pdf.seek(0)
        output_pdf.name = "Snorlax_Merged.pdf"
        await reply_target.reply_document(document=output_pdf, caption="✅ Task Complete!")
        del user_data[user_id] # Clear memory

    except Exception as e:
        await reply_target.reply_text(f"⚠️ Error: {str(e)}")

async def process_done(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not await is_subscribed(context.application, user_id):
        pending_done.add(user_id)
        return await update.message.reply_text(
            f"🚫 Join {CHANNEL_ID} to use this bot!\n"
            "Tap <b>🔄 Try Again</b> after joining to continue!",
            parse_mode="HTML",
            reply_markup=await _build_forcesub_markup(),
        )
    await _execute_merge_for_user(user_id, update.message)

async def try_again_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query is None:
        return
    user_id = query.from_user.id
    if not await is_subscribed(context.application, user_id):
        await query.answer("❌ You haven't joined the channel yet! Please join and tap Try Again.", show_alert=True)
        return

    saved = pending_files.pop(user_id, [])
    run_done = user_id in pending_done
    pending_done.discard(user_id)

    if not saved and not run_done:
        await query.answer("✅ Verified! You can now send photos or PDFs.")
        try:
            await query.message.edit_text("✅ Membership verified! Send photos or PDFs to begin.")
        except TelegramError:
            pass
        return

    await query.answer("✅ Verified! Loading your saved files...")
    user_data.setdefault(user_id, [])
    for item in saved:
        f = await context.bot.get_file(item["file_id"])
        fb = await f.download_as_bytearray()
        user_data[user_id].append({"type": item["type"], "content": bytes(fb)})

    try:
        await query.message.edit_text(
            f"✅ Verified! Loaded {len(saved)} saved item(s). Total items: {len(user_data[user_id])}."
        )
    except TelegramError:
        pass

    if run_done:
        await _execute_merge_for_user(user_id, query.message)
    else:
        await query.message.reply_text(
            f"📥 Added! Total items: {len(user_data[user_id])}. Send more or /done."
        )

async def clear_files(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    user_data.pop(user_id, None)
    pending_files.pop(user_id, None)
    pending_done.discard(user_id)
    await update.message.reply_text("🗑 Cleared!")


async def run_webhook_server(app) -> None:
    """Run the bot behind an aiohttp webhook + /health HTTP server."""

    async def health(_request: web.Request) -> web.Response:
        return web.Response(text="ok")

    async def telegram_webhook(request: web.Request) -> web.Response:
        if WEBHOOK_SECRET:
            header = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
            if not hmac.compare_digest(header, WEBHOOK_SECRET):
                return web.Response(status=403, text="forbidden")
        try:
            payload = await request.json()
        except Exception:
            return web.Response(status=400, text="bad json")
        update = Update.de_json(payload, app.bot)
        if update is not None:
            await app.update_queue.put(update)
        return web.Response(text="ok")

    web_app = web.Application()
    web_app.router.add_get("/", health)
    web_app.router.add_get("/health", health)
    web_app.router.add_post(WEBHOOK_PATH, telegram_webhook)

    runner = web.AppRunner(web_app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except (NotImplementedError, RuntimeError):
            pass

    target_url = f"{WEBHOOK_URL}{WEBHOOK_PATH}"
    try:
        async with app:
            await app.start()
            await site.start()
            await app.bot.set_webhook(
                url=target_url,
                allowed_updates=Update.ALL_TYPES,
                secret_token=WEBHOOK_SECRET or None,
                drop_pending_updates=False,
            )
            print(f"Webhook listening on 0.0.0.0:{PORT} ({target_url})")
            await stop_event.wait()
            await app.stop()
    finally:
        await runner.cleanup()


def main() -> None:
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable is required.")

    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("ping", ping))
    app.add_handler(CommandHandler("done", process_done))
    app.add_handler(CommandHandler("clear", clear_files))
    app.add_handler(CallbackQueryHandler(try_again_callback, pattern=r"^try_again$"))
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.PDF, collect_files))

    if WEBHOOK_URL:
        asyncio.run(run_webhook_server(app))
    else:
        app.run_polling()


if __name__ == '__main__':
    main()