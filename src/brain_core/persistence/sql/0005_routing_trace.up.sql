-- Migration 0005 (montee) : trace opaque d'un choix de routage.

CREATE TABLE routing_traces (
    id BIGSERIAL PRIMARY KEY,
    repository TEXT NOT NULL CHECK (btrim(repository) <> '' AND repository NOT LIKE '%://%'),
    issue_number BIGINT NOT NULL CHECK (issue_number > 0),
    proposal TEXT NOT NULL CHECK (proposal IN ('default', 'grok-4.7')),
    choice TEXT NOT NULL CHECK (choice IN ('default', 'grok-4.7')),
    gap TEXT NOT NULL DEFAULT '' CHECK (gap = '' OR gap = 'choix-different'),
    reason TEXT NULL CHECK (reason IS NULL OR (btrim(reason) <> '' AND reason NOT LIKE '%://%')),
    author_model TEXT NOT NULL CHECK (author_model = choice),
    reviewer_model TEXT NOT NULL CHECK (
        btrim(reviewer_model) <> ''
        AND lower(reviewer_model) <> lower(author_model)
        AND lower(reviewer_model) <> lower(proposal)
        AND reviewer_model NOT LIKE '%://%'
    ),
    explicit_validation BOOLEAN NOT NULL DEFAULT FALSE,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT ck_routing_traces_gap CHECK (
        (gap = '' AND choice = proposal)
        OR (gap = 'choix-different' AND choice <> proposal AND reason IS NOT NULL)
    ),
    CONSTRAINT ck_routing_traces_risk CHECK (
        choice = 'default' OR explicit_validation = TRUE
    )
);
