"""Unitaires du contrôle des fuites d'infrastructure."""

from __future__ import annotations

import unittest

from brain_core.fuites_infra import ControleFuites, Marque, controler_diff, rendre


def _hote() -> str:
    return "poste" + "." + "lab" + "." + "test"


def _ipv4() -> str:
    return "10" + "." + "8" + "." + "8" + "." + "8"


def _cgnat() -> str:
    return "100" + "." + "64" + "." + "0" + "." + "1"


def _machine() -> str:
    return "poste" + "-" + "01"


def _diff(path: str, line: str) -> str:
    return (
        f"diff --git a/{path} b/{path}\n"
        f"--- a/{path}\n"
        f"+++ b/{path}\n"
        "@@ -0,0 +1 @@\n"
        f"+{line}\n"
    )


class TestFuitesInfra(unittest.TestCase):
    def test_rendre_vide(self) -> None:
        result = controler_diff("")
        self.assertTrue(result.accepte)
        self.assertEqual(rendre(result), "")

    def test_hote_et_adresse(self) -> None:
        host = _hote()
        ip = _ipv4()
        text = _diff("note.md", host + " " + ip)
        result = controler_diff(text)
        self.assertEqual(
            [(item.motif, item.chemin, item.ligne) for item in result.marques],
            [("adresse", "note.md", 5), ("hote", "note.md", 5)],
        )
        self.assertEqual(result.motif, "adresse")
        self.assertEqual(rendre(result), "adresse note.md:5\nhote note.md:5\n")
        self.assertNotIn(host, rendre(result))
        self.assertNotIn(ip, rendre(result))

    def test_placeholders(self) -> None:
        text = _diff("note.md", "192.0.2.1 example.invalid owner/repo")
        self.assertTrue(controler_diff(text).accepte)

    def test_tailnet_cgnat(self) -> None:
        value = _cgnat()
        result = controler_diff(_diff("note.md", value))
        self.assertEqual(result.marques[0].motif, "tailnet")
        self.assertNotIn(value, rendre(result))

    def test_machine(self) -> None:
        value = _machine()
        result = controler_diff(_diff("note.md", value))
        self.assertEqual(result.marques[0].motif, "machine")
        self.assertNotIn(value, rendre(result))

    def test_chemin_masque(self) -> None:
        ip = _ipv4()
        result = controler_diff(_diff(ip, "rien"))
        self.assertEqual(result.marques, (Marque("chemin", 1, "adresse"),))
        self.assertNotIn(ip, result.marques[0].chemin)

    def test_octets_section(self) -> None:
        host = _hote()
        brut = (
            b"diff --git a/note.md b/note.md\n"
            b"--- a/note.md\n"
            b"+++ b/note.md\n"
            b"@@ -0,0 +1 @@\n"
            b"+\xff" + host.encode("ascii") + b"\n"
        )
        result = controler_diff(brut)
        motifs = [item.motif for item in result.marques]
        self.assertEqual(motifs, ["illisible", "hote"])

    def test_types_geles(self) -> None:
        self.assertTrue(Marque.__dataclass_params__.frozen)
        self.assertTrue(ControleFuites.__dataclass_params__.frozen)


if __name__ == "__main__":
    unittest.main()
