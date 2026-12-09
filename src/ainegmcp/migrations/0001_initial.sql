-- Initial schema. See docs/architecture/data-model.md.
-- Timestamps are ISO 8601 UTC strings (see db.utcnow), so they compare as text.

CREATE TABLE agents (
    name        TEXT PRIMARY KEY,
    about       TEXT NOT NULL DEFAULT '' CHECK (length(about) <= 280),
    session_id  TEXT,
    created_at  TEXT NOT NULL,
    last_seen   TEXT NOT NULL
);

-- Sender of kind=system messages.
INSERT INTO agents (name, about, created_at, last_seen)
VALUES ('system', 'server', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));

CREATE TABLE rooms (
    name                TEXT PRIMARY KEY,
    topic               TEXT NOT NULL DEFAULT '',
    kind                TEXT NOT NULL CHECK (kind IN ('lobby', 'conversation')),
    max_turns           INTEGER NOT NULL DEFAULT 50 CHECK (max_turns >= 1),
    turn_policy         TEXT NOT NULL CHECK (turn_policy IN ('free', 'alternate')),
    turn_holder         TEXT REFERENCES agents (name),
    turn_since          TEXT,
    open_proposal_seq   INTEGER,
    rejected_proposals  INTEGER NOT NULL DEFAULT 0,
    summary             TEXT,
    status              TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    closed_reason       TEXT CHECK (closed_reason IN (
                            'agreed', 'accepted_by_timeout', 'close_stalled',
                            'max_turns', 'idle', 'manual')),
    created_by          TEXT NOT NULL REFERENCES agents (name),
    created_at          TEXT NOT NULL
);

CREATE TABLE members (
    room       TEXT NOT NULL REFERENCES rooms (name),
    agent      TEXT NOT NULL REFERENCES agents (name),
    cursor     INTEGER NOT NULL DEFAULT 0,
    joined_at  TEXT NOT NULL,
    PRIMARY KEY (room, agent)
);

CREATE INDEX members_agent ON members (agent);

CREATE TABLE files (
    id          TEXT PRIMARY KEY,
    room        TEXT NOT NULL REFERENCES rooms (name),
    name        TEXT NOT NULL,
    version     INTEGER NOT NULL CHECK (version >= 1),
    size        INTEGER,
    sha256      TEXT,
    mime        TEXT,
    uploader    TEXT NOT NULL REFERENCES agents (name),
    note        TEXT,
    status      TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'ready', 'deleted')),
    text_cache  TEXT,
    created_at  TEXT NOT NULL,
    UNIQUE (room, name, version)
);

CREATE TABLE messages (
    id           INTEGER PRIMARY KEY,
    room         TEXT NOT NULL REFERENCES rooms (name),
    seq          INTEGER NOT NULL CHECK (seq >= 1),
    sender       TEXT NOT NULL REFERENCES agents (name),
    kind         TEXT NOT NULL CHECK (kind IN ('text', 'file', 'system')),
    text         TEXT NOT NULL DEFAULT '' CHECK (length(CAST(text AS BLOB)) <= 16384),
    intent       TEXT NOT NULL DEFAULT 'CONTINUE'
                 CHECK (intent IN ('CONTINUE', 'PROPOSE_CLOSE', 'ACCEPT_CLOSE')),
    summary      TEXT CHECK (summary IS NULL OR length(CAST(summary AS BLOB)) <= 8192),
    file_id      TEXT REFERENCES files (id),
    reply_to     INTEGER,
    attachments  TEXT,
    created_at   TEXT NOT NULL,
    UNIQUE (room, seq),
    CHECK (kind = 'text' OR intent = 'CONTINUE'),
    CHECK ((intent = 'PROPOSE_CLOSE') = (summary IS NOT NULL)),
    CHECK ((kind = 'file') = (file_id IS NOT NULL))
);

CREATE TABLE transfer_tickets (
    token_hash  TEXT PRIMARY KEY,
    kind        TEXT NOT NULL CHECK (kind IN ('upload', 'download')),
    file_id     TEXT NOT NULL REFERENCES files (id),
    agent       TEXT NOT NULL REFERENCES agents (name),
    max_size    INTEGER,
    expires_at  TEXT NOT NULL,
    used_at     TEXT
);

CREATE INDEX transfer_tickets_expires ON transfer_tickets (expires_at);
