-- Tables of the Resumes add-on (made when it's added; safe to run every start)
-- Resumes are found among the documents; these are your corrections: whose it is, resume or cover
-- letter, the current one, or not a resume at all. A document OneNAS missed can be added the same way.
CREATE TABLE IF NOT EXISTS resume_marks (
    item_id  BIGINT PRIMARY KEY,
    person   TEXT,
    kind     TEXT,                               -- resume or cover
    current  BOOLEAN NOT NULL DEFAULT false,
    hidden   BOOLEAN NOT NULL DEFAULT false,     -- not a resume
    added    BOOLEAN NOT NULL DEFAULT false      -- added by hand
);
CREATE TABLE IF NOT EXISTS job_apps (
    id           BIGSERIAL PRIMARY KEY,
    company      TEXT NOT NULL,
    role         TEXT NOT NULL DEFAULT '',
    link         TEXT NOT NULL DEFAULT '',
    person       TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'applied',   -- saved, applied, interview, offer, rejected, withdrawn
    applied_on   DATE,
    interview_on DATE,
    follow_up    DATE,
    resume_id    BIGINT,
    cover_id     BIGINT,
    contact      TEXT NOT NULL DEFAULT '',
    notes        TEXT NOT NULL DEFAULT '',
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
