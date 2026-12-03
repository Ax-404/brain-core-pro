-- Migration 0006 (montee) : identifiant de tache retenu sur la boucle.

ALTER TABLE mission_loops
    ADD COLUMN runtime_id TEXT NULL
        CHECK (runtime_id IS NULL OR btrim(runtime_id) <> '');
