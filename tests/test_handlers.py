"""Tests for /test handler — private-chat targeting and authorization."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from config import load_config
from handlers import make_test_poll
from storage import VoteStore

BASE = {
    "BOT_TOKEN": "123:abc",
    "CHAT_ID": "-1001234567890",
    "POLL_TIMEZONE": "UTC",
    "POLL_QUESTION": "Training on {date}?",
}


class FakeBot:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.edits: list[dict] = []

    async def send_message(self, **kwargs):
        self.sent.append(kwargs)
        return SimpleNamespace(message_id=101)

    async def edit_message_text(self, text, **kwargs):
        self.edits.append({"text": text, **kwargs})


class FakeMessage:
    def __init__(self) -> None:
        self.replies: list[str] = []

    async def reply_text(self, text, **kwargs):
        self.replies.append(text)


def _make(tmp_path, *, owners="", chat_type="private", user_id=7):
    cfg = load_config({**BASE, "BOT_OWNER_IDS": owners})
    store = VoteStore(tmp_path / "vote_store.json")
    store.load()
    handler = make_test_poll(cfg, store)
    bot = FakeBot()
    message = FakeMessage()
    update = SimpleNamespace(
        effective_user=SimpleNamespace(id=user_id, full_name="Owner", username="owner"),
        effective_chat=SimpleNamespace(id=777, type=chat_type, title=None),
        message=message,
    )
    context = SimpleNamespace(bot=bot)
    return handler, update, context, bot, store, message


def test_test_sends_poll_to_current_private_chat(tmp_path):
    handler, update, ctx, bot, store, message = _make(tmp_path)
    asyncio.run(handler(update, ctx))

    assert len(bot.sent) == 1
    assert bot.sent[0]["chat_id"] == 777  # DM chat, not the channel
    assert bot.sent[0]["chat_id"] != -1001234567890
    assert len(bot.edits) == 1
    question = store.question(777, 101)
    assert question is not None and question.startswith("Training on ")
    assert any("not to the channel" in r for r in message.replies)


def test_test_does_not_touch_channel_store(tmp_path):
    handler, update, ctx, bot, store, _ = _make(tmp_path)
    asyncio.run(handler(update, ctx))
    assert store.question(-1001234567890, 101) is None


def test_test_rejects_unauthorized_user(tmp_path):
    handler, update, ctx, bot, store, message = _make(tmp_path, owners="99", user_id=7)
    asyncio.run(handler(update, ctx))
    assert bot.sent == []
    assert any("not authorized" in r for r in message.replies)


def test_test_allows_authorized_owner(tmp_path):
    handler, update, ctx, bot, _, _ = _make(tmp_path, owners="7", user_id=7)
    asyncio.run(handler(update, ctx))
    assert len(bot.sent) == 1


def test_test_rejects_group_or_channel(tmp_path):
    handler, update, ctx, bot, _, message = _make(tmp_path, chat_type="supergroup")
    asyncio.run(handler(update, ctx))
    assert bot.sent == []
    assert any("private chat" in r for r in message.replies)
