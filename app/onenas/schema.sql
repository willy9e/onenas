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
CREATE INDEX IF NOT EXISTS suggestions_status_idx ON suggestions (status);

CREATE TABLE IF NOT EXISTS moves (
    id             BIGSERIAL PRIMARY KEY,
    suggestion_id  BIGINT REFERENCES suggestions(id) ON DELETE SET NULL,
    item_id        BIGINT,
    from_path      TEXT NOT NULL,
    to_path        TEXT NOT NULL,
    moved_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    undone_at      TIMESTAMPTZ
);

ALTER TABLE moves ADD COLUMN IF NOT EXISTS batch TEXT;   -- one bulk rename's moves share it

CREATE TABLE IF NOT EXISTS state (
    key    TEXT PRIMARY KEY,
    value  TEXT
);

-- ---- manual edits, kinds, rules, saved searches ----
ALTER TABLE items ADD COLUMN IF NOT EXISTS locked BOOLEAN NOT NULL DEFAULT false;
-- New file types (RAW, 3D, design, …); rebuild 'kind' once if it predates them
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'items' AND column_name = 'kind'
             AND generation_expression NOT LIKE '%.m4b%') THEN   -- marker: the newest list
    ALTER TABLE items DROP COLUMN kind;
  END IF;
END $$;
ALTER TABLE items ADD COLUMN IF NOT EXISTS kind TEXT GENERATED ALWAYS AS (
    CASE
      WHEN ext IN ('.jpg','.jpeg','.png','.heic','.heif','.gif','.webp','.tif','.tiff','.bmp','.svg','.arw','.srf','.sr2','.cr3','.cr2','.crw','.nef','.nrw','.raf','.orf','.ori','.rw2','.raw','.pef','.ptx','.rwl','.dng','.srw','.3fr','.fff','.iiq','.mos','.mef','.x3f','.dcr','.kdc','.dcs','.mrw','.erf','.gpr') THEN 'image'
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

CREATE TABLE IF NOT EXISTS properties (
    id         BIGSERIAL PRIMARY KEY,
    name       TEXT NOT NULL,
    address    TEXT NOT NULL DEFAULT '',
    folders    TEXT[] NOT NULL DEFAULT '{}',   -- relative paths whose files belong to it
    keywords   TEXT[] NOT NULL DEFAULT '{}',   -- words in its documents (street address, unit)
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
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

-- ---- 0.10: leases, home inventory, similar photos, locked folders ----
CREATE TABLE IF NOT EXISTS units (
    id            BIGSERIAL PRIMARY KEY,
    property_id   BIGINT NOT NULL REFERENCES properties(id) ON DELETE CASCADE,
    name          TEXT NOT NULL,                 -- "Unit A", "Upstairs", "412 Oak St"
    tenant        TEXT NOT NULL DEFAULT '',
    rent          NUMERIC(12,2),
    deposit       NUMERIC(12,2),
    lease_start   DATE,
    lease_end     DATE,
    lease_item_id BIGINT,                        -- the lease document, if OneNAS found it
    notes         TEXT NOT NULL DEFAULT '',
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS units_property_idx ON units (property_id);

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

ALTER TABLE items ADD COLUMN IF NOT EXISTS phash BIGINT;     -- what a photo looks like, for near-duplicates
ALTER TABLE items ADD COLUMN IF NOT EXISTS sharp REAL;       -- how sharp it is, to pick the best of a burst
CREATE INDEX IF NOT EXISTS items_phash_idx ON items (phash) WHERE phash IS NOT NULL;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS unlocked_until TIMESTAMPTZ;
ALTER TABLE items ADD COLUMN IF NOT EXISTS px INTEGER;                       -- width × height, for the best of a burst
ALTER TABLE items ADD COLUMN IF NOT EXISTS expiry_checked BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE items ADD COLUMN IF NOT EXISTS added_at TIMESTAMPTZ;     -- when OneNAS first saw it (NULL for files from before 0.10)
ALTER TABLE items ALTER COLUMN added_at SET DEFAULT now();

-- Bank transactions, read from bank exports (.ofx .qfx .qbo, and bank .csv files)
CREATE TABLE IF NOT EXISTS bank_files (
    item_id  BIGINT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    hash     TEXT,                         -- the file as it was read (read again when it changes)
    account  TEXT,
    txns     INTEGER NOT NULL DEFAULT 0,
    read_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS bank_txns (
    id          BIGSERIAL PRIMARY KEY,
    item_id     BIGINT REFERENCES items(id) ON DELETE SET NULL,      -- the export it came from
    account     TEXT NOT NULL,                                      -- "Chase checking ending 1234"
    fitid       TEXT NOT NULL,                                      -- the bank's id, or one made from the row
    posted      DATE NOT NULL,
    amount      NUMERIC(14,2) NOT NULL,                             -- money out is negative
    payee       TEXT NOT NULL DEFAULT '',
    memo        TEXT NOT NULL DEFAULT '',
    property_id BIGINT REFERENCES properties(id) ON DELETE SET NULL,
    line        TEXT,                                               -- Schedule E line, or 'personal' / 'transfer'
    tagged_by   TEXT,                                               -- 'auto' or 'you'
    receipt_id  BIGINT REFERENCES items(id) ON DELETE SET NULL,
    receipt_by  TEXT,                                               -- 'auto' or 'you'
    no_receipt  BOOLEAN NOT NULL DEFAULT false,                     -- you said it doesn't need one
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (account, fitid)
);
CREATE INDEX IF NOT EXISTS bank_txns_property_idx ON bank_txns (property_id, posted);
CREATE INDEX IF NOT EXISTS bank_txns_posted_idx ON bank_txns (posted DESC);
CREATE TABLE IF NOT EXISTS bank_payees (                           -- what you chose for a payee, used for the next ones
    payee_key   TEXT PRIMARY KEY,
    property_id BIGINT REFERENCES properties(id) ON DELETE CASCADE,
    line        TEXT,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS bank_accounts (                         -- an account that's all one property's (an LLC's account)
    account     TEXT PRIMARY KEY,
    property_id BIGINT REFERENCES properties(id) ON DELETE CASCADE
);

-- The bit-rot check: when each file's contents were last confirmed unchanged, and what it found
ALTER TABLE items ADD COLUMN IF NOT EXISTS verified_at TIMESTAMPTZ;
CREATE TABLE IF NOT EXISTS integrity_issues (
    id        BIGSERIAL PRIMARY KEY,
    item_id   BIGINT REFERENCES items(id) ON DELETE CASCADE,
    path      TEXT NOT NULL,
    expected  TEXT NOT NULL,                 -- the checksum from when it was read
    found     TEXT NOT NULL,                 -- the checksum now, with the same size and date
    size      BIGINT,
    found_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved  TEXT,                          -- 'restored', 'accepted' (you changed it) or 'gone'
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
