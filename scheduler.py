"""Automatic weekly poll posting.

The Render free instance is kept awake by the external cron ping. A repeating
in-process job checks every minute and posts the poll once the configured
weekday/time is reached. Because the check is time-based (not a one-shot
timer), it also catches up after a restart, redeploy, or cold start within
``CATCHUP_GRACE``.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from telegram.ext import ContextTypes

from config import Config
from handlers import post_poll
from poll import is_poll_due
from storage import PollState, VoteStore

logger = logging.getLogger(__name__)

CHECK_INTERVAL_SECONDS = 60
CATCHUP_GRACE = timedelta(hours=6)


class AutoPoller:
    """Sends the scheduled poll at most once per scheduled day."""

    def __init__(
        self,
        cfg: Config,
        store: VoteStore,
        state: PollState,
        *,
        now_fn: Optional[Callable[[ZoneInfo], datetime]] = None,
        grace: timedelta = CATCHUP_GRACE,
    ) -> None:
        self._cfg = cfg
        self._store = store
        self._state = state
        self._now_fn = now_fn or (lambda tz: datetime.now(tz))
        self._grace = grace
        self._sending = False

    async def tick(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Job callback: send the poll if it is due and not yet sent today."""
        cfg = self._cfg
        if cfg.poll_time is None or self._sending:
            return

        now = self._now_fn(cfg.timezone)
        local = now.astimezone(cfg.timezone) if now.tzinfo else now.replace(
            tzinfo=cfg.timezone
        )
        if not is_poll_due(
            now,
            cfg.timezone,
            cfg.poll_day,
            cfg.poll_time,
            self._state.last_sent_date(),
            grace=self._grace,
        ):
            return

        self._sending = True
        try:
            message_id = await post_poll(
                cfg, self._store, context.bot, include_today=True, now=now
            )
        except Exception:  # noqa: BLE001 - keep the bot alive, retry next check
            logger.error(
                "Auto poll failed; will retry on the next check.", exc_info=True
            )
            return
        finally:
            self._sending = False

        today = local.date().isoformat()
        self._state.mark_sent(today)
        logger.info("Auto poll sent (message_id=%s) for %s", message_id, today)


__all__ = ["AutoPoller", "CATCHUP_GRACE", "CHECK_INTERVAL_SECONDS"]
