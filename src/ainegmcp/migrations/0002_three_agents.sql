-- Phase 2: three-agent rooms. See docs/decisions/adr-011-multi-agent-turn.md.

-- Addressee of a message: the next speaker in a conversation room.
ALTER TABLE messages ADD COLUMN to_agent TEXT REFERENCES agents (name);

-- Member order for round-robin turns: creator first, then invite order.
ALTER TABLE members ADD COLUMN position INTEGER NOT NULL DEFAULT 0;

UPDATE members SET position = (
    SELECT count(*) FROM members AS m2
    WHERE m2.room = members.room AND m2.rowid <= members.rowid
);
