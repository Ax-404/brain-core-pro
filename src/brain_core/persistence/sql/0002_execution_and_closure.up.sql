-- Migration 0002 (montee) : executions, verifications et preuves de cloture.

CREATE TABLE execution_runs (
    id BIGSERIAL PRIMARY KEY,
    issue_id BIGINT NOT NULL REFERENCES tracked_issues (id) ON DELETE CASCADE,
    pull_request_id BIGINT NULL REFERENCES tracked_pull_requests (id) ON DELETE SET NULL,
    adapter_name TEXT NOT NULL CHECK (btrim(adapter_name) <> ''),
    branch TEXT NOT NULL CHECK (btrim(branch) <> ''),
    base_branch TEXT NOT NULL CHECK (btrim(base_branch) <> ''),
    status TEXT NOT NULL CHECK (status IN ('noop', 'succeeded', 'failed', 'skipped')),
    executed BOOLEAN NOT NULL DEFAULT FALSE,
    summary TEXT NOT NULL CHECK (btrim(summary) <> ''),
    reference_url TEXT NULL CHECK (reference_url IS NULL OR btrim(reference_url) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_execution_runs_distinct_branches CHECK (
        btrim(branch) <> btrim(base_branch)
    )
);

CREATE INDEX idx_execution_runs_issue_created_at
    ON execution_runs (issue_id, created_at DESC);

CREATE INDEX idx_execution_runs_status
    ON execution_runs (status);

CREATE TABLE verification_evidences (
    id BIGSERIAL PRIMARY KEY,
    execution_run_id BIGINT NOT NULL REFERENCES execution_runs (id) ON DELETE CASCADE,
    check_name TEXT NOT NULL CHECK (btrim(check_name) <> ''),
    outcome TEXT NOT NULL CHECK (outcome IN ('passed', 'failed', 'pending', 'skipped')),
    summary TEXT NOT NULL CHECK (btrim(summary) <> ''),
    reference TEXT NULL CHECK (reference IS NULL OR btrim(reference) <> ''),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_verification_evidences_run_id
    ON verification_evidences (execution_run_id);

CREATE TABLE closure_proofs (
    id BIGSERIAL PRIMARY KEY,
    issue_id BIGINT NOT NULL REFERENCES tracked_issues (id) ON DELETE CASCADE,
    pull_request_id BIGINT NULL REFERENCES tracked_pull_requests (id) ON DELETE SET NULL,
    summary TEXT NOT NULL CHECK (btrim(summary) <> ''),
    commit_sha TEXT NULL CHECK (commit_sha IS NULL OR commit_sha ~ '^[0-9a-f]{40}$'),
    valid BOOLEAN NOT NULL DEFAULT FALSE,
    closes_automatically BOOLEAN NOT NULL DEFAULT FALSE CHECK (closes_automatically = FALSE),
    reasons JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(reasons) = 'array'),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_closure_proofs_issue_recorded_at
    ON closure_proofs (issue_id, recorded_at DESC);
