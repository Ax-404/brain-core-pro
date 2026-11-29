-- Migration 0001 (montee) : schema initial des issues et pull requests suivies.

CREATE TABLE tracked_issues (
    id BIGSERIAL PRIMARY KEY,
    forge TEXT NOT NULL CHECK (forge IN ('github', 'gitea')),
    repository TEXT NOT NULL CHECK (btrim(repository) <> ''),
    issue_number INTEGER NOT NULL CHECK (issue_number > 0),
    sync_issue_number INTEGER NULL CHECK (
        sync_issue_number IS NULL OR sync_issue_number > 0
    ),
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    author TEXT NOT NULL CHECK (btrim(author) <> ''),
    state TEXT NOT NULL CHECK (state IN ('open', 'closed')),
    labels JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(labels) = 'array'),
    is_pull_request BOOLEAN NOT NULL DEFAULT FALSE,
    url TEXT NULL CHECK (url IS NULL OR btrim(url) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_tracked_issues_forge_repo_number UNIQUE (forge, repository, issue_number)
);

CREATE INDEX idx_tracked_issues_forge_repo_state
    ON tracked_issues (forge, repository, state);

CREATE INDEX idx_tracked_issues_sync_number
    ON tracked_issues (repository, sync_issue_number)
    WHERE sync_issue_number IS NOT NULL;

CREATE TABLE tracked_pull_requests (
    id BIGSERIAL PRIMARY KEY,
    forge TEXT NOT NULL CHECK (forge IN ('github', 'gitea')),
    repository TEXT NOT NULL CHECK (btrim(repository) <> ''),
    pr_number INTEGER NOT NULL CHECK (pr_number > 0),
    issue_id BIGINT NULL REFERENCES tracked_issues (id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    head_branch TEXT NOT NULL CHECK (btrim(head_branch) <> ''),
    base_branch TEXT NOT NULL CHECK (btrim(base_branch) <> ''),
    head_sha TEXT NULL CHECK (head_sha IS NULL OR head_sha ~ '^[0-9a-f]{40}$'),
    state TEXT NOT NULL CHECK (state IN ('open', 'closed', 'merged')),
    url TEXT NULL CHECK (url IS NULL OR btrim(url) <> ''),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_tracked_pull_requests_distinct_branches CHECK (
        btrim(head_branch) <> btrim(base_branch)
    ),
    CONSTRAINT uq_tracked_pull_requests_forge_repo_number UNIQUE (forge, repository, pr_number)
);

CREATE INDEX idx_tracked_pull_requests_forge_repo_state
    ON tracked_pull_requests (forge, repository, state);

CREATE INDEX idx_tracked_pull_requests_issue_id
    ON tracked_pull_requests (issue_id)
    WHERE issue_id IS NOT NULL;
