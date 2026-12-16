-- NameLume, schema 1. Times are integer UTC Unix timestamps.
CREATE TABLE users (
 uid INTEGER PRIMARY KEY CHECK(uid > 0),
 created INTEGER NOT NULL, last_seen INTEGER NOT NULL,
 blocked INTEGER NOT NULL DEFAULT 0 CHECK(blocked IN (0,1)),
 session TEXT NOT NULL
);
CREATE INDEX recent_users ON users(last_seen);
CREATE TABLE favorites (
 uid INTEGER NOT NULL REFERENCES users(uid) ON DELETE CASCADE,
 name TEXT NOT NULL, created INTEGER NOT NULL,
 PRIMARY KEY(uid,name)
);
CREATE TABLE presets (
 uid INTEGER NOT NULL REFERENCES users(uid) ON DELETE CASCADE,
 name TEXT NOT NULL, filters TEXT NOT NULL, created INTEGER NOT NULL,
 PRIMARY KEY(uid,name)
);
CREATE TABLE history (
 id INTEGER PRIMARY KEY, uid INTEGER NOT NULL REFERENCES users(uid) ON DELETE CASCADE,
 created INTEGER NOT NULL, filters TEXT NOT NULL, status TEXT NOT NULL, result TEXT NOT NULL
);
CREATE INDEX recent_searches ON history(uid,id DESC);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE counters (
 kind TEXT NOT NULL, label TEXT NOT NULL, value REAL NOT NULL,
 PRIMARY KEY(kind,label)
);
CREATE TABLE errors (id INTEGER PRIMARY KEY, created INTEGER NOT NULL, label TEXT NOT NULL);
CREATE TABLE throttles (uid INTEGER NOT NULL, scope TEXT NOT NULL, events TEXT NOT NULL,
 PRIMARY KEY(uid,scope));
