-- Tables of the Subscriptions add-on (made when it's added; safe to run every start)
CREATE TABLE IF NOT EXISTS subscription_marks (
    key        TEXT PRIMARY KEY,           -- the payee, as found
    name       TEXT NOT NULL DEFAULT '',   -- your name for it
    status     TEXT NOT NULL DEFAULT '',   -- '' | 'keep' | 'cancel' (meaning to) | 'cancelled' | 'not' (not a subscription)
    trial_ends DATE,
    note       TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
