-- Tables of the Rentals add-on (made when it's added; safe to run every start)

CREATE TABLE IF NOT EXISTS properties (
    id         BIGSERIAL PRIMARY KEY,
    name       TEXT NOT NULL,
    address    TEXT NOT NULL DEFAULT '',
    folders    TEXT[] NOT NULL DEFAULT '{}',   -- relative paths whose files belong to it
    keywords   TEXT[] NOT NULL DEFAULT '{}',   -- words in its documents (street address, unit)
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS units (
    id            BIGSERIAL PRIMARY KEY,
    property_id   BIGINT NOT NULL REFERENCES properties(id) ON DELETE CASCADE,
    name          TEXT NOT NULL,                 -- "Unit A", "Upstairs", "412 Oak St"
    tenant        TEXT NOT NULL DEFAULT '',
    rent          NUMERIC(12,2),
    deposit       NUMERIC(12,2),
    lease_start   DATE,
    lease_end     DATE,
    lease_item_id BIGINT,                        -- the lease document, if OneNAS found it
    notes         TEXT NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS units_property_idx ON units (property_id);


-- Bank transactions, read from bank exports (.ofx .qfx .qbo, and bank .csv files)
CREATE TABLE IF NOT EXISTS bank_files (
    item_id  BIGINT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    hash     TEXT,                         -- the file as it was read (read again when it changes)
    account  TEXT,
    txns     INTEGER NOT NULL DEFAULT 0,
    read_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS bank_txns (
    id          BIGSERIAL PRIMARY KEY,
    item_id     BIGINT REFERENCES items(id) ON DELETE SET NULL,      -- the export it came from
    account     TEXT NOT NULL,                                      -- "Chase checking ending 1234"
    fitid       TEXT NOT NULL,                                      -- the bank's id, or one made from the row
    posted      DATE NOT NULL,
    amount      NUMERIC(14,2) NOT NULL,                             -- money out is negative
    payee       TEXT NOT NULL DEFAULT '',
    memo        TEXT NOT NULL DEFAULT '',
    property_id BIGINT REFERENCES properties(id) ON DELETE SET NULL,
    line        TEXT,                                               -- Schedule E line, or 'personal' / 'transfer'
    tagged_by   TEXT,                                               -- 'auto' or 'you'
    receipt_id  BIGINT REFERENCES items(id) ON DELETE SET NULL,
    receipt_by  TEXT,                                               -- 'auto' or 'you'
    no_receipt  BOOLEAN NOT NULL DEFAULT false,                     -- you said it doesn't need one
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (account, fitid)
);
CREATE INDEX IF NOT EXISTS bank_txns_property_idx ON bank_txns (property_id, posted);
CREATE INDEX IF NOT EXISTS bank_txns_posted_idx ON bank_txns (posted DESC);
CREATE TABLE IF NOT EXISTS bank_payees (                           -- what you chose for a payee, used for the next ones
    payee_key   TEXT PRIMARY KEY,
    property_id BIGINT REFERENCES properties(id) ON DELETE CASCADE,
    line        TEXT,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS bank_accounts (                         -- an account that's all one property's (an LLC's account)
    account     TEXT PRIMARY KEY,
    property_id BIGINT REFERENCES properties(id) ON DELETE CASCADE
);

