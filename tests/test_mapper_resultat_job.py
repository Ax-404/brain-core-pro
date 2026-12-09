"""Unitaires du mapping ``needs.<job>.result`` → triplet L3."""

from __future__ import annotations

import unittest

from brain_core.revue_croisee import mapper_resultat_job


class TestMapperResultatJob(unittest.TestCase):
    def test_succes_echec_annule_ignore(self) -> None:
        self.assertEqual(
            mapper_resultat_job("success"),
            ("test", "completed", "success"),
        )
        self.assertEqual(
            mapper_resultat_job("failure"),
            ("test", "completed", "failure"),
        )
        self.assertEqual(
            mapper_resultat_job("cancelled"),
            ("test", "completed", "cancelled"),
        )
        self.assertEqual(
            mapper_resultat_job("skipped"),
            ("test", "completed", "skipped"),
        )

    def test_autre_fail_closed(self) -> None:
        for brut in ("", "in_progress", "queued", "Success", "unknown", None, 1):
            with self.subTest(brut=brut):
                self.assertEqual(
                    mapper_resultat_job(brut),
                    ("test", "in_progress", ""),
                )

    def test_nom_personnalise(self) -> None:
        self.assertEqual(
            mapper_resultat_job("success", nom="lint"),
            ("lint", "completed", "success"),
        )


if __name__ == "__main__":
    unittest.main()
