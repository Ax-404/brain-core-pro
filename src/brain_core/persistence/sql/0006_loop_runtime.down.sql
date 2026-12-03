-- Migration 0006 (descente) : retire l'identifiant de tache de la boucle.

ALTER TABLE mission_loops DROP COLUMN IF EXISTS runtime_id;
