-- Crypto trades fractions of a coin (task L9). Whole numbers stay as they are.
ALTER TABLE orders ALTER COLUMN qty TYPE numeric;
