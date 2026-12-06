CREATE TABLE project_environment (
    repository TEXT PRIMARY KEY CHECK (
        btrim(repository) <> ''
        AND repository NOT LIKE '%://%'
        AND position('/' IN repository) > 1
        AND length(repository) <= 200
    ),
    environment TEXT NOT NULL CHECK (environment IN ('staging', 'prod')),
    recorded_at TIMESTAMPTZ NOT NULL,
    reason TEXT NOT NULL CHECK (reason IN ('promotion', 'rollback'))
);
