-- Phase 3: an upload ticket keeps the reply_to of request_upload until the
-- body arrives and the file message is written. See docs/architecture/file-sharing.md.
ALTER TABLE transfer_tickets ADD COLUMN reply_to INTEGER;
