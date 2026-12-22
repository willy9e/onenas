-- Tables of the Home inventory add-on (made when it's added; safe to run every start)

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


-- Upkeep: jobs around the house that come round again (the furnace filter, the gutters, the smoke
-- alarms), each with how often, the last time, and what each time cost and who did it.
CREATE TABLE IF NOT EXISTS home_tasks (
    id           BIGSERIAL PRIMARY KEY,
    name         TEXT NOT NULL,
    every_months INT NOT NULL DEFAULT 12,
    last_done    DATE,
    inventory_id BIGINT REFERENCES inventory(id) ON DELETE SET NULL,   -- the furnace, the water heater...
    place        TEXT NOT NULL DEFAULT '',                              -- which house (a rental's name), if more than one
    notes        TEXT NOT NULL DEFAULT '',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS home_task_log (
    id         BIGSERIAL PRIMARY KEY,
    task_id    BIGINT NOT NULL REFERENCES home_tasks(id) ON DELETE CASCADE,
    done_on    DATE NOT NULL,
    who        TEXT NOT NULL DEFAULT '',     -- yourself, or the company that came
    cost       NUMERIC(12,2),
    notes      TEXT NOT NULL DEFAULT '',
    item_id    BIGINT,                       -- the invoice or receipt
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS home_task_log_task_idx ON home_task_log (task_id, done_on DESC);
