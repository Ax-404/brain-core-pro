-- Migration 0003 (montee) : etat d'une seule boucle non terminee.

CREATE TABLE mission_loops (
    id BIGSERIAL PRIMARY KEY,
    repository TEXT NOT NULL CHECK (btrim(repository) <> ''),
    issue_number BIGINT NOT NULL CHECK (issue_number > 0),
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    author TEXT NOT NULL CHECK (btrim(author) <> ''),
    labels JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(labels) = 'array'),
    phase TEXT NOT NULL CHECK (
        phase IN ('authorization', 'execution', 'verification', 'closure')
    ),
    verification_passed BOOLEAN NOT NULL DEFAULT FALSE,
    finished BOOLEAN NOT NULL DEFAULT FALSE,
    execution_status TEXT NULL CHECK (
        execution_status IS NULL
        OR execution_status IN ('noop', 'succeeded', 'failed', 'skipped')
    ),
    executed BOOLEAN NOT NULL DEFAULT FALSE,
    execution_summary TEXT NULL CHECK (
        execution_summary IS NULL OR btrim(execution_summary) <> ''
    ),
    verifications JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(verifications) = 'array'),
    summary TEXT NOT NULL CHECK (btrim(summary) <> ''),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX uq_mission_loops_one_open
    ON mission_loops ((finished))
    WHERE finished = FALSE;
