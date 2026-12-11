-- Phase 4 stage 2: accounts and agent tokens. See docs/decisions/adr-012-accounts.md
-- and docs/architecture/data-model.md.

-- A person who signs in to /watch with a username and password. The admin is
-- not a user row. password_hash holds the scrypt parameters with the hash.
CREATE TABLE users (
    id             INTEGER PRIMARY KEY,
    username       TEXT NOT NULL UNIQUE,
    password_hash  TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    disabled_at    TEXT
);

-- Registration and password reset links. Only the SHA-256 of the link token
-- is stored. A reset link names its user; a register link does not.
CREATE TABLE invites (
    token_hash  TEXT PRIMARY KEY,
    purpose     TEXT NOT NULL CHECK (purpose IN ('register', 'reset')),
    user_id     INTEGER REFERENCES users (id),
    created_at  TEXT NOT NULL,
    expires_at  TEXT NOT NULL,
    used_at     TEXT,
    CHECK ((purpose = 'reset') = (user_id IS NOT NULL))
);

-- MCP bearer tokens. A token names one agent. Only the SHA-256 is stored.
CREATE TABLE agent_tokens (
    token_hash    TEXT PRIMARY KEY,
    agent_name    TEXT NOT NULL REFERENCES agents (name),
    created_at    TEXT NOT NULL,
    last_used_at  TEXT,
    revoked_at    TEXT
);

-- At most one live token per agent name.
CREATE UNIQUE INDEX agent_tokens_live ON agent_tokens (agent_name) WHERE revoked_at IS NULL;

-- Owner of the agent name. Names registered before this migration have none.
ALTER TABLE agents ADD COLUMN owner_id INTEGER REFERENCES users (id);

CREATE INDEX agents_owner ON agents (owner_id);
