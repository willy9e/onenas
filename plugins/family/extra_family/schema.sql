-- Tables of the Family records add-on (made when it's added; safe to run every start)
CREATE TABLE IF NOT EXISTS family_people (
    id         BIGSERIAL PRIMARY KEY,
    name       TEXT NOT NULL,
    birthday   DATE,
    keywords   TEXT[] NOT NULL DEFAULT '{}',   -- other names their documents use (a nickname, a maiden name)
    notes      TEXT NOT NULL DEFAULT '',        -- allergies, blood type, doctors: whatever helps
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS family_records (
    id        BIGSERIAL PRIMARY KEY,
    person_id BIGINT NOT NULL REFERENCES family_people(id) ON DELETE CASCADE,
    kind      TEXT NOT NULL,                    -- id, medical, vaccine, school, insurance, other
    title     TEXT NOT NULL DEFAULT '',
    on_date   DATE,
    expires   DATE,
    item_id   BIGINT,                           -- the document
    notes     TEXT NOT NULL DEFAULT '',
    UNIQUE (person_id, item_id)
);
CREATE INDEX IF NOT EXISTS family_records_person_idx ON family_records (person_id, kind);
