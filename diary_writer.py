import os
from langchain.chat_models import init_chat_model

import config

STYLE_DIR = os.getcwd() + "/config/styles"


def _ask_model(prompt: str) -> str:
    model = init_chat_model(model=config.AI_MODEL, model_provider=config.AI_PROVIDER, temperature=config.AI_TEMPERATURE)
    return model.invoke(prompt).content


def generate_draft(facts: list[str], user_id: int) -> str:
    fact_list = "\n".join(f"- {fact}" for fact in facts)
    prompt = (
        f'You are drafting a short first-person diary entry for the user to approve. Instructions from the user about '
        f'how to write in their style:\n\n{get_user_style(user_id)}\n\n'
        f'Write two to four short sentences using ONLY the facts below. Leave out dull ones. Calendar items are plans, '
        f'so do not say how they went. Do not invent events, people or feelings. RESPOND ONLY WITH THE DRAFT.\n\n'
        f'{fact_list}'
    )
    return _ask_model(prompt)


def generate_diary_entry(raw_text: str, user_id: int) -> str:
    user_style = get_user_style(user_id)

    prompt = (
        f'You are a reflective diary-writing assistant. Instructions from the user about how to write a diary entry '
        f'in their style is:\n\n '
        f'{user_style}\n\n'
        f'Convert the following transcription into a diary entry that matches the tone and language and rules set out '
        f'by the user. RESPOND ONLY WITH THE STYLED DIARY ENTRY.\n\n '
        f'{raw_text}'
    )

    return _ask_model(prompt)


def set_user_style(user_id: int, style: str):
    os.makedirs(STYLE_DIR, exist_ok=True)
    path = os.path.join(STYLE_DIR, f"user_{user_id}_style.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(style)


def get_user_style(user_id: int) -> str:
    path = os.path.join(STYLE_DIR, f"user_{user_id}_style.txt")
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    return "The user has not set a style. Use a thoughtful and personal tone."
