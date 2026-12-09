"""Unitaires ciblés (cas négatifs) — le nominal est couvert par l'acceptation."""

from __future__ import annotations

import unittest

from brain_core.fuites_infra import ControleFuites, Marque, controler_diff, rendre


class TestFuitesInfraNegatifs(unittest.TestCase):
    def test_placeholders_et_types(self) -> None:
        text = (
            "diff --git a/note.md b/note.md\n--- a/note.md\n+++ b/note.md\n"
            "@@ -0,0 +1 @@\n+192.0.2.1 example.invalid owner/repo\n"
        )
        result = controler_diff(text)
        self.assertTrue(result.accepte)
        self.assertEqual(rendre(result), "")
        self.assertTrue(Marque.__dataclass_params__.frozen)
        self.assertTrue(ControleFuites.__dataclass_params__.frozen)

    def test_chemin_masque_sans_valeur(self) -> None:
        ip = "10" + "." + "8" + "." + "8" + "." + "8"
        text = (
            f"diff --git a/{ip} b/{ip}\n--- a/{ip}\n+++ b/{ip}\n"
            "@@ -0,0 +1 @@\n+rien\n"
        )
        result = controler_diff(text)
        self.assertEqual(result.marques, (Marque("chemin", 1, "adresse"),))
        self.assertNotIn(ip, rendre(result))

    def test_sha40_n_est_pas_machine_prefix(self) -> None:
        sha = "a" * 40
        text = (
            "diff --git a/note.md b/note.md\n--- a/note.md\n+++ b/note.md\n"
            "@@ -0,0 +1 @@\n+"
            + sha
            + "\n"
        )
        self.assertIs(controler_diff(text).accepte, True)


if __name__ == "__main__":
    unittest.main()
