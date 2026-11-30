-- Migration 0004 (montee) : une seule demande de lancement retenue.

CREATE TABLE launch_requests (
    id BIGSERIAL PRIMARY KEY,
    repository TEXT NOT NULL CHECK (btrim(repository) <> ''),
    issue_number BIGINT NOT NULL CHECK (issue_number > 0),
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    author TEXT NOT NULL CHECK (btrim(author) <> ''),
    labels JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(labels) = 'array'),
    state TEXT NOT NULL CHECK (state IN ('held', 'prepared')),
    hold_until TIMESTAMPTZ NULL,
    level TEXT NOT NULL DEFAULT 'A0' CHECK (level = 'A0'),
    promoted BOOLEAN NOT NULL DEFAULT FALSE CHECK (promoted = FALSE),
    launched BOOLEAN NOT NULL DEFAULT FALSE CHECK (launched = FALSE),
    summary TEXT NOT NULL CHECK (btrim(summary) <> ''),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_launch_requests_hold CHECK (
        (state = 'held' AND hold_until IS NOT NULL)
        OR (state = 'prepared' AND hold_until IS NULL)
    )
);

CREATE UNIQUE INDEX uq_launch_requests_one_held
    ON launch_requests ((state))
    WHERE state = 'held';
