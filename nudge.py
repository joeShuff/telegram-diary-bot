"""
Evening drafts, driven by Home Assistant over MQTT.

Home Assistant decides when to nudge and sends what it knows about the day. The bot turns that into a draft entry,
and tells Home Assistant once an entry is saved so that it stops nudging.

Topics, under MQTT_TOPIC (default "diary"):
    <topic>/prompt   HA -> bot  {"date": "2026-01-31", "facts": ["...", "..."]}
    <topic>/command  HA -> bot  {"action": "save" | "reply" | "skip", "date": "2026-01-31", "text": "..."}
    <topic>/draft    bot -> HA  {"date": "2026-01-31", "text": "..."} (retained)
    <topic>/status   bot -> HA  {"date": "2026-01-31", "status": "saved" | "skipped"}
"""
import asyncio
import json
from datetime import date
from typing import Optional

import aiomqtt
from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup, Message, Update
from telegram.ext import Application, CallbackQueryHandler, ContextTypes

import config
import drafts
import plugin_core
import processes
import user_config
from diary_writer import generate_draft

RECONNECT_SECONDS = 10

_client: Optional[aiomqtt.Client] = None


def is_enabled() -> bool:
    return bool(config.MQTT_HOST and config.NUDGE_USER_ID)


def register(application: Application):
    application.add_handler(CallbackQueryHandler(handle_button, pattern="^draft_(save|skip)\\|"))


async def run(bot: Bot):
    """Stay connected to MQTT for as long as the bot runs."""
    global _client
    while True:
        try:
            async with aiomqtt.Client(
                    hostname=config.MQTT_HOST,
                    port=config.MQTT_PORT,
                    username=config.MQTT_USERNAME,
                    password=config.MQTT_PASSWORD,
            ) as client:
                await client.subscribe(f"{config.MQTT_TOPIC}/prompt", qos=1)
                await client.subscribe(f"{config.MQTT_TOPIC}/command", qos=1)
                _client = client
                print("[Nudge] Connected to MQTT")
                async for message in client.messages:
                    try:
                        await _handle_mqtt(bot, str(message.topic), message.payload)
                    except Exception as e:
                        print(f"[Nudge] Failed to handle {message.topic}: {e!r}")
        except aiomqtt.MqttError as e:
            print(f"[Nudge] MQTT connection lost, retrying in {RECONNECT_SECONDS}s: {e}")
        finally:
            _client = None
        await asyncio.sleep(RECONNECT_SECONDS)


async def _handle_mqtt(bot: Bot, topic: str, payload: bytes):
    data = json.loads(payload)
    user_id = config.NUDGE_USER_ID
    day = date.fromisoformat(data["date"]).isoformat()

    if topic.endswith("/prompt"):
        await create_draft(bot, user_id, day, [str(fact) for fact in data.get("facts", [])])
        return

    action = data["action"]
    if action == "save":
        await save_draft(bot, user_id, day)
    elif action == "reply" and data.get("text", "").strip():
        # The plugins answer a Telegram message, so post the phone's reply into the chat first.
        message = await bot.send_message(user_id, f"💬 {data['text']}", disable_notification=True)
        await processes.text_to_diary(message, data["text"], drafts.take(user_id, day))
    elif action == "skip":
        await skip_draft(user_id, day)


async def create_draft(bot: Bot, user_id: int, day: str, facts: list[str]):
    settings = user_config.load_user_config(user_id)
    text = "\n".join(facts)
    if facts and (settings is None or settings.ai_enabled):
        try:
            text = await asyncio.to_thread(generate_draft, facts, user_id)
        except Exception as e:
            print(f"[Nudge] AI draft failed, using the plain facts: {e!r}")

    drafts.save(user_id, drafts.Draft(day=day, text=text, facts=facts))
    await _publish("draft", {"date": day, "text": text}, retain=True)

    buttons = [InlineKeyboardButton("🙈 Not today", callback_data=f"draft_skip|{day}")]
    if text:
        buttons.insert(0, InlineKeyboardButton("✅ Save it", callback_data=f"draft_save|{day}"))
    # Silent: Home Assistant does the buzzing, and knows when to stop.
    await bot.send_message(
        user_id,
        f"📝 {text or 'How was today?'}\n\nReply with a line or a voice note to make it yours.",
        reply_markup=InlineKeyboardMarkup([buttons]),
        disable_notification=True,
    )


async def save_draft(bot: Bot, user_id: int, day: str) -> bool:
    """Save the draft exactly as the user saw it."""
    draft = drafts.take(user_id, day)
    if draft is None or not draft.text:
        return False
    message = await bot.send_message(user_id, "Saving your entry...", disable_notification=True)
    saved = await plugin_core.run_plugins(source_message=message, transcription_path=None, voice_note_path=None,
                                          diary_entry=draft.text, entry_date=draft.date)
    await finish(message, draft, saved)
    return True


async def skip_draft(user_id: int, day: str):
    drafts.take(user_id, day)
    await publish_status(user_id, day, "skipped")


async def finish(message: Message, draft: Optional[drafts.Draft], saved: bool):
    """Tell Home Assistant the day is done, or put the draft back if saving failed."""
    user_id = message.chat.id
    if saved:
        await publish_status(user_id, draft.day if draft else date.today().isoformat(), "saved")
    elif draft:
        drafts.save(user_id, draft)
        await message.reply_text("⚠️ That didn't save. Your draft is still here, so you can try again.")


async def publish_status(user_id: int, day: str, status: str):
    if user_id == config.NUDGE_USER_ID:
        await _publish("status", {"date": day, "status": status})


async def _publish(name: str, payload: dict, retain: bool = False):
    if _client is None:
        return
    try:
        await _client.publish(f"{config.MQTT_TOPIC}/{name}", json.dumps(payload), qos=1, retain=retain)
    except aiomqtt.MqttError as e:
        print(f"[Nudge] Could not publish {name}: {e}")


async def handle_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    action, day = query.data.split("|", 1)
    user_id = query.from_user.id

    if action == "draft_skip":
        await skip_draft(user_id, day)
        await query.edit_message_text("🙈 No entry for that day. See you tomorrow.")
    elif await save_draft(context.bot, user_id, day):
        await query.edit_message_reply_markup(None)
    else:
        await query.edit_message_text("This draft has already been used or replaced.")
