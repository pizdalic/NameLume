"""Offline: no bot tokens, API calls or external network access."""
import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from availability import Availability, fragment_url, telegram_url


class TestAvailability(IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = 10.0
        self.check = Availability(clock=lambda: self.now)
        self.bot = SimpleNamespace(get_chat=AsyncMock())

    def test_links(self):
        self.assertEqual(fragment_url(" @SnOwY "), "https://fragment.com/username/snowy")
        self.assertEqual(telegram_url("@Ab27"), "https://t.me/ab27")
        for bad in ["@@snowy", "../snowy", "https://a.com", "abc", "aa_B_", "ⓐbcd",
                    "snowy?a", "a" * 33, "snowy#tag", "King", "snow y"]:
            with self.assertRaises(ValueError):
                fragment_url(bad)

    async def test_invalid_is_local(self):
        result = await self.check(self.bot, "@snowy/abc", 11, "en")
        self.assertEqual(result, "Invalid format")
        self.bot.get_chat.assert_not_awaited()

    async def test_active_alias_and_cache(self):
        self.bot.get_chat.return_value = SimpleNamespace(
            type="channel", username="primary", active_usernames=["Snowy", "primary"]
        )
        self.assertEqual(await self.check(self.bot, "@SNOWY", 1), "Занят каналом")
        self.assertEqual(await self.check(self.bot, "snowy", 2, "en"), "Used by a channel")
        self.bot.get_chat.assert_awaited_once_with(chat_id="@snowy")
        self.now += 31
        self.bot.get_chat.return_value = SimpleNamespace(type="supergroup", username="SNOWY")
        self.assertEqual(await self.check(self.bot, "snowy", 2), "Занят супергруппой")
        self.assertEqual(self.bot.get_chat.await_count, 2)

    async def test_never_infer_available(self):
        self.bot.get_chat.side_effect = [
            RuntimeError("chat not found"),
            SimpleNamespace(type="private", username="snowy"),
            SimpleNamespace(type="channel", username="not_snowy"),
            SimpleNamespace(type="supergroup", active_usernames=None),
        ]
        for _ in range(4):
            self.now += 6
            self.assertEqual(await self.check(self.bot, "snowy", 1, "en"), "Unknown")

    async def test_per_user_and_global_rate(self):
        self.bot.get_chat.side_effect = RuntimeError()
        await self.check(self.bot, "snowy", 1)
        await self.check(self.bot, "winter", 2)
        self.now += 1.1
        await self.check(self.bot, "summer", 1)
        self.assertEqual(self.bot.get_chat.await_count, 1)
        await self.check(self.bot, "summer", 2)
        self.assertEqual(self.bot.get_chat.await_count, 2)

    async def test_retry_after(self):
        error = RuntimeError()
        error.retry_after = 29
        self.bot.get_chat.side_effect = error
        await self.check(self.bot, "snowy", 1)
        self.now += 28
        await self.check(self.bot, "summer", 2)
        self.assertEqual(self.bot.get_chat.await_count, 1)
        self.now += 2
        await self.check(self.bot, "summer", 2)
        self.assertEqual(self.bot.get_chat.await_count, 2)

    async def test_timeout_and_cancellation(self):
        async def hold(**kwargs):
            await asyncio.Event().wait()

        self.bot.get_chat.side_effect = hold
        check = Availability(clock=lambda: self.now, timeout=0.01)
        self.assertEqual(await check(self.bot, "snowy", 1, "en"), "Unknown")
        self.assertFalse(check.busy)
        running = asyncio.create_task(self.check(self.bot, "snowy", 1))
        await asyncio.sleep(0)
        self.now += 10
        result = await self.check(self.bot, "summer", 2, "en")
        self.assertEqual(result, "Rate limited. Try later")
        running.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await running
        self.assertFalse(self.check.busy)

