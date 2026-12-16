"""SQLite, real worker subprocesses and mocked admin delivery; no Telegram account needed."""
import asyncio
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from admin import admin
import engine
from storage import Store
from workers import Jobs


@pytest.fixture
def db():
    with closing(Store(":memory:")) as s:
        yield s


def test_persistence_restart_and_online_backup(tmp_path):
    path = tmp_path / "nested" / "db.sqlite"
    backup = tmp_path / "snapshot.sqlite"
    cmd = [sys.executable, "-B", str(Path(__file__).parents[1] / "backup.py"),
           "--source", str(path), str(backup)]
    with closing(Store(path)) as s:
        assert s.c.execute("pragma journal_mode").fetchone()[0] == "wal"
        assert s.c.execute("pragma user_version").fetchone()[0] == 1
        assert s.touch(100, "en")["lang"] == "en"
        s.save(100, lang="ru", page=4, filters={"digits": 1})
        s.fav_toggle(100, "@SNOWY")
        s.preset_save(100, "Black", {"colors": [15]})
        assert s.allowed(100, "sample", 1, 60)
        record = s.start_search(100, {"seed": 54})
        s.checkpoint(record, dict(status="running", checked=231, cursor=10**33, names=["verylong"]))
        subprocess.run(cmd, check=True, capture_output=True)
        assert subprocess.run(cmd, capture_output=True).returncode != 0  # must not overwrite
    for target in (path, backup):
        with closing(Store(target)) as s:
            state = s.touch(100, "en")
            assert state["lang"] == "ru" and state["page"] == 4 and state["filters"]["digits"] == 1
            assert s.favorites(100) == ["snowy"]
            assert s.presets(100)[0]["filters"]["colors"] == [15]
            assert not s.allowed(100, "sample", 1, 60)
            item = s.history(100)[0]
            assert item["status"] == "interrupted" and item["cursor"] == 10**33
            assert item["filters"]["seed"] == 54 and item["names"] == ["verylong"]


def test_refuse_newer_schema(tmp_path):
    path = tmp_path / "newer.db"
    with closing(sqlite3.connect(path)) as c:
        c.execute("PRAGMA user_version=9")
    with pytest.raises(RuntimeError):
        Store(path)


def test_user_partition_and_input_limits(db):
    assert db.fav_toggle(1, "@snowy") is True
    assert db.favorites(2) == []
    assert db.fav_toggle(1, "sNowY") is False
    with pytest.raises(ValueError):
        db.fav_toggle(2, "bad\nname")
    db.preset_save(1, "A", {"mask": "LLDDD"})
    db.preset_save(1, "B", {"limit": 10})
    assert not db.preset_delete(2, "A")
    assert not db.preset_rename(2, "A", "A2")
    with pytest.raises(ValueError):
        db.preset_rename(1, "A", "B")
    assert db.preset_rename(1, "A", "A2")
    assert db.preset_delete(1, "B")
    assert db.presets(1) == [{"name": "A2", "filters": {"mask": "LLDDD"}}]
    with pytest.raises(ValueError):
        db.save(1, notes="x" * (2**21))
    assert "notes" not in db.touch(1)
    db.block(1)
    db.save(1, blocked=False)
    assert db.touch(1)["blocked"] is True


def test_counters_and_history_retention(db):
    for _ in range(55):
        rec = db.start_search(7, dict(colors=[15], digits=-1))
        result = dict(status="done", names=["snowy"], cursor=100, elapsed=.1, checked=100)
        db.checkpoint(rec, result, final=True)
        db.checkpoint(rec, result, final=True)
    stats = db.stats()
    assert stats["searches"] == 55 and stats["top_colors"] == {"15": 55}
    assert stats["top_filters"] == {"digits": 55}
    assert stats["avg_speed"] in {999, 1000}
    assert len(db.history(7, 100)) == 50 and db.history(8) == []
    db.history_clear(7)
    assert not db.history(7) and db.stats()["searches"] == 55
    db.log_error(RuntimeError("secret not to log"))
    assert "secret" not in str(db.errors())
    assert "RuntimeError" in db.errors()[0]


def test_real_parallel_workers_cache_and_cursor(db):
    async def scenario():
        jobs = Jobs(db, workers=2)
        f = dict(engine.defaults(), mode="sequential", limit=20, colors=[15])
        try:
            a, b = await asyncio.gather(jobs.run(1, f), jobs.run(2, f))
            assert not a["cached"] and not b["cached"]
            assert len(a["names"]) == len(b["names"]) == 20
            cached = await jobs.run(1, f)
            assert cached["names"] == a["names"] and cached["cached"] and cached["checked"] == 0
            c = await jobs.run(1, f, cursor=a["cursor"])
            assert c["cursor"] > a["cursor"] and set(c["names"]).isdisjoint(a["names"])
            assert a["names"] + c["names"] == engine.search(f, limit=40)["names"]
            assert db.history(1)[0]["names"] == c["names"]
            with pytest.raises(ValueError):
                await jobs.run(1, dict(f, min_len=33))
            assert db.history(1)[0]["status"] == "error"
        finally:
            await jobs.close()
    asyncio.run(scenario())


def test_cancel_queue_deduplicate_and_graceful_stop(db):
    async def scenario():
        jobs = Jobs(db, workers=1, capacity=2)
        heavy = dict(engine.defaults(), mode="sequential", min_len=7, max_len=7,
                     max_unique=1, underscore=-1, digits=-1, limit=500)
        first = asyncio.create_task(jobs.run(1, heavy))
        try:
            await asyncio.sleep(0)
            with pytest.raises(ValueError):
                await jobs.run(1, heavy)
            second = asyncio.create_task(jobs.run(2, heavy))
            await asyncio.sleep(0)
            with pytest.raises(ValueError):
                await jobs.run(3, heavy)
            assert jobs.cancel(2) and (await second)["status"] == "cancelled"
            assert not jobs.cancel(2)
            async with asyncio.timeout(5):
                while not jobs.running():
                    await asyncio.sleep(.01)
            assert jobs.running() == [1]
            await jobs.close()
            assert (await first)["status"] == "cancelled"
            assert db.history(1)[0]["status"] == "cancelled"
            assert not jobs.active()
        finally:
            await jobs.close()
    asyncio.run(scenario())


def test_live_checkpoint_and_resume_after_cancellation(db):
    async def scenario():
        jobs = Jobs(db, workers=1)
        heavy = dict(engine.defaults(), mode="sequential", min_len=7, max_len=7,
                     max_unique=1, underscore=-1, digits=-1, limit=500)
        seen = []

        async def progress(part):
            seen.append((db.history(1)[0], part))
            jobs.cancel(1)

        try:
            event = await jobs.run(1, heavy, progress=progress)
            assert event["status"] == "cancelled"
            checkpoint, part = seen[0]
            assert checkpoint["status"] == "running"
            assert checkpoint["cursor"] == part["cursor"] > 0
            assert event["cursor"] >= part["cursor"]
            db.set_setting("timeout", 1)
            resumed = await jobs.run(1, heavy, cursor=event["cursor"])
            assert resumed["status"] == "timeout"
            assert resumed["cursor"] == event["cursor"] + resumed["checked"]
        finally:
            await jobs.close()
    asyncio.run(scenario())


def test_admin_authorization_broadcast_and_controls(db):
    class Bot:
        def __init__(self):
            self.messages = []
            self.finish = asyncio.Event()
            self.document = None

        async def send_message(self, uid, body, **kwargs):
            self.messages.append((uid, body))
            if body.startswith("Delivered:"):
                self.finish.set()

        async def send_document(self, uid, document):
            self.document = (uid, json.loads(document.data))

    async def scenario():
        db.admin_ids = {11}
        for uid in (11, 12, 13, 14):
            db.touch(uid, "en")
        db.save(13, notifications=False)
        bot, jobs = Bot(), Jobs(db, 1)

        async def call(key, text=None, uid=11):
            return await admin("adm:" + key, uid, bot, db, jobs, text, "en")

        try:
            assert (await call("export", uid=12))[1] is None
            assert bot.document is None
            assert (await call("home"))[1] is not None
            await call("offline")
            with pytest.raises(ValueError):
                await jobs.run(12, engine.defaults())
            await call("online")
            await call("block")
            await call("block", "11")
            assert not db.touch(11)["blocked"]
            await call("block")
            await call("block", "14")
            assert db.touch(14)["blocked"]
            await call("max_results")
            await call("max_results", "10")
            with pytest.raises(ValueError):
                await jobs.run(12, engine.defaults())
            await call("export")
            assert bot.document[0] == 11 and bot.document[1]["users"] == 4
            await call("broadcast")
            _, markup = await call("broadcast", "hello")
            confirm = markup.inline_keyboard[0][0].callback_data
            assert not bot.messages
            await call(confirm[4:])
            assert "expired" in (await call(confirm[4:]))[0]
            await asyncio.wait_for(bot.finish.wait(), 3)
            assert [uid for uid, text in bot.messages if text == "hello"] == [11, 12]
        finally:
            await jobs.close()
    asyncio.run(scenario())
