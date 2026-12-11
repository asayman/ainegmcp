-- Phase 2: three-agent rooms. See docs/decisions/adr-011-multi-agent-turn.md.

-- Addressee of a message: the next speaker in a conversation room.
ALTER TABLE messages ADD COLUMN to_agent TEXT REFERENCES agents (name);

-- Members that accepted the open close proposal, comma separated, in order.
-- Kept on the room: a member that stays silent on a proposal counts as
-- accepting without writing a message.
ALTER TABLE rooms ADD COLUMN accepted_by TEXT;

-- Member order for round-robin turns: creator first, then invite order.
ALTER TABLE members ADD COLUMN position INTEGER NOT NULL DEFAULT 0;

UPDATE members SET position = (
    SELECT count(*) FROM members AS m2
    WHERE m2.room = members.room AND m2.rowid <= members.rowid
);
