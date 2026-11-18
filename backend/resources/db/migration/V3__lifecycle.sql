-- Lifecycle timestamps: when a film arrived in our cache, and the exact moment it
-- transitioned from showing to departed.
--
-- Both nullable: rows that predate this migration have unknown dates, which is
-- honest — they left (or arrived) before we started recording. Do not backfill
-- with a guess.
--
-- One logical change per statement (OceanBase): separate ALTERs, no combined
-- clauses, no foreign keys.

ALTER TABLE movies ADD COLUMN first_seen DATETIME NULL;

ALTER TABLE movies ADD COLUMN departed_at DATETIME NULL;

-- Departure scans filter on now_showing and read departed_at.
CREATE INDEX idx_movies_departed ON movies (departed_at);