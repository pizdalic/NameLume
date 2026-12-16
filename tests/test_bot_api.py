"""Offline aiogram integration: real router/serializer, fake transport.

Exercises only private-chat UX. It cannot verify Telegram's server-side behavior
or the layout in iOS or Android. No credentials or sockets are needed.
"""

import asyncio
import html
import json
import re
from types import SimpleNamespace
from unittest.mock import patch
from itertools import count

from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.types import Message

import ui
from availability import Availability
from bot import make_router
from storage import Store
from workers import Jobs

PERSON = dict(id=202, is_bot=False, first_name="Tester", language_code="ru")
ROBOT = dict(id=101, is_bot=True, first_name="NameLume", username="DemoBot")
CHAT = dict(id=PERSON["id"], type="private", first_name="Tester")
MENU_ID = 55
DATE = 1700000000


def validate_buttons(markup):
    rows = markup["inline_keyboard"]
    assert rows and sum(map(len, rows)) <= 100
    for row in rows:
        assert 1 <= len(row) <= 8
        for b in row:
            assert b["text"].strip()
            assert ("url" in b) != ("callback_data" in b)
            if "style" in b:
                assert b["style"] in ("success", "primary", "danger")
            if "callback_data" in b:
                assert 1 <= len(b["callback_data"].encode()) <= 64
            else:
                assert b["url"].startswith(("https://t.me/", "https://fragment.com/"))


class Offline(AiohttpSession):
    """Stop at aiogram's outbound serialization boundary, never send a request."""

    def __init__(self):
        super().__init__()
        self.calls = []
        self.pending = []
        self.buttons = {}
        self.menu = {
            "message_id": MENU_ID, "chat": CHAT, "date": DATE, "from": ROBOT,
            "photo": [dict(file_id="image", file_unique_id="photo", width=1200, height=630)],
        }

    async def create_session(self):
        raise AssertionError("This test must never access the network")

    async def make_request(self, bot, method, timeout=None):
        files = {}
        data = {
            k: self.prepare_value(v, bot=bot, files=files)
            for k, v in method.model_dump(warnings=False).items() if v is not None
        }
        api = method.__api_method__
        self.calls.append((api, data))
        if api in ("answerCallbackQuery", "deleteMessage", "sendChatAction"):
            return True
        if api == "getChat":
            return SimpleNamespace(type="channel", username="snOWy")
        if api not in ("sendPhoto", "editMessageMedia", "editMessageCaption",
                       "editMessageReplyMarkup", "sendMessage", "sendDocument"):
            self.pending.append(api)
            raise AssertionError(api)
        if api.startswith("edit"):
            assert int(data["message_id"]) == MENU_ID
        assert int(data["chat_id"]) == CHAT["id"]
        if "reply_markup" in data:
            markup = json.loads(data["reply_markup"])
            validate_buttons(markup)
            self.buttons = {b["callback_data"]: b
                            for row in markup["inline_keyboard"]
                            for b in row if "callback_data" in b}
            self.menu["reply_markup"] = markup
        media = json.loads(data.get("media") or "{}")
        caption = media.get("caption", data.get("caption", ""))
        if caption:
            assert len(html.unescape(re.sub(r"<[^>]*>", "", caption))) <= 1024
            self.menu["caption"] = caption
        return Message.model_validate(self.menu, context={"bot": bot})


def test_all_switches_on_wire():
    session = Offline()
    bot = Bot("101:offline", session=session)
    for lang in ("ru", "en"):
        for key in ui.TRI:
            f = {key: 0}
            for style, mark in ((None, ""), ("danger", "−"), ("success", "+"), (None, "")):
                button = ui.tri_button(f, key, ui.tr({"lang": lang}))
                wire = json.loads(session.prepare_value(button, bot=bot, files={}))
                if style is None:
                    assert "style" not in wire
                else:
                    assert wire["style"] == style
                assert wire["text"].startswith(mark)
                assert wire["callback_data"] == "tri:" + key
                ui.update_tri(f, key)


async def private_flow(styles, use="tri"):
    session = Offline()
    bot = Bot("101:offline", session=session)
    store = Store(":memory:")
    jobs = Jobs(store, workers=1)
    dp = Dispatcher()
    dp.include_router(make_router(store, jobs, set(), styles=styles))
    seq = count(100)

    async def route(*, text=None, click=None):
        index = next(seq)
        if text is not None:
            event = {"message": {"chat": CHAT, "from": PERSON, "message_id": index,
                                 "date": DATE, "text": text}}
        else:
            assert click in session.buttons, (click, list(session.buttons))
            event = {"callback_query": {"from": PERSON, "id": str(index),
                     "message": session.menu, "data": click, "chat_instance": "chat"}}
        await dp.feed_raw_update(bot, {"update_id": index, **event})
        assert not session.pending
        assert not store.errors(), store.errors()

    try:
        await route(text="/start")
        assert any(api == "sendPhoto" for api, _ in session.calls)
        assert "adm:home" not in session.buttons
        if use == "privacy":
            before = len(session.calls)
            await route(text="/admin")
            assert len(session.calls) == before
            group = {"id": -777, "type": "supergroup", "title": "Mock chat"}
            await dp.feed_raw_update(bot, {"update_id": next(seq), "message": {
                "message_id": 88, "date": DATE, "chat": group, "from": PERSON,
                "text": "/start"}})
            assert len(session.calls) == before
            for data, mid in (("adm:home", MENU_ID), ("filters", MENU_ID - 1)):
                fake = {"from": PERSON, "id": str(next(seq)), "chat_instance": "chat",
                        "message": {**session.menu, "message_id": mid}, "data": data}
                await dp.feed_raw_update(bot, {"update_id": next(seq), "callback_query": fake})
                assert session.calls[-1][0] == "answerCallbackQuery"
                assert session.calls[-1][1]["text"]
                assert "adm:home" not in session.buttons
                assert store.touch(PERSON["id"])["screen"] == "welcome"
            assert not store.errors()
            return
        if use == "lookup":
            await route(click="ask:check")
            await route(text="@sNoWy")
            assert "Не проверен" in session.menu["caption"]
            assert not any(api == "getChat" for api, _ in session.calls)
            await route(click="lookup")
            assert "Занят каналом" in session.menu["caption"]
            assert [d["chat_id"] for api, d in session.calls if api == "getChat"] == ["@snowy"]
            await route(click="fav")
            assert store.favorites(PERSON["id"]) == ["snowy"]
            await route(click="fav")
            assert not store.favorites(PERSON["id"])
            return
        assert session.buttons["filters"].get("style") == ("primary" if styles else None)
        await route(click="filters")
        assert session.buttons["run"].get("style") == ("success" if styles else None)
        assert session.buttons["reset"].get("style") == ("danger" if styles else None)
        if use == "search":
            for key in ("colors", "color:15", "filters", "length", "length:7",
                        "tri:digits", "tri:underscore", "words", "ask:words"):
                await route(click=key)
            await route(text="snowy")
            await route(click="run")
            state = store.touch(PERSON["id"])
            assert state["source"] == "search" and state["names"]
            assert all(len(n) == 7 and n.isalpha() and "snowy" in n and ui.color_index(n) == 15
                       for n in state["names"])
            await route(click="detail:0")
            assert "Black" in session.menu["caption"]
            assert not any(api == "getChat" for api, _ in session.calls)
            return
        for style in ["danger", "success", None]:
            await route(click="tri:digits")
            assert session.buttons["tri:digits"].get("style") == (style if styles else None)
        assert any(api == "editMessageMedia" for api, _ in session.calls)
        assert sum(api == "sendPhoto" for api, _ in session.calls) == 1
        assert sum(api == "answerCallbackQuery" for api, _ in session.calls) == 4
        if styles:
            await route(click="colors")
            assert len([b for b in session.buttons if b.startswith("color:")]) == 19
            for key in ("color:1", "color:2", "color:3", "color:4"):
                await route(click=key)
            assert sorted(store.touch(PERSON["id"])["filters"]["colors"]) == [1, 2, 3]
            assert session.calls[-1][0] == "answerCallbackQuery" and session.calls[-1][1]["text"]
            await route(click="color:1")
            assert sorted(store.touch(PERSON["id"])["filters"]["colors"]) == [2, 3]
    finally:
        await jobs.close()
        store.close()
        await session.close()


def test_private_flow_styled():
    asyncio.run(private_flow(True))


def test_private_flow_plain():
    asyncio.run(private_flow(False))

def test_explicit_alias_lookup_only():
    with patch("bot.check_availability", Availability()):
        asyncio.run(private_flow(True, use="lookup"))


def test_private_search_to_detail_via_subprocess():
    asyncio.run(private_flow(True, use="search"))


def test_non_admin_privacy_and_stale_callbacks():
    asyncio.run(private_flow(True, use="privacy"))

