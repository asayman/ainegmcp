-- Admin account. See docs/decisions/adr-013-admin-account.md.

-- The admin is the users row with is_admin = 1. Existing accounts stay 0.
ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1));

-- At most one admin.
CREATE UNIQUE INDEX users_one_admin ON users (is_admin) WHERE is_admin = 1;
