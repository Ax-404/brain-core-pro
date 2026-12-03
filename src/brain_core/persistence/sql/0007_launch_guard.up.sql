-- Migration 0007 (montee) : trace des lancements, refus et arrets.

CREATE TABLE launch_guard (
    id BIGSERIAL PRIMARY KEY,
    repository TEXT NOT NULL CHECK (
        btrim(repository) <> '' AND repository NOT LIKE '%://%'
    ),
    issue_number BIGINT NOT NULL CHECK (issue_number > 0),
    outcome TEXT NOT NULL CHECK (outcome IN ('launched', 'refused', 'stopped')),
    reason TEXT NOT NULL CHECK (btrim(reason) <> ''),
    recorded_at TIMESTAMPTZ NOT NULL,
    issue_state TEXT NOT NULL CHECK (btrim(issue_state) <> ''),
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    labels JSONB NOT NULL CHECK (jsonb_typeof(labels) = 'array'),
    updated_at TIMESTAMPTZ NULL,
    attempt TEXT NOT NULL CHECK (btrim(attempt) <> ''),
    UNIQUE (repository, issue_number, attempt)
);
