-- Tables of the Small business add-on (made when it's added; safe to run every start)
CREATE TABLE IF NOT EXISTS biz_clients (
    id         BIGSERIAL PRIMARY KEY,
    name       TEXT NOT NULL,
    email      TEXT NOT NULL DEFAULT '',
    notes      TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS biz_invoices (
    id        BIGSERIAL PRIMARY KEY,
    number    TEXT NOT NULL,
    client_id BIGINT REFERENCES biz_clients(id) ON DELETE SET NULL,
    issued    DATE NOT NULL,
    due       DATE,
    amount    NUMERIC(12,2) NOT NULL,
    paid_on   DATE,
    item_id   BIGINT,                        -- the invoice you sent
    notes     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS biz_invoices_issued_idx ON biz_invoices (issued DESC);
CREATE TABLE IF NOT EXISTS biz_mileage (
    id      BIGSERIAL PRIMARY KEY,
    day     DATE NOT NULL,
    miles   NUMERIC(8,1) NOT NULL,
    purpose TEXT NOT NULL DEFAULT '',
    route   TEXT NOT NULL DEFAULT ''
);
