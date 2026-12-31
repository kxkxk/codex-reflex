-- No columns for prompt text, addresses, command arguments or tool output.
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY, session TEXT NOT NULL, turn TEXT NOT NULL,
    at INTEGER NOT NULL, tag TEXT NOT NULL, ok INTEGER, origin TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_turn ON events(session,turn,at);
CREATE TABLE IF NOT EXISTS opportunities (
    id TEXT PRIMARY KEY, session TEXT NOT NULL, turn TEXT NOT NULL,
    at INTEGER NOT NULL, plugin TEXT NOT NULL, version TEXT NOT NULL,
    revision INTEGER NOT NULL, source TEXT NOT NULL, mask INTEGER NOT NULL,
    hit INTEGER NOT NULL CHECK(hit IN (0,1)), truth INTEGER CHECK(truth IN (0,1)),
    reminded INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS opportunities_name ON opportunities(plugin,version,at);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, at INTEGER NOT NULL, plugin TEXT NOT NULL, version TEXT NOT NULL,
    mode TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('ok','failed','blocked','unsafe','cancelled')),
    reason TEXT NOT NULL, elapsed_us INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS runs_name ON runs(plugin,version,mode,id);
CREATE TABLE IF NOT EXISTS revisions (
    id INTEGER PRIMARY KEY, at INTEGER NOT NULL, plugin TEXT NOT NULL, version TEXT NOT NULL,
    parent INTEGER NOT NULL, rules TEXT NOT NULL, evidence TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS controls (
    plugin TEXT NOT NULL, version TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0,
    paused TEXT, resumed_at INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (plugin,version)
);
CREATE TABLE IF NOT EXISTS imports (
    file_key TEXT PRIMARY KEY, offset INTEGER NOT NULL, fingerprint TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reminders (id TEXT PRIMARY KEY);
PRAGMA user_version = 1;
