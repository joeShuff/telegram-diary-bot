import os
from typing import Optional

from telegram import Message

import nudge
import plugin_core
import user_config
from const import TRANSCRIPTION_DIR
from diary_writer import generate_diary_entry
from drafts import Draft
from paths import get_transcription_filename
from transcribe import transcribe_voice


def save_transcription(user_id: int, text: str) -> str:
    path = os.path.join(TRANSCRIPTION_DIR, str(user_id), get_transcription_filename())
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


async def audio_file_to_diary(telegram_message: Message, filepath: str, draft: Optional[Draft] = None):
    await telegram_message.reply_text("Transcribing...")
    text = transcribe_voice(filepath)

    transcription_path = save_transcription(telegram_message.chat.id, text)

    # Send the transcription text file
    await telegram_message.reply_document(document=open(transcription_path, "rb"),
                                          filename=os.path.basename(transcription_path),
                                          caption="📝 Here's your transcription")

    await transcribed_file_to_diary(telegram_message, audio_path=filepath, transcription_path=transcription_path,
                                    draft=draft)


async def text_to_diary(telegram_message: Message, text: str, draft: Optional[Draft] = None):
    transcription_path = save_transcription(telegram_message.chat.id, text)
    await transcribed_file_to_diary(telegram_message, audio_path=None, transcription_path=transcription_path,
                                    draft=draft)


async def transcribed_file_to_diary(telegram_message: Message, audio_path: Optional[str],
                                    transcription_path: str, draft: Optional[Draft] = None):
    """Turn a transcription into an entry. A draft, if given, adds what is already known about that day."""
    with open(transcription_path, "r", encoding="utf-8") as f:
        transcribed_text = f.read()
    user_id = telegram_message.chat.id

    config = user_config.load_user_config(user_id)

    diary = f"{transcribed_text}\n\n{draft.text}" if draft and draft.text else transcribed_text

    if config is None or config.ai_enabled:
        await telegram_message.reply_text("Using AI to stylise diary entry...")
        raw_text = transcribed_text
        if draft and draft.facts:
            raw_text += "\n\nOther facts about my day (calendar items are plans, what I said above wins):\n"
            raw_text += "\n".join(f"- {fact}" for fact in draft.facts)
        try:
            diary = generate_diary_entry(raw_text, user_id)
        except Exception as e:
            print(f"AI styling failed: {e!r}")
            await telegram_message.reply_text("The AI step failed, so I'm saving your words as they are.")

    saved = await plugin_core.run_plugins(source_message=telegram_message,
                                          voice_note_path=audio_path,
                                          transcription_path=transcription_path,
                                          diary_entry=diary,
                                          entry_date=draft.date if draft else None)
    await nudge.finish(telegram_message, draft, saved)
