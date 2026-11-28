-- Migration 0002 (descente) : suppression des executions, verifications et preuves de cloture.

DROP TABLE IF EXISTS closure_proofs;
DROP TABLE IF EXISTS verification_evidences;
DROP TABLE IF EXISTS execution_runs;
