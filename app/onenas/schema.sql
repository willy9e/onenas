CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS fuzzystrmatch;

CREATE OR REPLACE FUNCTION tags_text(text[]) RETURNS text
LANGUAGE sql IMMUTABLE AS $$ SELECT coalesce(array_to_string($1, ' '), '') $$;

CREATE TABLE IF NOT EXISTS items (
    id            BIGSERIAL PRIMARY KEY,
    path          TEXT NOT NULL,                    -- relative to DATA_ROOT (the NAS folder)
    name          TEXT NOT NULL,
    ext           TEXT,
    size          BIGINT,
    mtime         TIMESTAMPTZ,
    hash          TEXT,
    mime          TEXT,
    text_content  TEXT,
    meta          JSONB,
    summary       TEXT,
    category      TEXT,
    tags          TEXT[] NOT NULL DEFAULT '{}',
    embedding     vector({EMBED_DIM}),
    status        TEXT NOT NULL DEFAULT 'new',      -- new | extracted | done | error
    error         TEXT,
    seen_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    tsv tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('english', coalesce(name, '')), 'A') ||
        setweight(to_tsvector('english', coalesce(summary, '') || ' ' || tags_text(tags)), 'B') ||
        setweight(to_tsvector('english', left(coalesce(text_content, ''), 200000)), 'C')
    ) STORED,
    UNIQUE (path)
);

CREATE INDEX IF NOT EXISTS items_tsv_idx      ON items USING gin (tsv);
CREATE INDEX IF NOT EXISTS items_status_idx   ON items (status);
CREATE INDEX IF NOT EXISTS items_hash_idx     ON items (hash);
CREATE INDEX IF NOT EXISTS items_category_idx ON items (category);
CREATE INDEX IF NOT EXISTS items_embed_idx    ON items USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS suggestions (
    id          BIGSERIAL PRIMARY KEY,
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    from_path   TEXT NOT NULL,
    to_path     TEXT NOT NULL,
    reason      TEXT,
    confidence  REAL,
    status      TEXT NOT NULL DEFAULT 'pending',    -- pending | approved | rejected | failed
    error       TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at  TIMESTAMPTZ
);
-- What films.py found: "movie" or "show". folder: from_path and to_path are a whole folder's, and item_id is the biggest video in it
ALTER TABLE suggestions ADD COLUMN IF NOT EXISTS folder BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE suggestions ADD COLUMN IF NOT EXISTS found TEXT;
CREATE INDEX IF NOT EXISTS suggestions_status_idx ON suggestions (status);
CREATE INDEX IF NOT EXISTS suggestions_item_idx ON suggestions (item_id);   -- they go with their file into the Trash, and come back with it: for each file of a folder

CREATE TABLE IF NOT EXISTS moves (
    id             BIGSERIAL PRIMARY KEY,
    suggestion_id  BIGINT REFERENCES suggestions(id) ON DELETE SET NULL,
    item_id        BIGINT,
    from_path      TEXT NOT NULL,
    to_path        TEXT NOT NULL,
    moved_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    undone_at      TIMESTAMPTZ
);

ALTER TABLE moves ADD COLUMN IF NOT EXISTS folder BOOLEAN NOT NULL DEFAULT false;   -- a whole folder that Review filed (item_id is empty)
ALTER TABLE moves ADD COLUMN IF NOT EXISTS batch TEXT;   -- one bulk rename's moves share it
CREATE INDEX IF NOT EXISTS moves_to_path_idx ON moves (to_path);   -- has anything been moved here before? (organize.trash_place)
CREATE INDEX IF NOT EXISTS moves_suggestion_idx ON moves (suggestion_id) WHERE suggestion_id IS NOT NULL;   -- the move of a decision: for each one in Review's history

CREATE TABLE IF NOT EXISTS state (
    key    TEXT PRIMARY KEY,
    value  TEXT
);

-- ---- manual edits, kinds, rules, saved searches ----
ALTER TABLE items ADD COLUMN IF NOT EXISTS locked BOOLEAN NOT NULL DEFAULT false;
-- New file types (RAW, 3D, design, …); rebuild 'kind' once if it predates them
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'items' AND column_name = 'kind'
             AND generation_expression NOT LIKE '%.jxl%') THEN   -- marker: the newest list (0.17: AVIF, JPEG XL...)
    ALTER TABLE items DROP COLUMN kind;
  END IF;
END $$;
ALTER TABLE items ADD COLUMN IF NOT EXISTS kind TEXT GENERATED ALWAYS AS (
    CASE
      WHEN ext IN ('.jpg','.jpeg','.jpe','.jfif','.png','.apng','.heic','.heif','.hif','.heics','.avif','.avifs','.jxl','.gif','.webp','.tif','.tiff','.bmp','.dib','.ico','.tga','.qoi','.jp2','.j2k','.svg','.arw','.srf','.sr2','.cr3','.cr2','.crw','.nef','.nrw','.raf','.orf','.ori','.rw2','.raw','.pef','.ptx','.rwl','.dng','.srw','.3fr','.fff','.iiq','.mos','.mef','.x3f','.dcr','.kdc','.dcs','.mrw','.erf','.gpr') THEN 'image'
      WHEN ext IN ('.mp4','.mov','.m4v','.mkv','.avi','.wmv','.webm','.mts','.m2ts','.3gp','.3g2','.mpg','.mpeg','.mpe','.m1v','.m2v','.mpv','.flv','.f4v','.vob','.ogv','.ogm','.mxf','.asf','.divx','.xvid','.dv','.rm','.rmvb','.qt','.mod','.tod','.wtv','.insv','.lrv','.360','.hevc','.h264','.y4m','.avchd') THEN 'video'
      WHEN ext IN ('.mp3','.m4a','.m4b','.flac','.wav','.aac','.ogg','.opus','.wma','.aiff','.alac') THEN 'audio'
      WHEN ext IN ('.3mf','.stl','.obj','.step','.stp','.gcode','.bgcode') THEN 'model3d'
      WHEN ext IN ('.psd','.psb','.ai','.afdesign','.afphoto','.afpub','.sketch') THEN 'design'
      WHEN ext IN ('.epub','.mobi','.azw','.azw3') THEN 'ebook'
      WHEN ext = '.ics' THEN 'calendar'
      WHEN ext = '.vcf' THEN 'contact'
      WHEN ext IN ('.gpx','.kml','.kmz') THEN 'track'
      WHEN ext IN ('.ofx','.qfx','.qbo') THEN 'finance'
      WHEN ext IN ('.mbox','.pst','.ost') THEN 'email'
      WHEN ext = '.xmp' THEN 'sidecar'
      WHEN ext = '.pdf' THEN 'pdf'
      WHEN ext IN ('.doc','.docx','.odt','.rtf','.txt','.md','.pages') THEN 'document'
      WHEN ext IN ('.xls','.xlsx','.xlsm','.csv','.tsv','.ods','.numbers') THEN 'spreadsheet'
      WHEN ext IN ('.ppt','.pptx','.key','.odp') THEN 'presentation'
      WHEN ext IN ('.zip','.rar','.7z','.tar','.gz','.tgz','.bz2','.xz','.dmg','.iso') THEN 'archive'
      WHEN ext IN ('.py','.js','.ts','.json','.yaml','.yml','.html','.css','.sh','.sql','.go','.rs','.java','.c','.cpp','.h','.swift','.toml','.ini') THEN 'code'
      WHEN ext IN ('.eml','.msg') THEN 'email'
      ELSE 'other'
    END) STORED;
CREATE INDEX IF NOT EXISTS items_path_prefix_idx ON items (path text_pattern_ops);
CREATE INDEX IF NOT EXISTS items_mtime_idx ON items (mtime);
CREATE INDEX IF NOT EXISTS items_size_idx ON items (size);
CREATE INDEX IF NOT EXISTS items_kind_idx ON items (kind);
CREATE INDEX IF NOT EXISTS items_tags_idx ON items USING gin (tags);

CREATE TABLE IF NOT EXISTS rules (
    id            BIGSERIAL PRIMARY KEY,
    name          TEXT NOT NULL,
    enabled       BOOLEAN NOT NULL DEFAULT true,
    field         TEXT NOT NULL DEFAULT 'any',       -- name | path | text | any
    match_type    TEXT NOT NULL DEFAULT 'contains',  -- contains | regex | ext
    pattern       TEXT NOT NULL,
    set_category  TEXT,
    add_tags      TEXT[] NOT NULL DEFAULT '{}',
    target_folder TEXT,
    priority      INT NOT NULL DEFAULT 100,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS saved_searches (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    params      JSONB NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---- key details, vision OCR, settings ----
ALTER TABLE items ADD COLUMN IF NOT EXISTS title TEXT;
ALTER TABLE items ADD COLUMN IF NOT EXISTS doc_type TEXT;
ALTER TABLE items ADD COLUMN IF NOT EXISTS correspondent TEXT;
ALTER TABLE items ADD COLUMN IF NOT EXISTS amount NUMERIC(14,2);
ALTER TABLE items ADD COLUMN IF NOT EXISTS doc_date DATE;
ALTER TABLE items ADD COLUMN IF NOT EXISTS expires DATE;
ALTER TABLE items ADD COLUMN IF NOT EXISTS ocr_source TEXT;
ALTER TABLE items ADD COLUMN IF NOT EXISTS vision_requested BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE items ADD COLUMN IF NOT EXISTS meta_tsv tsvector GENERATED ALWAYS AS (
    to_tsvector('english', coalesce(title, '') || ' ' || coalesce(correspondent, '') || ' ' || coalesce(doc_type, ''))
) STORED;
CREATE INDEX IF NOT EXISTS items_meta_tsv_idx ON items USING gin (meta_tsv);
CREATE INDEX IF NOT EXISTS items_expires_idx ON items (expires) WHERE expires IS NOT NULL;
CREATE INDEX IF NOT EXISTS items_doc_type_idx ON items (doc_type);
CREATE INDEX IF NOT EXISTS items_correspondent_idx ON items (correspondent);

CREATE TABLE IF NOT EXISTS settings (
    key         TEXT PRIMARY KEY,
    value       JSONB NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---- inbox, email import, searchable PDFs ----
ALTER TABLE items ADD COLUMN IF NOT EXISTS ocr_state TEXT;   -- queued | done | skipped | failed
ALTER TABLE items ADD COLUMN IF NOT EXISTS ocr_error TEXT;
CREATE INDEX IF NOT EXISTS items_ocr_queue_idx ON items (id) WHERE ocr_state = 'queued';

-- Files the intake has already looked at (so failures aren't retried forever)
CREATE TABLE IF NOT EXISTS intake_seen (
    path    TEXT PRIMARY KEY,
    size    BIGINT,
    mtime   DOUBLE PRECISION,
    result  TEXT,
    at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Emails whose attachments were imported
CREATE TABLE IF NOT EXISTS mail_imports (
    message_id  TEXT PRIMARY KEY,
    sender      TEXT,
    subject     TEXT,
    files       JSONB NOT NULL DEFAULT '[]',
    at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Searchable-PDF conversions (original kept in _originals/)
CREATE TABLE IF NOT EXISTS conversions (
    id        BIGSERIAL PRIMARY KEY,
    item_id   BIGINT,
    path      TEXT NOT NULL,
    original  TEXT NOT NULL,
    at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    restored_at TIMESTAMPTZ
);
ALTER TABLE conversions ADD COLUMN IF NOT EXISTS size BIGINT;     -- of the searchable copy, which another file can take the name of later (NULL: from before this was kept)

-- ---- camera RAW files are photos; retry the ones that failed as "documents", once ----
-- (It used to run on every start, so a RAW file that really can't be read was retried forever.)
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_raw_v07') THEN
    UPDATE items SET status = 'new', error = NULL
     WHERE status = 'error' AND ext IN ('.arw','.srf','.sr2','.cr3','.cr2','.crw','.nef','.nrw','.raf','.orf','.ori','.rw2','.raw','.pef','.ptx','.rwl','.dng','.srw','.3fr','.fff','.iiq','.mos','.mef','.x3f','.dcr','.kdc','.dcs','.mrw','.erf','.gpr');
    INSERT INTO state (key, value) VALUES ('migrated_raw_v07', '1');
  END IF;
END $$;

-- ---- analytics (one row per day: used space on the volume) ----
CREATE TABLE IF NOT EXISTS storage_history (
    day    DATE PRIMARY KEY,
    used   BIGINT NOT NULL,
    total  BIGINT NOT NULL,
    files  BIGINT
);

-- ---- read files of newly supported types again, once (3D, video, audio, calendar, …) ----
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_formats_v09') THEN
    UPDATE items SET status = 'new' WHERE status IN ('done', 'extracted', 'error') AND ext IN (
      '.3mf','.stl','.obj','.step','.stp','.gcode','.bgcode','.xmp','.mp4','.mov','.m4v','.mkv','.avi','.wmv','.webm',
      '.mts','.m2ts','.3gp','.mp3','.m4a','.flac','.wav','.aac','.ogg','.opus','.wma','.aiff','.ics','.vcf','.psd','.psb',
      '.afdesign','.afphoto','.afpub','.sketch','.epub','.gpx','.kml','.kmz','.ofx','.qfx','.qbo','.mbox','.pst','.ost');
    INSERT INTO state (key, value) VALUES ('migrated_formats_v09', '1');
  END IF;
END $$;

-- ---- connections ----
ALTER TABLE items ADD COLUMN IF NOT EXISTS transcript_state TEXT;   -- done | skipped | failed
CREATE TABLE IF NOT EXISTS photo_captions (
    asset_id  TEXT PRIMARY KEY,
    caption   TEXT NOT NULL,
    type      TEXT,
    taken     TEXT,
    at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    tsv       tsvector GENERATED ALWAYS AS (to_tsvector('english', caption)) STORED
);
CREATE INDEX IF NOT EXISTS photo_captions_tsv_idx ON photo_captions USING gin (tsv);
-- Those of Immich's photos that couldn't be described when it was their turn: Immich had no preview of one, or the AI
-- no words for it. They're tried again later (media_text.AGAIN), and the others don't wait for them.
CREATE TABLE IF NOT EXISTS photo_captions_aside (
    asset_id  TEXT PRIMARY KEY,
    type      TEXT,
    taken     TEXT,
    at        TIMESTAMPTZ NOT NULL DEFAULT now(),       -- when it was set aside
    tried     TIMESTAMPTZ NOT NULL DEFAULT now()        -- when it was last tried
);
CREATE TABLE IF NOT EXISTS notify_log (
    key   TEXT PRIMARY KEY,
    at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---- typo-tolerant search (word list) and reading inside zip files ----
CREATE TABLE IF NOT EXISTS search_words (
    word  TEXT PRIMARY KEY,
    ndoc  INT NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS search_words_trgm_idx ON search_words USING gin (word gin_trgm_ops);
CREATE INDEX IF NOT EXISTS items_updated_idx ON items (updated_at, id);
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_zip_v011') THEN
    UPDATE items SET status = 'new' WHERE status IN ('done', 'extracted', 'error') AND lower(ext) = '.zip';
    INSERT INTO state (key, value) VALUES ('migrated_zip_v011', '1');
  END IF;
END $$;

-- ---- a password is required; sign-ins are server-side sessions ----
-- Only a SHA-256 of each session token is stored, so a copy of the database can't be used to sign in.
CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen   TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_expires_idx ON sessions (expires_at);
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS ip TEXT;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS agent TEXT;

-- ---- what happened, and from where: sign-ins, downloads, moves, settings (kept a year) ----
CREATE TABLE IF NOT EXISTS activity (
    id      BIGSERIAL PRIMARY KEY,
    at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind    TEXT NOT NULL,          -- signin | signin_failed | signout | security | download | move | delete | settings | system
    detail  TEXT NOT NULL DEFAULT '',
    ip      TEXT,
    agent   TEXT
);
CREATE INDEX IF NOT EXISTS activity_at_idx ON activity (at DESC);

-- ---- music: playlists, and where you stopped in long audio (audiobooks, podcasts) ----
CREATE TABLE IF NOT EXISTS playlists (
    id         BIGSERIAL PRIMARY KEY,
    name       TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS playlist_items (
    playlist_id BIGINT NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    pos         INT NOT NULL,
    PRIMARY KEY (playlist_id, item_id)
);
CREATE TABLE IF NOT EXISTS play_positions (
    item_id    BIGINT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    position   REAL NOT NULL,
    duration   REAL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---- audiobooks (.m4b) are audio now: read their tags once ----
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_m4b_v06') THEN
    UPDATE items SET status = 'new' WHERE ext = '.m4b';
    INSERT INTO state (key, value) VALUES ('migrated_m4b_v06', '1');
  END IF;
END $$;

-- ---- every indexed file is on the NAS: drop the `source` column left from the old
-- paperless connector (it was always 'nas'), and `external_url`, which nothing wrote ----
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_drop_source_v012') THEN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'items' AND column_name = 'source') THEN
      DELETE FROM items WHERE source <> 'nas';
      ALTER TABLE items DROP CONSTRAINT IF EXISTS items_source_path_key;
      ALTER TABLE items DROP COLUMN source;
    END IF;
    ALTER TABLE items DROP COLUMN IF EXISTS external_url;
    INSERT INTO state (key, value) VALUES ('migrated_drop_source_v012', '1');
  END IF;
END $$;
CREATE UNIQUE INDEX IF NOT EXISTS items_path_key ON items (path);

-- ---- every common video format is a video (thumbnails, length, playback); read those once ----
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_video_exts_v02') THEN
    UPDATE items SET status = 'new', error = NULL
     WHERE ext IN ('.3g2','.mpg','.mpeg','.mpe','.m1v','.m2v','.mpv','.flv','.f4v','.vob','.ogv','.ogm','.mxf','.asf',
                   '.divx','.xvid','.dv','.rm','.rmvb','.qt','.mod','.tod','.wtv','.insv','.lrv','.360','.hevc','.h264',
                   '.y4m','.avchd') AND status IN ('done', 'extracted', 'error');
    INSERT INTO state (key, value) VALUES ('migrated_video_exts_v02', '1');
  END IF;
END $$;

-- ---- 0.8: watched searches, share links, more accounts, passkeys ----
ALTER TABLE saved_searches ADD COLUMN IF NOT EXISTS watch BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE saved_searches ADD COLUMN IF NOT EXISTS watch_last_id BIGINT;

-- Links that open one file or folder without signing in, until they expire or are turned off
CREATE TABLE IF NOT EXISTS shares (
    id          BIGSERIAL PRIMARY KEY,
    token       TEXT NOT NULL UNIQUE,
    path        TEXT NOT NULL,
    is_dir      BOOLEAN NOT NULL DEFAULT false,
    note        TEXT NOT NULL DEFAULT '',
    download    BOOLEAN NOT NULL DEFAULT true,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by  TEXT NOT NULL DEFAULT '',
    expires_at  TIMESTAMPTZ,
    revoked_at  TIMESTAMPTZ,
    views       INT NOT NULL DEFAULT 0,
    last_used   TIMESTAMPTZ
);

-- People other than the owner (whose password is in settings) who can sign in
CREATE TABLE IF NOT EXISTS users (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    pw_hash     TEXT NOT NULL,
    role        TEXT NOT NULL DEFAULT 'viewer',      -- viewer | editor
    folders     TEXT[] NOT NULL DEFAULT '{}',        -- empty = every folder
    disabled    BOOLEAN NOT NULL DEFAULT false,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_login  TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS users_name_key ON users (lower(name));
-- What counts since 0.28 (rights.py). `role` and `disabled` above are what an older OneNAS goes by, kept in step (accounts.reconcile)
ALTER TABLE users ADD COLUMN IF NOT EXISTS display TEXT NOT NULL DEFAULT '';           -- shown for the name one signs in with, when there is one
ALTER TABLE users ADD COLUMN IF NOT EXISTS level TEXT;                                 -- viewer | contributor | editor | admin; NULL: made by an older OneNAS
ALTER TABLE users ADD COLUMN IF NOT EXISTS rights TEXT[] NOT NULL DEFAULT '{}';        -- rights.RIGHTS
ALTER TABLE users ADD COLUMN IF NOT EXISTS ends_on DATE;                               -- its last day
ALTER TABLE users ADD COLUMN IF NOT EXISTS turned_off BOOLEAN NOT NULL DEFAULT false;
-- An Admin's two-step sign-in (twofa.py); the owner's is among the settings
ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_secret TEXT NOT NULL DEFAULT '';
ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_recovery TEXT[] NOT NULL DEFAULT '{}';
ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_last BIGINT NOT NULL DEFAULT 0;        -- the last code that was used
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS user_id BIGINT REFERENCES users(id) ON DELETE CASCADE;
ALTER TABLE activity ADD COLUMN IF NOT EXISTS who TEXT NOT NULL DEFAULT '';

-- Passkeys (Face ID, Touch ID, Windows Hello, a security key); only work over https
CREATE TABLE IF NOT EXISTS passkeys (
    id            BIGSERIAL PRIMARY KEY,
    user_id       BIGINT REFERENCES users(id) ON DELETE CASCADE,   -- NULL = the owner
    cred_id       TEXT NOT NULL UNIQUE,
    public_key    TEXT NOT NULL,
    sign_count    BIGINT NOT NULL DEFAULT 0,
    rp_id         TEXT NOT NULL,
    name          TEXT NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used     TIMESTAMPTZ
);

-- Sign-in alerts are on by default for installs that chose their alerts before they existed
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_signin_alert_v08') THEN
    UPDATE settings SET value = value || '["signin"]'::jsonb
     WHERE key = 'notify_events' AND jsonb_typeof(value) = 'array' AND NOT value ? 'signin';
    INSERT INTO state (key, value) VALUES ('migrated_signin_alert_v08', '1');
  END IF;
END $$;

-- ---- 0.10: similar photos, locked folders ----
ALTER TABLE items ADD COLUMN IF NOT EXISTS phash BIGINT;     -- what a photo looks like, for near-duplicates
ALTER TABLE items ADD COLUMN IF NOT EXISTS sharp REAL;       -- how sharp it is, to pick the best of a burst
CREATE INDEX IF NOT EXISTS items_phash_idx ON items (phash) WHERE phash IS NOT NULL;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS unlocked_until TIMESTAMPTZ;
ALTER TABLE items ADD COLUMN IF NOT EXISTS px INTEGER;                       -- width × height, for the best of a burst
ALTER TABLE items ADD COLUMN IF NOT EXISTS expiry_checked BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE items ADD COLUMN IF NOT EXISTS added_at TIMESTAMPTZ;     -- when OneNAS first saw it (NULL for files from before 0.10)
ALTER TABLE items ALTER COLUMN added_at SET DEFAULT now();

-- The bit-rot check: when each file's contents were last confirmed unchanged, and what it found
ALTER TABLE items ADD COLUMN IF NOT EXISTS verified_at TIMESTAMPTZ;
ALTER TABLE items ADD COLUMN IF NOT EXISTS verify_tried TIMESTAMPTZ;     -- when it last couldn't be checked, or didn't match: it's looked at again a day later
CREATE TABLE IF NOT EXISTS integrity_issues (
    id        BIGSERIAL PRIMARY KEY,
    item_id   BIGINT REFERENCES items(id) ON DELETE CASCADE,
    path      TEXT NOT NULL,
    expected  TEXT NOT NULL,                 -- the checksum from when it was read
    found     TEXT NOT NULL,                 -- the checksum now, with the same size and date ('': it couldn't be read at all)
    size      BIGINT,
    found_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved  TEXT,                          -- 'restored', 'accepted' (you changed it), 'sound' (the check found it as it was again) or 'gone'
    resolved_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS integrity_open_idx ON integrity_issues (item_id) WHERE resolved IS NULL;

-- Earlier versions of documents (the copies are in .onenas-versions/ on the share, stored once per content)
CREATE TABLE IF NOT EXISTS file_versions (
    id        BIGSERIAL PRIMARY KEY,
    item_id   BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    hash      TEXT NOT NULL,
    size      BIGINT NOT NULL,
    mtime     TIMESTAMPTZ,                  -- the file's date when this version was saved
    saved_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (item_id, hash)
);
CREATE INDEX IF NOT EXISTS file_versions_hash_idx ON file_versions (hash);

-- 0.14: tidy names, file changes, photo text
ALTER TABLE items ADD COLUMN IF NOT EXISTS tidy_checked BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE items ADD COLUMN IF NOT EXISTS photo_text_checked BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE items ADD COLUMN IF NOT EXISTS changed_at TIMESTAMPTZ;     -- when the scanner last saw its size or date change
CREATE TABLE IF NOT EXISTS file_events (
    id      BIGSERIAL PRIMARY KEY,
    at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind    TEXT NOT NULL,                -- added, changed, deleted, moved
    path    TEXT NOT NULL,
    to_path TEXT,                         -- moved: where it went
    size    BIGINT
);
CREATE INDEX IF NOT EXISTS file_events_at_idx ON file_events (at DESC);
CREATE TABLE IF NOT EXISTS ask_actions (
    id         BIGSERIAL PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    request    TEXT NOT NULL,
    kind       TEXT NOT NULL,             -- move, tag, category
    target     TEXT NOT NULL,
    items      JSONB NOT NULL,            -- [{id, path, before}] what it changed, to undo
    batch      TEXT,                      -- the moves' batch id
    undone_at  TIMESTAMPTZ
);

-- 0.16: each drive's readings by day (Status → a drive), to see whether they're growing
CREATE TABLE IF NOT EXISTS drive_history (
    key           TEXT NOT NULL,           -- the drive's serial number
    day           DATE NOT NULL,
    temp          INTEGER,
    hours         INTEGER,
    reallocated   BIGINT,
    pending       BIGINT,
    uncorrectable BIGINT,
    wear          INTEGER,
    written       BIGINT,                  -- bytes written over its life
    PRIMARY KEY (key, day)
);

-- 0.17: each account's interface options (prefs.py); who = owner, user:<id>, or lock:user:<id>
-- for what the owner locked on another account
CREATE TABLE IF NOT EXISTS ui_prefs (
    who        TEXT PRIMARY KEY,
    prefs      JSONB NOT NULL DEFAULT '{}',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 0.17: photos and videos with nudity or sexual content (sensitive.py). NULL: not checked yet.
-- sensitive_by: ai, or you (marked by hand, which the AI never overrides); unreadable (it couldn't be looked at);
-- changed (marked, and saved over since: it's asked about again, and stays marked until it has been)
ALTER TABLE items ADD COLUMN IF NOT EXISTS sensitive BOOLEAN;
ALTER TABLE items ADD COLUMN IF NOT EXISTS sensitive_by TEXT;
CREATE INDEX IF NOT EXISTS items_sensitive_idx ON items (id) WHERE sensitive;
CREATE TABLE IF NOT EXISTS immich_sensitive (
    asset_id   TEXT PRIMARY KEY,
    sensitive  BOOLEAN NOT NULL,
    by         TEXT NOT NULL DEFAULT 'ai',      -- ai, or you
    at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 0.18: the Home counts read this small index instead of the table (routes/status.py _counts)
CREATE INDEX IF NOT EXISTS items_counts_idx ON items (kind, category, status) INCLUDE (size);
-- 0.18: one folder's files (routes/search.py PARENT), and name/path/title matches while typing
CREATE INDEX IF NOT EXISTS items_parent_idx ON items ((CASE WHEN strpos(path, '/') > 0 THEN regexp_replace(path, '/[^/]*$', '') ELSE '' END));
CREATE INDEX IF NOT EXISTS items_name_trgm_idx ON items USING gin (name gin_trgm_ops);
CREATE INDEX IF NOT EXISTS items_path_trgm_idx ON items USING gin (path gin_trgm_ops);
CREATE INDEX IF NOT EXISTS items_title_trgm_idx ON items USING gin (title gin_trgm_ops);
-- "newest" and "largest" sort with NULLs last, which the plain indexes can't serve backwards
CREATE INDEX IF NOT EXISTS items_mtime_desc_idx ON items (mtime DESC NULLS LAST);
CREATE INDEX IF NOT EXISTS items_size_desc_idx ON items (size DESC NULLS LAST);
-- 0.18: a counter that moves with every change to items, so totals worked out from the whole
-- library can be kept until it moves (memo.py)
CREATE SEQUENCE IF NOT EXISTS items_changes;
CREATE OR REPLACE FUNCTION items_changed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN PERFORM nextval('items_changes'); RETURN NULL; END $$;
DROP TRIGGER IF EXISTS items_changed_trg ON items;
CREATE TRIGGER items_changed_trg AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON items
    FOR EACH STATEMENT EXECUTE FUNCTION items_changed();
CREATE INDEX IF NOT EXISTS items_hash_size_idx ON items (hash) INCLUDE (size) WHERE hash IS NOT NULL AND size > 0;

-- 0.18: People (faces.py): the faces in photos, grouped by person
ALTER TABLE items ADD COLUMN IF NOT EXISTS faces_checked BOOLEAN NOT NULL DEFAULT false;
CREATE INDEX IF NOT EXISTS items_faces_todo_idx ON items (id) WHERE kind = 'image' AND NOT faces_checked;
CREATE TABLE IF NOT EXISTS people (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT,
    hidden      BOOLEAN NOT NULL DEFAULT false,
    cover_face  BIGINT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS faces (
    id          BIGSERIAL PRIMARY KEY,
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    box         REAL[] NOT NULL,                  -- x, y, width, height, as fractions of the photo
    score       REAL,
    embedding   vector(128) NOT NULL,
    person_id   BIGINT REFERENCES people(id) ON DELETE SET NULL,
    manual      BOOLEAN NOT NULL DEFAULT false,   -- someone set its person by hand
    rejected    BOOLEAN NOT NULL DEFAULT false    -- not a face, or not anyone to group
);
CREATE INDEX IF NOT EXISTS faces_item_idx ON faces (item_id);
CREATE INDEX IF NOT EXISTS faces_person_idx ON faces (person_id);
CREATE INDEX IF NOT EXISTS faces_embed_idx ON faces USING hnsw (embedding vector_cosine_ops);

-- 0.18: albums (picked or smart) and sharing between accounts (albums.py)
CREATE TABLE IF NOT EXISTS albums (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    owner       TEXT NOT NULL,                    -- owner | user:<id>
    smart       JSONB,                            -- a saved search, for a smart album
    cover       BIGINT,
    others_add  BOOLEAN NOT NULL DEFAULT false,   -- those it's shared with may add to it
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS album_items (
    album_id    BIGINT NOT NULL REFERENCES albums(id) ON DELETE CASCADE,
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    added_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (album_id, item_id)
);
CREATE INDEX IF NOT EXISTS album_items_item_idx ON album_items (item_id);
CREATE TABLE IF NOT EXISTS album_shares (
    album_id    BIGINT NOT NULL REFERENCES albums(id) ON DELETE CASCADE,
    user_id     BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (album_id, user_id)
);
CREATE TABLE IF NOT EXISTS folder_shares (
    id          BIGSERIAL PRIMARY KEY,
    path        TEXT NOT NULL,
    user_id     BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    from_who    TEXT NOT NULL,                    -- owner | user:<id>
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (path, user_id)
);

-- 0.19: how many each background job finished, by ten minutes (tasks.py)
CREATE TABLE IF NOT EXISTS task_counts (
    key   TEXT NOT NULL,
    slot  TIMESTAMPTZ NOT NULL,
    n     BIGINT NOT NULL,
    at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (key, slot)
);

-- 0.20: photos by what's in them (pictures.py); NULL embedding: it couldn't be read
CREATE TABLE IF NOT EXISTS image_vectors (
    item_id    BIGINT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    embedding  vector(512),
    mtime      TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS image_vectors_idx ON image_vectors USING hnsw (embedding vector_cosine_ops);

-- 0.20: links that let someone without an account add files to one folder (uploads.py)
CREATE TABLE IF NOT EXISTS upload_links (
    id          BIGSERIAL PRIMARY KEY,
    token       TEXT NOT NULL UNIQUE,
    folder      TEXT NOT NULL,
    title       TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    ask_name    BOOLEAN NOT NULL DEFAULT true,
    max_bytes   BIGINT NOT NULL,
    expires_at  TIMESTAMPTZ NOT NULL,
    created_by  TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked_at  TIMESTAMPTZ,
    files       INT NOT NULL DEFAULT 0,
    bytes       BIGINT NOT NULL DEFAULT 0,
    last_used   TIMESTAMPTZ
);
-- 0.20: phones and other devices that may send files here (phone.py)
CREATE TABLE IF NOT EXISTS device_keys (
    id          BIGSERIAL PRIMARY KEY,
    who         TEXT NOT NULL,                    -- owner | user:<id>
    name        TEXT NOT NULL,
    folder      TEXT NOT NULL,
    key_hash    TEXT NOT NULL UNIQUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used   TIMESTAMPTZ,
    files       INT NOT NULL DEFAULT 0
);
-- What each of them sent within the last day: a second try of the same send, because the answer got lost, is known by it
CREATE TABLE IF NOT EXISTS device_sent (
    device      BIGINT NOT NULL,                  -- of device_keys
    want        TEXT NOT NULL,                    -- where it was to go: its folder, a slash, and the name it was sent with, if any
    size        BIGINT NOT NULL,
    hash        TEXT NOT NULL,                    -- sha256 of every byte
    mtime       BIGINT NOT NULL,                  -- of the file it became, in nanoseconds
    item_id     BIGINT NOT NULL,                  -- that file, wherever it is by now
    at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS device_sent_idx ON device_sent (device, hash);

-- 0.20: "when this arrives, do that" (automations.py)
CREATE TABLE IF NOT EXISTS automations (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    enabled     BOOLEAN NOT NULL DEFAULT true,
    match       JSONB NOT NULL,                   -- {field, match_type, pattern, folder, category}
    actions     JSONB NOT NULL,                   -- {folder, category, add_tags, remind_before, remind_after, note, notify}
    since       TIMESTAMPTZ NOT NULL DEFAULT now(),   -- files that arrived after this
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS automation_runs (
    automation_id BIGINT NOT NULL REFERENCES automations(id) ON DELETE CASCADE,
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    matched     BOOLEAN NOT NULL,
    said        TEXT NOT NULL DEFAULT '',
    at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (automation_id, item_id)
);
CREATE INDEX IF NOT EXISTS automation_runs_item_idx ON automation_runs (item_id);
CREATE INDEX IF NOT EXISTS automation_runs_at_idx ON automation_runs (automation_id, at DESC) WHERE matched;
CREATE TABLE IF NOT EXISTS reminders (
    id          BIGSERIAL PRIMARY KEY,
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    text        TEXT NOT NULL DEFAULT '',
    on_date     DATE,                             -- a day, or...
    before_days INT,                              -- ...this many days before the file's end date
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    sent_at     TIMESTAMPTZ,
    dismissed   BOOLEAN NOT NULL DEFAULT false
);
CREATE INDEX IF NOT EXISTS reminders_item_idx ON reminders (item_id);

-- 0.20: the Library (library.py)
CREATE TABLE IF NOT EXISTS library (
    item_id     BIGINT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,                    -- movie | episode | book | audiobook
    path        TEXT NOT NULL,                    -- as it was when sorted: a moved file is sorted again
    mtime       TIMESTAMPTZ,
    title       TEXT NOT NULL,
    year        INT,
    series      TEXT,                             -- the show, or the book series
    season      INT,
    episode     NUMERIC,
    author      TEXT,
    grp         TEXT NOT NULL,                    -- the movie, show, book or audiobook this file belongs to
    overview    TEXT,
    genres      TEXT[] NOT NULL DEFAULT '{}',
    rating      REAL,
    duration    REAL,
    cover       TEXT,                             -- a picture beside the file, or a downloaded poster's name
    looked_up   TIMESTAMPTZ,                      -- asked themoviedb.org
    added_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS library_kind_idx ON library (kind, grp);
CREATE TABLE IF NOT EXISTS library_progress (
    who         TEXT NOT NULL,                    -- owner | user:<id>
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    position    REAL NOT NULL DEFAULT 0,          -- seconds, or how far through a book (0 to 1)
    duration    REAL,
    place       TEXT NOT NULL DEFAULT '',         -- a book's chapter or page
    done        BOOLEAN NOT NULL DEFAULT false,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (who, item_id)
);

-- Add-ons were called "extras" in the code until 0.21.0. Their list is copied, not moved, so going
-- back to that version still finds it.
INSERT INTO state (key, value) SELECT 'addons' || substr(key, 7), value FROM state
 WHERE key IN ('extras', 'extras_pending', 'extras_adopted') ON CONFLICT (key) DO NOTHING;

-- 0.23: who read a file ("rules" or "ai"; one read by rules is read again once there's an AI), and photo tags
ALTER TABLE items ADD COLUMN IF NOT EXISTS read_by TEXT;
-- The Map asks for every file with a place: found through this, instead of by reading every file's details
CREATE INDEX IF NOT EXISTS items_geo_idx ON items (id) WHERE meta ? 'geo:lat' AND meta ? 'geo:long';
ALTER TABLE items ADD COLUMN IF NOT EXISTS tries SMALLINT NOT NULL DEFAULT 0;      -- times a failed file was tried again by itself (extract.retry_failed)
ALTER TABLE image_vectors ADD COLUMN IF NOT EXISTS tagged BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE image_vectors ADD COLUMN IF NOT EXISTS paper BOOLEAN;             -- could it be a paper, for the AI to read? (photo_tags.papers) NULL: not looked at
CREATE INDEX IF NOT EXISTS items_read_by_rules ON items (id) WHERE read_by = 'rules';

-- ---- the last warnings from each process, for Download diagnostics (keeplog.py; a few hundred lines) ----
CREATE TABLE IF NOT EXISTS log_lines (
    id    BIGSERIAL PRIMARY KEY,
    at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    proc  TEXT NOT NULL,
    level TEXT NOT NULL,
    name  TEXT NOT NULL,
    text  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS log_lines_proc_idx ON log_lines (proc, id DESC);

-- 0.23.14: PDFs that need a password (pdf_password.py): 'ask', 'skip' or 'open'. NULL: it doesn't need one.
ALTER TABLE items ADD COLUMN IF NOT EXISTS pdf_lock TEXT;
CREATE INDEX IF NOT EXISTS items_pdf_lock_idx ON items (id) WHERE pdf_lock = 'ask';
-- PDFs found locked while being made searchable, before that asked for their password: ask now, once
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'ocr_locked_asked') THEN
    UPDATE items SET pdf_lock = 'ask' WHERE ocr_state = 'failed' AND ocr_error = 'the PDF is password protected' AND pdf_lock IS NULL;
    INSERT INTO state (key, value) VALUES ('ocr_locked_asked', '1') ON CONFLICT DO NOTHING;
  END IF;
END $$;
-- They were errors before ("Command '['pdftoppm', ..."): done once more
UPDATE items SET status = 'extracted', error = NULL, tries = 0 WHERE status = 'error' AND error LIKE 'ai: Command%pdftoppm%';

-- ---- where each person stopped in an audiobook or a long recording (music.py) ----
-- It was one place for the whole household (play_positions). Those are copied, once and to everybody, so that nobody
-- loses theirs; the old table stays as it was, for going back to the version before.
CREATE TABLE IF NOT EXISTS listen_progress (
    who         TEXT NOT NULL,                    -- owner | user:<id>
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    position    REAL NOT NULL,                    -- seconds
    duration    REAL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (who, item_id)
);
CREATE INDEX IF NOT EXISTS listen_progress_item_idx ON listen_progress (item_id);
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_listen_progress') THEN
    INSERT INTO listen_progress (who, item_id, position, duration, updated_at)
      SELECT w.who, p.item_id, p.position, p.duration, p.updated_at FROM play_positions p,
             (SELECT 'owner' AS who UNION ALL SELECT 'user:' || id FROM users) w
      ON CONFLICT (who, item_id) DO NOTHING;
    INSERT INTO state (key, value) VALUES ('migrated_listen_progress', '1');
  END IF;
END $$;

-- ---- which files a watched search has told of (notify.watch_alerts), so that none is told of twice ----
-- Kept for as long as a file has to match. The file comes first in the key: a folder of thousands that goes looks for each.
CREATE TABLE IF NOT EXISTS watch_told (
    item_id     BIGINT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    search_id   BIGINT NOT NULL REFERENCES saved_searches(id) ON DELETE CASCADE,
    PRIMARY KEY (item_id, search_id)
);

-- ---- a Live Photo's video is as sensitive as its photo (sensitive.py) ----
-- The video is a file with a row of its own (routes/common.py _live_pairs: the short one of the same name beside the
-- photo). Marking the photo left it as it was: in Browse and Search, and playing, also for an account made to hide such
-- pictures. Both are marked now (the video's sensitive_by is 'photo': marked with its photo, and unmarked with it); the
-- videos of the photos marked before are marked here, once. Not one that somebody said something of by itself, and not
-- a film beside its poster.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_live_sensitive') THEN
    UPDATE items v SET sensitive = true, sensitive_by = 'photo'
      FROM (SELECT DISTINCT ON (p.id) m.id
              FROM items p
              CROSS JOIN LATERAL (SELECT left(p.path, length(p.path) - length(p.ext)) AS stem) s
              JOIN items m ON m.path IN (s.stem || '.mov', s.stem || '.MOV', s.stem || '.mp4', s.stem || '.MP4')
             WHERE p.sensitive AND p.ext IN ('.heic', '.heif', '.jpg', '.jpeg', '.avif')
               AND (m.size IS NULL OR m.size < 50000000) AND coalesce(m.meta->>'Length', '0:00') LIKE '0:0%'
             ORDER BY p.id, lower(m.path), m.path) h
     WHERE v.id = h.id AND v.sensitive_by IS DISTINCT FROM 'you';
    INSERT INTO state (key, value) VALUES ('migrated_live_sensitive', '1');
  END IF;
END $$;

-- Up to 0.26.0 only the first 80 letters of where the private folders are to be (homes_folder) were gone by, so that's where they are.
-- By all of it, as now, they'd be somewhere else, and what's in them open to everybody. (A space at its end stays between slashes.)
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM state WHERE key = 'migrated_homes_folder') THEN
    UPDATE settings SET value = to_jsonb('/' || left(btrim(btrim(value #>> '{}'), '/'), 80) || '/')
     WHERE key = 'homes_folder' AND length(btrim(btrim(value #>> '{}'), '/')) > 80;
    INSERT INTO state (key, value) VALUES ('migrated_homes_folder', '1');
  END IF;
END $$;

-- What OneNAS knows about the files in the Trash, kept until they're put back or deleted for good (organize.keep)
CREATE TABLE IF NOT EXISTS trash_kept (
    path     TEXT PRIMARY KEY,                    -- its place in the Trash, or where it's back until its row is in items again
    item_id  BIGINT NOT NULL,                     -- the number it had, and gets back
    item     JSONB NOT NULL,                      -- its row of items
    linked   JSONB NOT NULL DEFAULT '{}',         -- the rows that went with it, by their table: {"faces": [...], "album_items": [...]}
    at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS trash_kept_prefix_idx ON trash_kept (path text_pattern_ops);
CREATE INDEX IF NOT EXISTS trash_kept_out_idx ON trash_kept (path) WHERE NOT starts_with(path, '_to_delete/');
CREATE INDEX IF NOT EXISTS trash_kept_item_idx ON trash_kept (item_id);

-- Where a file was that's gone (in the Trash, deleted, or in a folder that's locked now), for what add-ons made of it: a
-- trip's booking, a recipe. That still points to it by its number, and is for those who could see the file (addon_kit.seen_sql).
-- An add-on's schema says so of its table, whose item_id it is: SELECT keep_where_from('recipes');
CREATE TABLE IF NOT EXISTS gone_files (
    item_id   BIGINT PRIMARY KEY,
    path      TEXT NOT NULL,                      -- its place before it went, not the one in the Trash
    sensitive BOOLEAN NOT NULL DEFAULT false
);
CREATE OR REPLACE FUNCTION items_gone() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF to_regclass(TG_ARGV[0]) IS NOT NULL THEN     -- the add-on may have been removed, with its tables
    EXECUTE format('INSERT INTO gone_files (item_id, path, sensitive)
                      SELECT g.id, g.path, coalesce(g.sensitive, false) FROM gone g WHERE g.id IN (SELECT item_id FROM %I) AND NOT starts_with(g.path, ''_to_delete/'')
                      ON CONFLICT (item_id) DO UPDATE SET path = EXCLUDED.path, sensitive = EXCLUDED.sensitive', TG_ARGV[0]);
  END IF;
  RETURN NULL;
END $$;
CREATE OR REPLACE FUNCTION keep_where_from(tab TEXT) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid = 'items'::regclass AND tgname = tab || '_gone_trg') THEN
    RETURN;
  END IF;
  EXECUTE format('CREATE OR REPLACE TRIGGER %I AFTER DELETE ON items REFERENCING OLD TABLE AS gone
                    FOR EACH STATEMENT EXECUTE FUNCTION items_gone(%L)', tab || '_gone_trg', tab);
  -- What went before that is known of what's in the Trash, or was put there by OneNAS
  EXECUTE format('INSERT INTO gone_files (item_id, path, sensitive)
                    SELECT DISTINCT ON (r.item_id) r.item_id, w.path, w.sensitive
                    FROM %I r JOIN (SELECT item_id, item->>''path'' AS path, coalesce((item->>''sensitive'')::boolean, false) AS sensitive, 1 AS n, at FROM trash_kept
                                    UNION ALL SELECT item_id, from_path, false, 2, moved_at FROM moves WHERE starts_with(to_path, ''_to_delete/'')) w
                              ON w.item_id = r.item_id
                    WHERE w.path IS NOT NULL AND NOT EXISTS (SELECT 1 FROM items i WHERE i.id = r.item_id)
                    ORDER BY r.item_id, w.n, w.at DESC
                    ON CONFLICT (item_id) DO NOTHING', tab);
END $$;

-- What an import couldn't bring together. The parts of a Google export can be imported one after another, and the record of
-- when a photo was taken is often in another part than the photo. Kept for the import of that part (importer.py), for a year.
CREATE TABLE IF NOT EXISTS import_left (
    export   TEXT NOT NULL,                       -- which export it's from (importer._which)
    path     TEXT NOT NULL,                       -- the photo's, in the export
    taken    DOUBLE PRECISION,                    -- its record came without it: when it was taken
    dest     TEXT,                                -- it came without a date: where it went, in the month of the export
    given    DOUBLE PRECISION,                    -- and the date it got there
    at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (export, path)
);
CREATE INDEX IF NOT EXISTS import_left_name_idx ON import_left ((regexp_replace(path, '^.*/', ''))) WHERE dest IS NOT NULL;
CREATE INDEX IF NOT EXISTS import_left_place_idx ON import_left (dest) WHERE dest IS NOT NULL;
INSERT INTO state (key, value) VALUES ('import_left_since', now()::text) ON CONFLICT DO NOTHING;     -- what came before that is in none of it

-- 0.23.18: who put a file in an album (empty: the album's owner), so it leaves when they may no longer see it
ALTER TABLE album_items ADD COLUMN IF NOT EXISTS added_by TEXT;

-- 0.23.18: moves being done right now (organize.py): written before a file moves and cleared when it's recorded,
-- so one that a crash cut short can be settled
CREATE TABLE IF NOT EXISTS moving (
    id             SERIAL PRIMARY KEY,
    what           TEXT NOT NULL,        -- how to record it: organize.DID, or 'renamed' (a private folder whose new name has to be said elsewhere too)
    from_path      TEXT NOT NULL,
    to_path        TEXT NOT NULL,
    item_id        BIGINT,
    suggestion_id  BIGINT,
    ref            BIGINT,               -- the move it undoes, or the conversion it takes back
    batch          TEXT,
    target         TEXT,                 -- 'original': where its replacement goes; 'unconvert': that one; 'trash': the file that stays, of two that are the same
    started_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE moving ADD COLUMN IF NOT EXISTS size BIGINT;          -- 'original': of its replacement (NULL: from before this was kept)

-- Files about a package (shipping.py): few, and the Shipping page asks for just those
CREATE INDEX IF NOT EXISTS items_shipping_idx ON items (id) WHERE meta ? 'shipping';

-- Since when the hourly look has found each thing in the Trash there (files._look): what's emptied goes by this. Neither a date
-- on the disk nor a move's row can tell it later on (files._since). Both are seconds, as the disk has them
CREATE TABLE IF NOT EXISTS trash_seen (
    place    BYTEA PRIMARY KEY,               -- where it is: files._place
    changed  DOUBLE PRECISION NOT NULL,       -- the disk's own date of it: with another one it's something else
    since    DOUBLE PRECISION NOT NULL
);
