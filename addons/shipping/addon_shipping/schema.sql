-- Tables of the Shipping add-on (made when it's added; safe to run every start)
-- Packages are found among the documents (the core's shipping.py). These are your notes on them, by tracking
-- number (or "file:<id>" for a label without one), and the packages you typed in yourself.
CREATE TABLE IF NOT EXISTS ship_marks (
    key          TEXT PRIMARY KEY,
    way          TEXT,                              -- sent or received, when you said which
    delivered_on DATE,
    note         TEXT NOT NULL DEFAULT '',
    hidden       BOOLEAN NOT NULL DEFAULT false     -- not a package
);
CREATE TABLE IF NOT EXISTS ship_added (
    number     TEXT PRIMARY KEY,
    carrier    TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
