-- Migration 0010 (montée) : compteur des corrections automatiques.
-- Non destructif : crée deux tables neuves.
-- Aucune table déjà présente n'est modifiée, vidée ou supprimée.
-- Retour arrière : exécuter 0010_correction_ceiling.down.sql.
-- Cette descente retire seulement correction_attempt et correction_counter.

CREATE TABLE correction_counter (
    repository TEXT NOT NULL CHECK (
        btrim(repository) <> '' AND repository NOT LIKE '%://%'
    ),
    subject_kind TEXT NOT NULL CHECK (subject_kind IN ('issue', 'pull')),
    subject_number BIGINT NOT NULL CHECK (subject_number > 0),
    attempts INTEGER NOT NULL CHECK (attempts >= 0 AND attempts <= 2),
    last_attempt_at TIMESTAMPTZ NULL,
    blocked BOOLEAN NOT NULL,
    PRIMARY KEY (repository, subject_kind, subject_number)
);

CREATE TABLE correction_attempt (
    repository TEXT NOT NULL CHECK (
        btrim(repository) <> '' AND repository NOT LIKE '%://%'
    ),
    subject_kind TEXT NOT NULL CHECK (subject_kind IN ('issue', 'pull')),
    subject_number BIGINT NOT NULL CHECK (subject_number > 0),
    attempt TEXT NOT NULL CHECK (btrim(attempt) <> '' AND attempt NOT LIKE '%://%'),
    source TEXT NOT NULL CHECK (source IN ('tests', 'recette')),
    outcome TEXT NOT NULL CHECK (outcome IN ('counted', 'stopped')),
    recorded_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (repository, subject_kind, subject_number, attempt)
);
