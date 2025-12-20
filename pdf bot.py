import io
import img2pdf
from PyPDF2 import PdfMerger
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes
from telegram.error import BadRequest

# --- CONFIGURATION ---
TOKEN = "8587504868:AAGBniaXyp6IG833j0qIpLX-TZD-maRTP-s"
CHANNEL_ID = "@Snorlax08"
CHANNEL_LINK = "https://t.me/Snorlax08"

# Storage for user files
user_data = {} # Stores list of bytes (images or PDFs)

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

async def collect_files(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not await is_subscribed(context.application, user_id):
        keyboard = [[InlineKeyboardButton("📢 Join Channel", url=CHANNEL_LINK)]]
        return await update.message.reply_text("🚫 Join @Snorlax08 to use this bot!", reply_markup=InlineKeyboardMarkup(keyboard))

    if user_id not in user_data:
        user_data[user_id] = []

    # Check if user sent a Photo or a Document (PDF)
    if update.message.photo:
        file = await update.message.photo[-1].get_file()
        ext = "photo"
    else:
        file = await update.message.document.get_file()
        ext = "pdf"

    file_bytes = await file.download_as_bytearray()
    user_data[user_id].append({"type": ext, "content": bytes(file_bytes)})
    
    await update.message.reply_text(f"📥 Added! Total items: {len(user_data[user_id])}. Send more or /done.")

async def process_done(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in user_data or not user_data[user_id]:
        return await update.message.reply_text("❌ No files sent!")

    await update.message.reply_text("⚙️ Processing your request...")
    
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
        await update.message.reply_document(document=output_pdf, caption="✅ Task Complete!")
        del user_data[user_id] # Clear memory

    except Exception as e:
        await update.message.reply_text(f"⚠️ Error: {str(e)}")

if __name__ == '__main__':
    app = ApplicationBuilder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("done", process_done))
    app.add_handler(CommandHandler("clear", lambda u, c: user_data.pop(u.effective_user.id, None) or u.message.reply_text("🗑 Cleared!")))
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.PDF, collect_files))
    app.run_polling()