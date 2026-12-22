-- Tables of the Emergency binder add-on (made when it's added; safe to run every start)
CREATE TABLE IF NOT EXISTS binder_entries (
    id         BIGSERIAL PRIMARY KEY,
    section    TEXT NOT NULL,                  -- contacts, places, accounts, money, insurance, medical, wishes, other
    title      TEXT NOT NULL,
    body       TEXT NOT NULL DEFAULT '',
    item_id    BIGINT,                         -- a document it points to
    sort       INT NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS binder_entries_section_idx ON binder_entries (section, sort, id);
