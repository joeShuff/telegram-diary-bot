import datetime
import os

import drafts
from telegram import Update
from telegram.ext import ContextTypes

from const import AUDIO_DIR
from diary_writer import set_user_style, get_user_style
from processes import audio_file_to_diary, text_to_diary
from scheduler import save_reminder, schedule_reminders


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Hey! Send me a voice note or a message when you're ready.")


async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    voice = update.message.voice
    file = await context.bot.get_file(voice.file_id)

    user_id = update.effective_user.id

    now = datetime.datetime.now()
    timestamp = int(now.timestamp())
    formatted_date = now.strftime("%d_%m_%Y_%H_%M")

    audio_filename = f"{formatted_date}_{timestamp}.ogg"

    path = os.path.join(AUDIO_DIR, str(user_id), audio_filename)
    os.makedirs(os.path.dirname(path), exist_ok=True)

    await file.download_to_drive(path)

    draft = drafts.take_current(user_id)
    try:
        await audio_file_to_diary(update.message, path, draft)
    except Exception:
        # Transcription can fail, and the draft shouldn't go with it
        if draft:
            drafts.save(user_id, draft)
        raise


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await text_to_diary(update.message, update.message.text, drafts.take_current(update.effective_user.id))


async def setstyle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text(
            "Please include your diary style sample.\nUsage:\n`/setstyle <your sample diary entry>`",
            parse_mode="Markdown"
        )
        return

    user_id = update.effective_user.id
    style_text = " ".join(context.args)
    set_user_style(user_id, style_text)
    await update.message.reply_text("✅ Your diary style has been saved!")


def is_valid_time_format(time_str: str):
    try:
        hour, minute = map(int, time_str.split(":"))
        return 0 <= hour < 24 and 0 <= minute < 60
    except:
        return False


async def setreminder(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("⏰ Usage: /setreminder HH:MM (24-hour format), or /setreminder off")
        return

    time_str = context.args[0]
    turn_off = time_str.lower() == "off"
    if not turn_off and not is_valid_time_format(time_str):
        await update.message.reply_text("❌ Invalid time format. Use HH:MM in 24-hour format.")
        return

    user_id = update.effective_user.id
    save_reminder(user_id, None if turn_off else time_str)

    # Reschedule this user's job
    schedule_reminders(context.bot_data["scheduler"], context.bot)

    if turn_off:
        await update.message.reply_text("✅ Your daily reminder is off.")
    else:
        await update.message.reply_text(f"✅ Your daily reminder is set for {time_str}.")


async def getstyle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    style = get_user_style(user_id)

    await update.message.reply_text(f"{style}")
