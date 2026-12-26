-- Tables of the Travel add-on (made when it's added; safe to run every start)
CREATE TABLE IF NOT EXISTS travel_trips (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    destination TEXT NOT NULL DEFAULT '',
    starts      DATE,
    ends        DATE,
    abroad      BOOLEAN NOT NULL DEFAULT true,     -- needs passports
    travelers   TEXT[] NOT NULL DEFAULT '{}',
    notes       TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS travel_bookings (
    id           BIGSERIAL PRIMARY KEY,
    trip_id      BIGINT NOT NULL REFERENCES travel_trips(id) ON DELETE CASCADE,
    kind         TEXT NOT NULL DEFAULT 'other',    -- flight, stay, car, train, activity, insurance, other
    title        TEXT NOT NULL,
    on_date      DATE,
    confirmation TEXT NOT NULL DEFAULT '',
    item_id      BIGINT,
    notes        TEXT NOT NULL DEFAULT '',
    UNIQUE (trip_id, item_id)
);
-- A booking that was made of a file is for those who may see that file, also when it's gone (app/onenas/schema.sql)
SELECT keep_where_from('travel_bookings');
