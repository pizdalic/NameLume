"""One user-initiated Bot API lookup; never imply that a non-result is free.

See https://core.telegram.org/bots/api#getchat and #chatfullinfo.
The process hosts one bot. Throttles are shared by all callbacks on its event loop.
No scraping, page previews, user sessions, registration tests or external fallbacks.
"""

import asyncio
import time
from collections import OrderedDict
from typing import Protocol, Any

from validator import valid_username


class ChatLookup(Protocol):
    async def get_chat(self, chat_id: str) -> Any: ...


def _name(raw: str) -> str:
    name = raw.strip()
    if not valid_username(name):
        raise ValueError("Invalid username")
    return name.removeprefix("@").lower()


def telegram_url(name: str) -> str:
    return "https://t.me/" + _name(name)


def fragment_url(name: str) -> str:
    return "https://fragment.com/username/" + _name(name)


_LABELS = {
    "channel": ("Занят каналом", "Used by a channel"),
    "supergroup": ("Занят супергруппой", "Used by a supergroup"),
    "unknown": ("Не удалось определить", "Unknown"),
    "wait": ("Лимит проверок. Попробуй позже", "Rate limited. Try later"),
    "invalid": ("Неверный формат", "Invalid format"),
}


class Availability:
    """One event loop, no queue, no immediate retry, positive results cached 30 s."""

    def __init__(self, *, clock=time.monotonic, timeout: float = 5.0):
        self.clock = clock
        self.timeout = timeout
        self.blocked_until = 0.0
        self.users: OrderedDict[int, float] = OrderedDict()
        self.cache: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self.busy = False

    async def __call__(
        self, bot: ChatLookup, username: str, user_id: int, lang: str = "ru"
    ) -> str:
        def label(key: str) -> str:
            return _LABELS[key][0 if lang.startswith("ru") else 1]

        try:
            name = _name(username)
        except ValueError:
            return label("invalid")

        now = self.clock()
        cached = self.cache.get(name)
        if cached and now < cached[0]:
            return label(cached[1])

        # No await before reserving this slot, even if callbacks arrive in a burst.
        if self.busy or now < self.blocked_until or now < self.users.get(user_id, 0):
            return label("wait")
        self.blocked_until = now + 1
        self.users[user_id] = now + 5
        self.users.move_to_end(user_id)
        if len(self.users) > 1024:
            self.users.popitem(last=False)
        self.busy = True
        try:
            chat = await asyncio.wait_for(
                bot.get_chat(chat_id="@" + name), timeout=self.timeout
            )
        except Exception as exc:
            # Aiogram TelegramRetryAfter; do not log exceptions or expose bot tokens.
            delay = getattr(exc, "retry_after", 0)
            if isinstance(delay, (int, float)) and delay > 0:
                self.blocked_until = max(self.blocked_until, self.clock() + delay)
                return label("wait")
            return label("unknown")
        finally:
            self.busy = False

        names = [getattr(chat, "username", None)]
        names.extend(getattr(chat, "active_usernames", None) or ())
        if chat.type not in ("channel", "supergroup") or not any(
            isinstance(n, str) and n.lower() == name for n in names
        ):
            return label("unknown")
        self.cache[name] = self.clock() + 30, chat.type
        self.cache.move_to_end(name)
        if len(self.cache) > 256:
            self.cache.popitem(last=False)
        return label(chat.type)


check_availability = Availability()

