PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA synchronous  = NORMAL;

CREATE TABLE conversations (
  id            TEXT PRIMARY KEY,
  started_at    TEXT NOT NULL,
  ended_at      TEXT,
  channel       TEXT NOT NULL CHECK (channel IN ('voice','text','system')),
  reply_lang    TEXT NOT NULL DEFAULT 'en',
  meta_json     TEXT
);

CREATE TABLE messages (
  id            TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL REFERENCES conversations(id),
  role          TEXT NOT NULL CHECK (role IN ('user','aria','tool','system')),
  content       TEXT NOT NULL,
  lang          TEXT,
  audio_ref     TEXT,
  created_at    TEXT NOT NULL,
  turn_id       TEXT,
  meta_json     TEXT
);
CREATE INDEX idx_messages_conv ON messages(conversation_id, created_at);
CREATE INDEX idx_messages_turn ON messages(turn_id);

CREATE TRIGGER messages_no_update BEFORE UPDATE ON messages
BEGIN SELECT RAISE(ABORT, 'messages is append-only'); END;
CREATE TRIGGER messages_no_delete BEFORE DELETE ON messages
BEGIN SELECT RAISE(ABORT, 'messages is append-only'); END;

CREATE TABLE episodes (
  id            TEXT PRIMARY KEY,
  title         TEXT NOT NULL,
  summary       TEXT NOT NULL,
  started_at    TEXT NOT NULL,
  ended_at      TEXT,
  conversation_id TEXT REFERENCES conversations(id),
  salience      REAL NOT NULL DEFAULT 0.5 CHECK (salience BETWEEN 0 AND 1),
  callback_eligible INTEGER NOT NULL DEFAULT 0,
  valence       REAL,
  key_moments_json TEXT,
  created_at    TEXT NOT NULL
);
CREATE INDEX idx_episodes_time ON episodes(started_at DESC);
CREATE INDEX idx_episodes_callback ON episodes(callback_eligible, salience DESC);

-- BLOB is float32 little-endian; dim must match embedding_model. New model = new table.
CREATE TABLE memory_vectors (
  memory_id   TEXT PRIMARY KEY REFERENCES memories(id) ON DELETE CASCADE,
  dim         INTEGER NOT NULL,
  embedding   BLOB NOT NULL,
  created_at  TEXT NOT NULL
);
CREATE INDEX idx_vectors_mem ON memory_vectors(memory_id);

CREATE TABLE memories (
-- FTS5 external content needs an integer rowid, so seq backs the stable string id.
  seq             INTEGER PRIMARY KEY,
  id              TEXT NOT NULL UNIQUE,
  kind            TEXT NOT NULL CHECK (kind IN
                    ('fact','preference','episode','commitment','relationship')),
  subject         TEXT,
  content         TEXT NOT NULL,
  lang            TEXT NOT NULL,
  tags            TEXT NOT NULL DEFAULT '',

  source_msg_id   TEXT REFERENCES messages(id),
  episode_id      TEXT REFERENCES episodes(id),
  confidence      REAL NOT NULL DEFAULT 0.6 CHECK (confidence BETWEEN 0 AND 1),
  confirmed_by_user INTEGER NOT NULL DEFAULT 0,

  status          TEXT NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active','superseded','archived','rejected')),
  supersedes_id   TEXT REFERENCES memories(id),
  salience        REAL NOT NULL DEFAULT 0.5,
  sensitivity     TEXT NOT NULL DEFAULT 'personal'
                    CHECK (sensitivity IN ('public','personal','secret')),

  embedding_model TEXT,
  embedding_dim   INTEGER,

  created_at      TEXT NOT NULL,
  valid_from      TEXT,
  valid_to        TEXT,
  last_confirmed_at TEXT,
  last_accessed_at TEXT,
  access_count    INTEGER NOT NULL DEFAULT 0,

-- Last gate only: the redactor already rejects secret-level writes before insert.
  CHECK (sensitivity <> 'secret')
);
CREATE INDEX idx_mem_kind_status ON memories(kind, status);
CREATE INDEX IF NOT EXISTS idx_mem_validity ON memories(kind, valid_to);
CREATE INDEX idx_mem_subject ON memories(subject, status);
CREATE INDEX idx_mem_episode ON memories(episode_id);
CREATE UNIQUE INDEX idx_mem_idem ON memories(source_msg_id, kind, content)
  WHERE source_msg_id IS NOT NULL;

CREATE VIEW v_active_memories AS
  SELECT * FROM memories WHERE status = 'active';

-- content is pre-tokenized Chinese: trigram misses 2-char words, unicode61 keeps one token.
CREATE VIRTUAL TABLE memories_fts USING fts5(
  content, tags,
  content='memories', content_rowid='seq',
  tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER memories_ai AFTER INSERT ON memories BEGIN
  INSERT INTO memories_fts(rowid, content, tags)
  VALUES (new.seq, new.content, new.tags);
END;
CREATE TRIGGER memories_ad AFTER DELETE ON memories BEGIN
  INSERT INTO memories_fts(memories_fts, rowid, content, tags)
  VALUES ('delete', old.seq, old.content, old.tags);
END;
CREATE TRIGGER memories_au AFTER UPDATE ON memories BEGIN
  INSERT INTO memories_fts(memories_fts, rowid, content, tags)
  VALUES ('delete', old.seq, old.content, old.tags);
  INSERT INTO memories_fts(rowid, content, tags)
  VALUES (new.seq, new.content, new.tags);
END;

CREATE VIRTUAL TABLE vec_memories USING vec0(
  memory_id TEXT PRIMARY KEY,
  embedding FLOAT[1024]
);

CREATE TABLE commitments (
  id            TEXT PRIMARY KEY,
  direction     TEXT NOT NULL CHECK (direction IN ('aria_to_user','user_to_aria')),
  text          TEXT NOT NULL,
  due_at        TEXT,
  status        TEXT NOT NULL DEFAULT 'open'
                  CHECK (status IN ('open','fulfilled','broken','cancelled')),
  subject       TEXT,
  created_at    TEXT NOT NULL,
  fulfilled_at  TEXT
);
CREATE INDEX idx_cmt_due ON commitments(status, due_at);

CREATE TABLE memory_events (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  memory_id   TEXT NOT NULL,
  action      TEXT NOT NULL
                CHECK (action IN ('create','update','supersede','archive','delete','reject')),
  actor       TEXT NOT NULL CHECK (actor IN ('aria','user','consolidation','import')),
  before_json TEXT,
  after_json  TEXT,
  reason      TEXT,
  at          TEXT NOT NULL
);
CREATE INDEX idx_memev_memory ON memory_events(memory_id, at DESC);
CREATE INDEX idx_memev_actor ON memory_events(actor, at DESC);

CREATE TABLE voices (
  id          TEXT PRIMARY KEY,
  engine      TEXT NOT NULL,
  model       TEXT NOT NULL,
  lang        TEXT NOT NULL,
  voice_key   TEXT NOT NULL,
  sample_rate INTEGER NOT NULL,
  canonical   INTEGER NOT NULL DEFAULT 0,
  created_at  TEXT NOT NULL,
  retired_at  TEXT
);
CREATE UNIQUE INDEX idx_voices_canonical ON voices(canonical) WHERE canonical = 1;

INSERT INTO voices (id, engine, model, lang, voice_key, sample_rate, canonical, created_at)
VALUES ('kokoro.bf_isabella','kokoro','Kokoro-82M-v1.0','en-GB','bf_isabella',24000,1,'2026-10-29T00:00:00Z');

CREATE TABLE voice_changes (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  from_voice  TEXT,
  to_voice    TEXT NOT NULL,
  reason      TEXT,
  episode_id  TEXT REFERENCES episodes(id),
  at          TEXT NOT NULL
);

CREATE VIEW v_pending_commitments AS
  SELECT * FROM commitments
  WHERE status = 'open' AND due_at IS NOT NULL AND due_at <= datetime('now')
  ORDER BY due_at;

CREATE TABLE diaries (
  date              TEXT PRIMARY KEY,
  text              TEXT NOT NULL,
  model             TEXT NOT NULL,
  prompt_tokens     INTEGER NOT NULL DEFAULT 0,
  completion_tokens INTEGER NOT NULL DEFAULT 0,
  elapsed_ms        INTEGER NOT NULL DEFAULT 0,
  created_at        TEXT NOT NULL
);


CREATE TABLE persona_state (
  id            INTEGER PRIMARY KEY CHECK (id = 1),
  mood          TEXT NOT NULL DEFAULT '',
  relationship  TEXT NOT NULL DEFAULT '',
  note          TEXT NOT NULL DEFAULT '',
  updated_at    TEXT NOT NULL
);
