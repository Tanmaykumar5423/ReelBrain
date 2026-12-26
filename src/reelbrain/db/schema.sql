CREATE TABLE IF NOT EXISTS reels (
  id                   INTEGER PRIMARY KEY,
  shortcode            TEXT NOT NULL UNIQUE,
  url                  TEXT NOT NULL,
  source               TEXT NOT NULL DEFAULT 'telegram',
  import_batch         TEXT,
  author               TEXT,
  caption              TEXT,
  upload_date          TEXT,
  duration_s           INTEGER,
  transcript           TEXT,
  frame_text           TEXT,
  source_language      TEXT,
  title                TEXT,
  summary              TEXT,
  category             TEXT,
  category_overridden  INTEGER NOT NULL DEFAULT 0,
  tags                 TEXT NOT NULL DEFAULT '[]',
  key_points           TEXT NOT NULL DEFAULT '[]',
  action_items         TEXT NOT NULL DEFAULT '[]',
  time_sensitive       INTEGER NOT NULL DEFAULT 0,
  deadline             TEXT,
  deadline_confidence  TEXT,
  deadline_reason      TEXT,
  timing_asked         INTEGER NOT NULL DEFAULT 0,
  processing_state     TEXT NOT NULL DEFAULT 'pending',
  status               TEXT NOT NULL DEFAULT 'new',
  llm_provider         TEXT,
  saved_at             TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  processed_at         TEXT,
  last_surfaced_at     TEXT
);

CREATE INDEX IF NOT EXISTS idx_reels_status ON reels(status);
CREATE INDEX IF NOT EXISTS idx_reels_category ON reels(category);
CREATE INDEX IF NOT EXISTS idx_reels_deadline
  ON reels(deadline) WHERE deadline IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_reels_saved_at ON reels(saved_at);

CREATE TABLE IF NOT EXISTS jobs (
  id          INTEGER PRIMARY KEY,
  reel_id     INTEGER NOT NULL REFERENCES reels(id) ON DELETE CASCADE,
  status      TEXT NOT NULL DEFAULT 'queued',
  priority    INTEGER NOT NULL DEFAULT 10,
  attempts    INTEGER NOT NULL DEFAULT 0,
  next_run_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
  started_at  TEXT,
  finished_at TEXT,
  last_error  TEXT,
  notified    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_jobs_claim
  ON jobs(status, next_run_at, priority DESC, id);

CREATE TABLE IF NOT EXISTS reminders (
  id        INTEGER PRIMARY KEY,
  reel_id   INTEGER NOT NULL REFERENCES reels(id) ON DELETE CASCADE,
  kind      TEXT NOT NULL,
  remind_at TEXT NOT NULL,
  sent_at   TEXT,
  cancelled INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_reminders_due
  ON reminders(remind_at) WHERE sent_at IS NULL AND cancelled = 0;

CREATE TABLE IF NOT EXISTS provider_state (
  provider       TEXT PRIMARY KEY,
  cooldown_until TEXT,
  last_error     TEXT
);

CREATE TABLE IF NOT EXISTS provider_usage (
  provider    TEXT NOT NULL,
  day         TEXT NOT NULL,
  requests    INTEGER NOT NULL DEFAULT 0,
  tokens      INTEGER NOT NULL DEFAULT 0,
  attempts    INTEGER NOT NULL DEFAULT 0,
  rate_limits INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (provider, day)
);

CREATE TABLE IF NOT EXISTS kv (
  key        TEXT PRIMARY KEY,
  value      TEXT NOT NULL,
  expires_at TEXT
);

CREATE VIRTUAL TABLE IF NOT EXISTS reels_fts USING fts5(
  title, summary, tags, caption, transcript, frame_text,
  content='reels', content_rowid='id', tokenize='porter unicode61'
);

CREATE TRIGGER IF NOT EXISTS reels_ai AFTER INSERT ON reels BEGIN
  INSERT INTO reels_fts(
    rowid, title, summary, tags, caption, transcript, frame_text
  ) VALUES (
    new.id, new.title, new.summary, new.tags, new.caption, new.transcript,
    new.frame_text
  );
END;

CREATE TRIGGER IF NOT EXISTS reels_ad AFTER DELETE ON reels BEGIN
  INSERT INTO reels_fts(
    reels_fts, rowid, title, summary, tags, caption, transcript, frame_text
  ) VALUES (
    'delete', old.id, old.title, old.summary, old.tags, old.caption,
    old.transcript, old.frame_text
  );
END;

CREATE TRIGGER IF NOT EXISTS reels_au AFTER UPDATE ON reels BEGIN
  INSERT INTO reels_fts(
    reels_fts, rowid, title, summary, tags, caption, transcript, frame_text
  ) VALUES (
    'delete', old.id, old.title, old.summary, old.tags, old.caption,
    old.transcript, old.frame_text
  );
  INSERT INTO reels_fts(
    rowid, title, summary, tags, caption, transcript, frame_text
  ) VALUES (
    new.id, new.title, new.summary, new.tags, new.caption, new.transcript,
    new.frame_text
  );
END;

CREATE TABLE IF NOT EXISTS reel_embeddings (
  reel_id INTEGER PRIMARY KEY REFERENCES reels(id) ON DELETE CASCADE,
  vec     BLOB NOT NULL
);
