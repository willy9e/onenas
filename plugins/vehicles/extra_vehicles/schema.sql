-- Tables of the Vehicles add-on (made when it's added; safe to run every start)
CREATE TABLE IF NOT EXISTS vehicles (
    id                 BIGSERIAL PRIMARY KEY,
    name               TEXT NOT NULL,              -- "Family SUV", or the make and model
    year               INTEGER,
    make               TEXT NOT NULL DEFAULT '',
    model              TEXT NOT NULL DEFAULT '',
    vin                TEXT NOT NULL DEFAULT '',
    plate              TEXT NOT NULL DEFAULT '',
    mileage            INTEGER,                    -- the latest reading, and when
    mileage_on         DATE,
    reg_expires        DATE,
    insurance_expires  DATE,
    inspection_expires DATE,
    keywords           TEXT[] NOT NULL DEFAULT '{}', -- words its documents mention (besides the VIN and plate)
    notes              TEXT NOT NULL DEFAULT '',
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS vehicle_service (
    id         BIGSERIAL PRIMARY KEY,
    vehicle_id BIGINT NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
    done_on    DATE NOT NULL,
    mileage    INTEGER,
    what       TEXT NOT NULL,
    cost       NUMERIC(12,2),
    shop       TEXT NOT NULL DEFAULT '',
    item_id    BIGINT,                             -- the receipt
    notes      TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS vehicle_service_idx ON vehicle_service (vehicle_id, done_on DESC);
CREATE TABLE IF NOT EXISTS vehicle_reminders (
    id           BIGSERIAL PRIMARY KEY,
    vehicle_id   BIGINT NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
    what         TEXT NOT NULL,                    -- "Oil change": matched against the service log
    every_miles  INTEGER,
    every_months INTEGER
);
