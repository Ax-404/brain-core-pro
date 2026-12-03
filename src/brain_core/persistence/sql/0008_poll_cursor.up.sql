-- Migration 0008 (montee) : curseur de sondage et evenements acceptes.

CREATE TABLE poll_cursor (
    repository TEXT NOT NULL CHECK (btrim(repository) <> '' AND repository NOT LIKE '%://%' AND length(repository) <= 200),
    forge TEXT NOT NULL CHECK (forge IN ('github', 'gitea')),
    cursor_value TEXT NOT NULL DEFAULT '' CHECK (length(cursor_value) <= 200 AND cursor_value NOT LIKE '%://%'),
    etag TEXT NOT NULL DEFAULT '' CHECK (length(etag) <= 200 AND etag NOT LIKE '%://%'),
    backoff_seconds INTEGER NOT NULL DEFAULT 0 CHECK (backoff_seconds >= 0 AND backoff_seconds <= 900),
    next_attempt_at TIMESTAMPTZ NULL,
    PRIMARY KEY (repository, forge)
);

CREATE TABLE poll_event (
    repository TEXT NOT NULL CHECK (btrim(repository) <> '' AND repository NOT LIKE '%://%' AND length(repository) <= 200),
    forge TEXT NOT NULL CHECK (forge IN ('github', 'gitea')),
    event_id TEXT NOT NULL CHECK (btrim(event_id) <> '' AND length(event_id) <= 80 AND event_id NOT LIKE '%://%'),
    kind TEXT NOT NULL CHECK (kind IN ('push', 'merged', 'closed', 'comment', 'ci')),
    issue_number BIGINT NULL CHECK (issue_number IS NULL OR issue_number > 0),
    pull_number BIGINT NULL CHECK (pull_number IS NULL OR pull_number > 0),
    sha TEXT NOT NULL DEFAULT '' CHECK (sha = '' OR sha ~ '^[0-9a-f]{40}$'),
    code TEXT NOT NULL DEFAULT '' CHECK (code IN ('', 'human', 'service', 'ok', 'ko', 'wait')),
    seq BIGSERIAL NOT NULL,
    PRIMARY KEY (repository, forge, event_id)
);
