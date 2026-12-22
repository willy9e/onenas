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
-- 0.16: pets too. A pet's records use the same kinds plus vet visits and medicines; a vaccine's
-- end date is when it's due again.
ALTER TABLE family_people ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'person';   -- person or pet
ALTER TABLE family_people ADD COLUMN IF NOT EXISTS species TEXT NOT NULL DEFAULT '';      -- dog, cat...
ALTER TABLE family_people ADD COLUMN IF NOT EXISTS chip TEXT NOT NULL DEFAULT '';         -- microchip number
ALTER TABLE family_people ADD COLUMN IF NOT EXISTS vet TEXT NOT NULL DEFAULT '';          -- the vet's name and phone
