-- A third reason why nothing is sent: the broker cannot be read or reached (task L9, part B).
ALTER TABLE broker_blocks DROP CONSTRAINT broker_blocks_kind_check;
ALTER TABLE broker_blocks ADD CONSTRAINT broker_blocks_kind_check CHECK (kind IN ('unknown', 'mismatch', 'unreadable'));
