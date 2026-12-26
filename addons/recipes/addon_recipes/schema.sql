-- Tables of the Recipes add-on (made when it's added; safe to run every start)
CREATE TABLE IF NOT EXISTS recipes (
    id          BIGSERIAL PRIMARY KEY,
    item_id     BIGINT UNIQUE,                 -- the document or photo it was read from
    title       TEXT NOT NULL,
    ingredients TEXT[] NOT NULL DEFAULT '{}',
    steps       TEXT NOT NULL DEFAULT '',
    tags        TEXT[] NOT NULL DEFAULT '{}',
    minutes     INTEGER,
    servings    INTEGER,
    notes       TEXT NOT NULL DEFAULT '',
    hidden      BOOLEAN NOT NULL DEFAULT false, -- "not a recipe": found, but you said no
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS meal_plan (
    day       DATE NOT NULL,
    slot      TEXT NOT NULL,                   -- breakfast, lunch, dinner
    recipe_id BIGINT NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
    PRIMARY KEY (day, slot)
);
ALTER TABLE items ADD COLUMN IF NOT EXISTS recipe_checked BOOLEAN NOT NULL DEFAULT false;
-- A recipe that was read from a file is for those who may see that file, also when it's gone (app/onenas/schema.sql)
SELECT keep_where_from('recipes');
