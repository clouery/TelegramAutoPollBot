"""Tests for scheduler.AutoPoller — due check, once-per-day, failure retry."""
from __future__ import annotations

import asyncio
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from config import load_config
from scheduler import AutoPoller
from storage import PollState, VoteStore

UTC = ZoneInfo("UTC")
BASE = {"BOT_TOKEN": "123:abc", "CHAT_ID": "-1001234567890", "POLL_TIMEZONE": "UTC"}


class FakeBot:
    def __init__(self, *, fail_send: bool = False) -> None:
        self.sent: list[dict] = []
        self.edits: list[dict] = []
        self.fail_send = fail_send

    async def send_message(self, **kwargs):
        if self.fail_send:
            raise RuntimeError("telegram down")
        self.sent.append(kwargs)
        return SimpleNamespace(message_id=101)

    async def edit_message_text(self, text, **kwargs):
        self.edits.append({"text": text, **kwargs})


def _make(tmp_path, *, poll_time="09:00", now, fail_send=False):
    cfg = load_config({**BASE, "POLL_TIME": poll_time, "POLL_QUESTION": "Training on {date}?"})
    store = VoteStore(tmp_path / "vote_store.json")
    store.load()
    state = PollState(tmp_path / "poll_state.json")
    state.load()
    bot = FakeBot(fail_send=fail_send)
    poller = AutoPoller(cfg, store, state, now_fn=lambda tz: now)
    context = SimpleNamespace(bot=bot)
    return poller, context, bot, store, state


def test_sends_once_when_due(tmp_path):
    now = datetime(2026, 1, 6, 9, 0, tzinfo=UTC)  # Tuesday 09:00
    poller, ctx, bot, store, state = _make(tmp_path, now=now)

    asyncio.run(poller.tick(ctx))

    assert len(bot.sent) == 1
    assert "2026-01-06" in bot.sent[0]["text"]  # today, not next week
    assert len(bot.edits) == 1
    assert store.question(-1001234567890, 101) == "Training on 2026-01-06?"
    assert state.last_sent_date() == "2026-01-06"

    # A second tick the same day must not send again.
    asyncio.run(poller.tick(ctx))
    assert len(bot.sent) == 1


def test_does_nothing_before_time_or_on_wrong_day(tmp_path):
    for now in (
        datetime(2026, 1, 6, 8, 59, tzinfo=UTC),  # Tuesday too early
        datetime(2026, 1, 5, 9, 0, tzinfo=UTC),  # Monday
    ):
        poller, ctx, bot, _, state = _make(tmp_path, now=now)
        asyncio.run(poller.tick(ctx))
        assert bot.sent == []
        assert state.last_sent_date() is None


def test_failure_is_not_marked_and_retries(tmp_path):
    now = datetime(2026, 1, 6, 9, 1, tzinfo=UTC)
    poller, ctx, bot, _, state = _make(tmp_path, now=now, fail_send=True)
    asyncio.run(poller.tick(ctx))
    assert state.last_sent_date() is None

    bot.fail_send = False
    asyncio.run(poller.tick(ctx))
    assert len(bot.sent) == 1
    assert state.last_sent_date() == "2026-01-06"


def test_catches_up_after_cold_start_within_grace(tmp_path):
    now = datetime(2026, 1, 6, 13, 0, tzinfo=UTC)  # 4h late, within 6h grace
    poller, ctx, bot, _, state = _make(tmp_path, now=now)
    asyncio.run(poller.tick(ctx))
    assert len(bot.sent) == 1
    assert state.last_sent_date() == "2026-01-06"


def test_poll_time_none_disables_auto_send(tmp_path):
    cfg = load_config(BASE)
    store = VoteStore(tmp_path / "vote_store.json")
    store.load()
    state = PollState(tmp_path / "poll_state.json")
    state.load()
    bot = FakeBot()
    poller = AutoPoller(
        cfg, store, state, now_fn=lambda tz: datetime(2026, 1, 6, 9, 0, tzinfo=UTC)
    )
    asyncio.run(poller.tick(SimpleNamespace(bot=bot)))
    assert bot.sent == []
