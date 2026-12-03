-- Migration 0008 (descente) : retire le curseur de sondage.

DROP TABLE IF EXISTS poll_event;
DROP TABLE IF EXISTS poll_cursor;
