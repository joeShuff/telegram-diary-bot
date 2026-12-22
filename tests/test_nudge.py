import asyncio
import json
from datetime import date, datetime
from types import SimpleNamespace

import pytest

import config
import drafts
import nudge
import plugin_core
import processes
import user_config
from plugins import journiv_api

USER = 42
DAY = "2026-01-31"


class FakeMessage:
    def __init__(self):
        self.chat = SimpleNamespace(id=USER)
        self.replies = []

    async def reply_text(self, text, **kwargs):
        self.replies.append(text)


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **kwargs):
        self.sent.append((text, kwargs))
        return FakeMessage()


class FakePlugin:
    def __init__(self):
        self.entries = []
        self.fail = False

    def get_id(self):
        return "fake"

    async def on_entry(self, message, transcription_path, voice_note_path, diary_entry, entry_date=None):
        if self.fail:
            raise RuntimeError("down")
        self.entries.append((diary_entry, entry_date))


@pytest.fixture
def env(monkeypatch):
    published = []

    async def publish(name, payload, retain=False):
        published.append((name, payload))

    plugin = FakePlugin()
    monkeypatch.setattr(config, "NUDGE_USER_ID", USER)
    monkeypatch.setattr(nudge, "_publish", publish)
    monkeypatch.setattr(plugin_core, "plugins", [plugin])
    user_config.save_user_config(USER, user_config.UserConfig(ai_enabled=False, reminder_time=None))
    drafts.take(USER)
    return SimpleNamespace(bot=FakeBot(), plugin=plugin, published=published)


def mqtt(env, topic, **payload):
    asyncio.run(nudge._handle_mqtt(env.bot, f"diary/{topic}", json.dumps(payload).encode()))


def test_draft_is_sent_silently_and_saved_as_shown(env):
    mqtt(env, "prompt", date=DAY, facts=["Dinner: curry", "It rained"])
    text, kwargs = env.bot.sent[0]
    assert "Dinner: curry\nIt rained" in text and kwargs["disable_notification"]

    mqtt(env, "command", action="save", date=DAY)
    mqtt(env, "command", action="save", date=DAY)  # double tap
    assert env.plugin.entries == [("Dinner: curry\nIt rained", date(2026, 1, 31))]
    assert env.published == [("draft", {"date": DAY, "text": "Dinner: curry\nIt rained"}),
                             ("status", {"date": DAY, "status": "saved"})]


def test_failed_save_keeps_the_draft_and_keeps_nudging(env):
    mqtt(env, "prompt", date=DAY, facts=["Dinner: curry"])
    env.plugin.fail = True
    mqtt(env, "command", action="save", date=DAY)
    assert drafts.load(USER).day == DAY
    assert all(name != "status" for name, _ in env.published)


def test_reply_is_combined_with_the_draft(env):
    mqtt(env, "prompt", date=DAY, facts=["Dinner: curry"])
    mqtt(env, "command", action="reply", date=DAY, text="Teddy said moon!")
    assert env.plugin.entries == [("Teddy said moon!\n\nDinner: curry", date(2026, 1, 31))]


def test_ai_gets_the_facts_and_a_failure_keeps_the_words(env, monkeypatch):
    user_config.save_user_config(USER, user_config.UserConfig(ai_enabled=True, reminder_time=None))
    prompts = []

    def fail(raw_text, user_id):
        prompts.append(raw_text)
        raise RuntimeError("no quota")

    monkeypatch.setattr(processes, "generate_diary_entry", fail)
    draft = drafts.Draft(DAY, "Curry night.", ["Dinner: curry"])
    asyncio.run(processes.text_to_diary(FakeMessage(), "Good day", draft))
    assert "Good day" in prompts[0] and "Dinner: curry" in prompts[0]
    assert env.plugin.entries[0][0] == "Good day\n\nCurry night."


def test_skip(env):
    mqtt(env, "prompt", date=DAY, facts=["Dinner: curry"])
    mqtt(env, "command", action="skip", date=DAY)
    assert drafts.load(USER) is None
    assert env.published[-1] == ("status", {"date": DAY, "status": "skipped"})


@pytest.mark.parametrize("now, used", [
    (datetime(2026, 1, 31, 22), True),
    (datetime(2026, 2, 1, 9), True),
    (datetime(2026, 2, 1, 13), False),
    (datetime(2026, 2, 2, 9), False),
])
def test_messages_join_the_draft_until_noon_the_next_day(env, now, used):
    drafts.save(USER, drafts.Draft(DAY, "text", []))
    assert (drafts.take_current(USER, now) is not None) == used


def test_catch_up_entry_is_filed_on_its_own_day(monkeypatch):
    from aiohttp import web
    received = {}

    async def entries(request):
        received.update(await request.json())
        return web.json_response({"id": "1", "journal_id": "j"})

    async def go():
        app = web.Application()
        app.router.add_post("/api/v1/entries/", entries)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        await journiv_api.upload_journiv_entry(f"http://127.0.0.1:{port}", "t", "j", "hi", entry_date=date(2026, 1, 31))
        await runner.cleanup()

    asyncio.run(go())
    assert received["entry_date"] == DAY
    assert received["title"] == "Saturday 31st January"
