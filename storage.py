"""Private SQLite state. One long-polling process per database; short synchronous calls."""
from __future__ import annotations

import json
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path


def _json(value, cap=2 * 1024 * 1024):
    text = json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    if len(text.encode("utf-8")) > cap:
        raise ValueError("state_too_large")
    return text


def _title(value):
    name = " ".join(value.split())
    if not name or len(name) > 48:
        raise ValueError("preset_name")
    return name


def _row_dict(row):
    return {**json.loads(row["session"]), "blocked": bool(row["blocked"])}


class Store:
    def __init__(self, path="data/namelume.db"):
        self.admin_ids = set()
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.c = sqlite3.connect(path, isolation_level=None, timeout=5)
        self.c.row_factory = sqlite3.Row
        self.c.execute("PRAGMA foreign_keys=ON")
        self.c.execute("PRAGMA journal_mode=WAL")
        self.c.execute("PRAGMA synchronous=FULL")
        self._migrate()
        # Checkpoints are available in history. Do not silently run old CPU tasks.
        self.c.execute("UPDATE history SET status='interrupted' WHERE status IN ('queued','running')")

    def _migrate(self):
        version = self.c.execute("PRAGMA user_version").fetchone()[0]
        if version > 1:
            raise RuntimeError("Database is newer than this bot")
        if version == 0:
            schema = (Path(__file__).parent / "migrations" / "001_init.sql").read_text("utf-8")
            self.c.executescript("BEGIN IMMEDIATE;\n" + schema + "\nPRAGMA user_version=1; COMMIT;")

    @contextmanager
    def _tx(self):
        self.c.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.c.commit()
        except BaseException:
            self.c.rollback()
            raise

    def close(self):
        self.c.close()

    def touch(self, uid, lang="ru"):
        row = self.c.execute("SELECT session,blocked,last_seen FROM users WHERE uid=?", (uid,)).fetchone()
        now = int(time.time())
        if row is None:
            data = {"lang": "ru" if str(lang).lower().startswith("ru") else "en", "filters": {}}
            self.c.execute("INSERT INTO users(uid,created,last_seen,session) VALUES(?,?,?,?)",
                           (uid, now, now, _json(data)))
            return {**data, "blocked": False}
        if row["last_seen"] < now - 60:
            self.c.execute("UPDATE users SET last_seen=? WHERE uid=?", (now, uid))
        return _row_dict(row)

    def save(self, uid, **fields):
        with self._tx():
            data = self.touch(uid)
            data.update(fields)
            data.pop("blocked", None)
            self.c.execute("UPDATE users SET session=? WHERE uid=?", (_json(data), uid))

    def favorites(self, uid):
        return [r[0] for r in self.c.execute(
            "SELECT name FROM favorites WHERE uid=? ORDER BY created DESC,rowid DESC", (uid,))]

    def fav_toggle(self, uid, name):
        name = name.removeprefix("@").lower()
        if not re.fullmatch(r"[a-z0-9_]{1,32}", name):
            raise ValueError("username")
        with self._tx():
            self.touch(uid)
            if self.c.execute("DELETE FROM favorites WHERE uid=? AND name=?", (uid, name)).rowcount:
                return False
            if self.c.execute("SELECT COUNT(*) FROM favorites WHERE uid=?", (uid,)).fetchone()[0] >= 5000:
                raise ValueError("favorites_limit")
            self.c.execute("INSERT INTO favorites VALUES(?,?,?)", (uid, name, int(time.time())))
            return True

    def presets(self, uid):
        return [{"name": r[0], "filters": json.loads(r[1])} for r in self.c.execute(
            "SELECT name,filters FROM presets WHERE uid=? ORDER BY created DESC,rowid DESC", (uid,))]

    def preset_save(self, uid, name, filters):
        name = _title(name)
        with self._tx():
            self.touch(uid)
            if self.c.execute("SELECT COUNT(*) FROM presets WHERE uid=? AND name<>?", (uid, name)).fetchone()[0] >= 100:
                raise ValueError("presets_limit")
            self.c.execute("INSERT OR REPLACE INTO presets VALUES(?,?,?,?)",
                           (uid, name, _json(filters, 32768), int(time.time())))

    def preset_rename(self, uid, old, new):
        try:
            return self.c.execute("UPDATE presets SET name=? WHERE uid=? AND name=?",
                                  (_title(new), uid, old)).rowcount == 1
        except sqlite3.IntegrityError:
            raise ValueError("preset_exists") from None

    def preset_delete(self, uid, name):
        return bool(self.c.execute("DELETE FROM presets WHERE uid=? AND name=?", (uid, name)).rowcount)

    def setting(self, key, default=None):
        row = self.c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_setting(self, key, value):
        self.c.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, _json(value, 4096)))

    def block(self, uid, blocked=True):
        if uid in self.admin_ids:
            raise ValueError("admin_protected")
        return bool(self.c.execute("UPDATE users SET blocked=? WHERE uid=?", (int(blocked), uid)).rowcount)

    def user_ids(self):
        return [row[0] for row in self.c.execute("SELECT uid FROM users WHERE blocked=0 ORDER BY uid")]

    def recipients(self):
        return [r[0] for r in self.c.execute("""
            SELECT uid FROM users WHERE blocked=0
            AND coalesce(json_extract(session, '$.notifications'), 1)=1 ORDER BY uid""")]

    def subscribed(self, uid):
        return bool(self.c.execute("""
            SELECT 1 FROM users WHERE uid=? AND blocked=0
            AND coalesce(json_extract(session, '$.notifications'), 1)=1""", (uid,)).fetchone())

    def allowed(self, uid, scope="ui", limit=12, seconds=5):
        """Rolling per-user windows, surviving short restarts; scopes are constant action names."""
        now = time.time()
        with self._tx():
            row = self.c.execute("SELECT events FROM throttles WHERE uid=? AND scope=?", (uid, scope)).fetchone()
            fresh = [x for x in json.loads(row[0]) if now - seconds < x <= now] if row else []
            if len(fresh) >= limit:
                return False
            self.c.execute("INSERT OR REPLACE INTO throttles VALUES(?,?,?)", (uid, scope, _json(fresh + [now])))
            return True

    def _counter(self, kind, label, amount=1):
        self.c.execute("INSERT INTO counters VALUES(?,?,?) ON CONFLICT(kind,label) DO UPDATE SET value=value+excluded.value",
                       (kind, str(label), amount))

    def start_search(self, uid, filters, cursor=0):
        with self._tx():
            self.touch(uid)
            task = self.c.execute("INSERT INTO history(uid,created,filters,status,result) VALUES(?,?,?,'queued',?)",
                                  (uid, int(time.time()), _json(filters, 32768),
                                   _json({"cursor": cursor, "names": [], "checked": 0}))).lastrowid
            self._counter("stats", "searches")
            for color in filters.get("colors", []):
                if type(color) is int and 0 <= color <= 18:
                    self._counter("color", color)
            for key, val in filters.items():
                if key in {"seed", "colors", "limit", "pos", "position", "mode", "dictionary"}:
                    continue
                default = {"min_len": 5, "max_len": 32, "max_us": 32, "max_digits": 32,
                           "min_unique": 1, "max_unique": 32}.get(key)
                if (default is not None and val != default) or (default is None and val):
                    if re.fullmatch(r"[a-z_]{1,32}", key):
                        self._counter("filter", key)
            self.c.execute("""DELETE FROM history WHERE uid=? AND id NOT IN
                (SELECT id FROM history WHERE uid=? ORDER BY id DESC LIMIT 50)""", (uid, uid))
            return task

    def checkpoint(self, task, data, final=False):
        status = data["status"] if final else "running"
        with self._tx():
            changed = self.c.execute("""UPDATE history SET status=?,result=? WHERE id=?
                         AND status IN ('running','queued')""", (status, _json(data), task)).rowcount
            if changed and final and not data.get("cached") and data.get("elapsed", 0) > 0:
                self._counter("stats", "checked", data.get("checked", 0))
                self._counter("stats", "seconds", data["elapsed"])

    def history(self, uid, limit=20):
        rows = self.c.execute("SELECT * FROM history WHERE uid=? ORDER BY id DESC LIMIT ?",
                              (uid, max(0, min(limit, 50))))
        return [{**json.loads(r["result"]), "id": r["id"], "created": r["created"],
                 "filters": json.loads(r["filters"]), "status": r["status"]} for r in rows]

    def history_clear(self, uid):
        self.c.execute("DELETE FROM history WHERE uid=? AND status NOT IN ('running','queued')", (uid,))

    def log_error(self, error):
        # Never retain raw exceptions, URLs, credentials or message bodies.
        label = type(error).__name__ if isinstance(error, BaseException) else str(error)
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]{0,62}", label):
            label = "Error"
        with self._tx():
            self.c.execute("INSERT INTO errors(created,label) VALUES(?,?)", (int(time.time()), label))
            self.c.execute("DELETE FROM errors WHERE id <= (SELECT max(id) - 100 FROM errors)")

    def errors(self, limit=8):
        rows = self.c.execute("SELECT datetime(created,'unixepoch'),label FROM errors ORDER BY id DESC LIMIT ?",
                              (max(0, min(limit, 100)),))
        return [f"{date} UTC · {label}" for date, label in rows]

    def stats(self):
        tally = dict(self.c.execute("SELECT label,value FROM counters WHERE kind='stats'"))
        top = lambda kind: {k: int(v) for k, v in self.c.execute(
            "SELECT label,value FROM counters WHERE kind=? ORDER BY value DESC,label LIMIT 5", (kind,))}
        users, active, blocked = self.c.execute(
            "SELECT count(*),coalesce(sum(last_seen>=?),0),coalesce(sum(blocked),0) FROM users",
            (int(time.time()) - 86400,)).fetchone()
        seconds = tally.get("seconds", 0)
        return {"users": users, "active_24h": active, "blocked": blocked,
                "searches": int(tally.get("searches", 0)), "top_colors": top("color"),
                "top_filters": top("filter"),
                "avg_speed": int(tally.get("checked", 0) / seconds) if seconds else None}
