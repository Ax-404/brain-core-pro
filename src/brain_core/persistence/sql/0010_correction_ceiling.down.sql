-- Migration 0010 (descente) : retour arrière du compteur de corrections.
-- Retire correction_attempt puis correction_counter.
-- Aucune autre table du schéma n'est modifiée.

DROP TABLE IF EXISTS correction_attempt;
DROP TABLE IF EXISTS correction_counter;
