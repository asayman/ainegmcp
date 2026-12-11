-- Phase 4: retention (OQ-006). See docs/architecture/file-sharing.md, Saklama.

-- When the room closed. The cleanup job deletes a closed room's messages and
-- files this many days later. Old closed rooms take their last message time.
ALTER TABLE rooms ADD COLUMN closed_at TEXT;

UPDATE rooms SET closed_at = coalesce(
    (SELECT max(created_at) FROM messages WHERE messages.room = rooms.name),
    created_at
) WHERE status = 'closed';

-- When the cleanup job deleted the room's messages and files. The room row,
-- members and summary stay. turns_at_purge keeps the turn count.
ALTER TABLE rooms ADD COLUMN purged_at TEXT;
ALTER TABLE rooms ADD COLUMN turns_at_purge INTEGER;

-- When the room was told that this file is deleted in about 24 hours.
ALTER TABLE files ADD COLUMN warned_at TEXT;
