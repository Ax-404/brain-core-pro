"""Unitaires compacts — le nominal est couvert par l'acceptation S5."""

from __future__ import annotations

import unittest

from brain_core.ci_tete import (
    CommitConnu,
    ControleTete,
    JobCi,
    PreuveCi,
    controler_tete,
    rejouer_tete,
    rendre,
)


def _sha(char: str) -> str:
    return char * 40


HEAD = _sha("a")
PARENT = _sha("b")
CONNUS = (CommitConnu(HEAD, (PARENT,)), CommitConnu(PARENT, ()))


class TestCiTeteCompact(unittest.TestCase):
    def test_succes_et_refus(self) -> None:
        preuve = PreuveCi(HEAD, (JobCi("test", "completed", "success"),))
        ok = controler_tete(HEAD, preuve, CONNUS)
        self.assertEqual(ok, ControleTete(True, "", HEAD))
        self.assertEqual(rendre(ok), f"test success {HEAD[:7]} {HEAD}\n")
        self.assertEqual(rejouer_tete(HEAD[:7], HEAD, CONNUS), ok)
        self.assertEqual(
            controler_tete(HEAD, PreuveCi(PARENT, preuve.jobs), CONNUS),
            ControleTete(False, "ancetre", ""),
        )
        self.assertEqual(rendre(ControleTete(False, "ancetre", "")), "refus ancetre\n")

    def test_types_stricts(self) -> None:
        self.assertTrue(JobCi.__dataclass_params__.frozen)
        self.assertEqual(
            controler_tete(HEAD[:39], PreuveCi(HEAD, ()), CONNUS).motif,
            "illisible",
        )


if __name__ == "__main__":
    unittest.main()
