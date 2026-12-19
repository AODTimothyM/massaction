-- MassAction schema (SQLite). Applied by `flask --app massaction init-db`.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    phone         TEXT,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'volunteer' CHECK (role IN ('admin','organizer','volunteer')),
    active        INTEGER NOT NULL DEFAULT 1,
    signed_agreement_at TEXT,          -- volunteer data-use agreement
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    last_login_at TEXT,
    theme         TEXT NOT NULL DEFAULT 'system',   -- system | light | dark
    text_size     TEXT NOT NULL DEFAULT 'normal'    -- normal | large
);

CREATE TABLE IF NOT EXISTS voters (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    state_voter_id  TEXT UNIQUE,               -- voter ID number from the list
    first_name      TEXT, middle_name TEXT, last_name TEXT, suffix TEXT,
    birth_year      INTEGER,
    party           TEXT,                      -- D, R, U (unenrolled), G, L, etc.
    status          TEXT DEFAULT 'A',          -- A active / I inactive
    street_number   TEXT, street_name TEXT, unit TEXT,
    city            TEXT, zip TEXT,
    ward            TEXT, precinct TEXT,
    phone           TEXT, email TEXT,
    registered_on   TEXT,
    lat             REAL, lng REAL,
    household_key   TEXT,                      -- normalized address, groups doors
    do_not_contact  INTEGER NOT NULL DEFAULT 0,
    is_demo         INTEGER NOT NULL DEFAULT 0,   -- fake test/demo voter
    notes           TEXT,
    imported_at     TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS ix_voters_name ON voters(last_name, first_name);
CREATE INDEX IF NOT EXISTS ix_voters_city ON voters(city, ward, precinct);
CREATE INDEX IF NOT EXISTS ix_voters_household ON voters(household_key);
CREATE INDEX IF NOT EXISTS ix_voters_geo ON voters(lat, lng);

CREATE TABLE IF NOT EXISTS vote_history (
    voter_id      INTEGER NOT NULL REFERENCES voters(id) ON DELETE CASCADE,
    election_date TEXT NOT NULL,       -- YYYY-MM-DD
    election_type TEXT,                -- state, primary, municipal, special
    party_ballot  TEXT,
    PRIMARY KEY (voter_id, election_date)
);

CREATE TABLE IF NOT EXISTS tags (
    id    INTEGER PRIMARY KEY AUTOINCREMENT,
    name  TEXT NOT NULL UNIQUE COLLATE NOCASE,
    color TEXT NOT NULL DEFAULT '#c8102e'
);
CREATE TABLE IF NOT EXISTS voter_tags (
    voter_id INTEGER NOT NULL REFERENCES voters(id) ON DELETE CASCADE,
    tag_id   INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    added_by INTEGER REFERENCES users(id),
    added_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (voter_id, tag_id)
);

CREATE TABLE IF NOT EXISTS surveys (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    script     TEXT NOT NULL DEFAULT '',   -- canvass/phone script; {first_name} etc.
    sms_template TEXT NOT NULL DEFAULT '',
    active     INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS survey_questions (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    survey_id INTEGER NOT NULL REFERENCES surveys(id) ON DELETE CASCADE,
    position  INTEGER NOT NULL DEFAULT 0,
    prompt    TEXT NOT NULL,
    kind      TEXT NOT NULL DEFAULT 'choice' CHECK (kind IN ('choice','scale','text')),
    options   TEXT NOT NULL DEFAULT '[]'    -- JSON array for 'choice'
);

CREATE TABLE IF NOT EXISTS turfs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    geojson    TEXT NOT NULL,               -- Polygon geometry
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- A list is a walk list (canvass), call list (phone) or text list (sms).
CREATE TABLE IF NOT EXISTS lists (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('canvass','phone','text')),
    survey_id   INTEGER REFERENCES surveys(id),
    turf_id     INTEGER REFERENCES turfs(id),
    filters     TEXT NOT NULL DEFAULT '{}',  -- JSON of the search used to build it
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','closed')),
    created_by  INTEGER REFERENCES users(id),
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS list_members (
    list_id    INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
    voter_id   INTEGER NOT NULL REFERENCES voters(id) ON DELETE CASCADE,
    position   INTEGER NOT NULL DEFAULT 0,
    claimed_by INTEGER REFERENCES users(id),   -- phone/text: who has this voter right now
    claimed_at TEXT,
    done       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (list_id, voter_id)
);
CREATE INDEX IF NOT EXISTS ix_list_members_todo ON list_members(list_id, done, position);
CREATE TABLE IF NOT EXISTS list_assignments (
    list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (list_id, user_id)
);

CREATE TABLE IF NOT EXISTS contact_attempts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    client_uuid TEXT UNIQUE,                 -- dedupes offline syncs
    voter_id    INTEGER NOT NULL REFERENCES voters(id) ON DELETE CASCADE,
    user_id     INTEGER REFERENCES users(id),
    list_id     INTEGER REFERENCES lists(id) ON DELETE SET NULL,
    method      TEXT NOT NULL CHECK (method IN ('door','phone','text','event','other')),
    result      TEXT NOT NULL,
    notes       TEXT,
    contacted_at TEXT NOT NULL DEFAULT (datetime('now')),
    synced_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS ix_attempts_voter ON contact_attempts(voter_id, contacted_at);
CREATE INDEX IF NOT EXISTS ix_attempts_list ON contact_attempts(list_id);

CREATE TABLE IF NOT EXISTS survey_responses (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id  INTEGER NOT NULL REFERENCES contact_attempts(id) ON DELETE CASCADE,
    question_id INTEGER NOT NULL REFERENCES survey_questions(id) ON DELETE CASCADE,
    answer      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_responses_q ON survey_responses(question_id);

CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT NOT NULL,
    kind       TEXT NOT NULL DEFAULT 'canvass',  -- canvass, phonebank, textbank, meeting, other
    starts_at  TEXT NOT NULL,
    ends_at    TEXT NOT NULL,
    location   TEXT,
    capacity   INTEGER,
    list_id    INTEGER REFERENCES lists(id) ON DELETE SET NULL,
    details    TEXT,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS event_signups (
    event_id INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status   TEXT NOT NULL DEFAULT 'signed_up' CHECK (status IN ('signed_up','attended','no_show','cancelled')),
    signed_up_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (event_id, user_id)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id),
    action  TEXT NOT NULL,
    detail  TEXT,
    ip      TEXT,
    at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS imports (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    filename  TEXT,
    rows_in   INTEGER, inserted INTEGER, updated INTEGER, skipped INTEGER,
    user_id   INTEGER REFERENCES users(id),
    at        TEXT NOT NULL DEFAULT (datetime('now'))
);
