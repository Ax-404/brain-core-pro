-- Migration 0001 (descente) : suppression du schema initial des issues et pull requests.

DROP TABLE IF EXISTS tracked_pull_requests;
DROP TABLE IF EXISTS tracked_issues;
