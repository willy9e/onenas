-- Tables of the Home inventory extra (made when it's added; safe to run every start)

CREATE TABLE IF NOT EXISTS inventory (
    id             BIGSERIAL PRIMARY KEY,
    name           TEXT NOT NULL,
    category       TEXT NOT NULL DEFAULT '',
    room           TEXT NOT NULL DEFAULT '',
    brand          TEXT NOT NULL DEFAULT '',
    model          TEXT NOT NULL DEFAULT '',
    serial         TEXT NOT NULL DEFAULT '',
    purchased      DATE,
    price          NUMERIC(12,2),
    warranty_until DATE,
    notes          TEXT NOT NULL DEFAULT '',
    files          BIGINT[] NOT NULL DEFAULT '{}',   -- receipts, photos, manuals (item ids)
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

