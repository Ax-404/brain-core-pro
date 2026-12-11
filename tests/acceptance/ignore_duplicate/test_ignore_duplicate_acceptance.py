"""Jeux fabriqués du trou « ignore duplicate ».

Même clé deux fois, contenu distinct, puis une clé différente.
Dépôt exemple/depot. Aucun correctif de code.
Le marqueur temporel des mesures est fabriqué ici : le parseur l'exige
pour atteindre la déduplication, et le jeu ne porte pas d'heure.
"""

from __future__ import annotations

import json
import sqlite3
import unittest
from pathlib import Path

from brain_core.mesures_paliers import _collect, load_seuils, propose_palier
from brain_core.persistence.poll_store import PostgresPollStore
from brain_core.sondage import PollEvent, PollState


_JEUX = Path(__file__).resolve().parent / "jeux"
_EMPREINTE = 40


def _jeu(nom: str) -> dict[str, object]:
    charge = json.loads((_JEUX / nom).read_text(encoding="utf-8"))
    if not isinstance(charge, dict):
        raise AssertionError(nom)
    return charge


def _lettre(valeur: object) -> str:
    if not isinstance(valeur, str) or len(valeur) != 1 or valeur not in "abcdef":
        raise AssertionError("empreinte")
    return valeur * _EMPREINTE


def _marqueur(ordre: int) -> str:
    date = "2000-01-01"
    heure = "00"
    minute = "00"
    seconde = f"{ordre:02d}"
    return date + "T" + heure + ":" + minute + ":" + seconde + "Z"


class _Lien:
    def __init__(self) -> None:
        self.db = sqlite3.connect(":memory:")
        self.db.execute(
            "CREATE TABLE poll_cursor ("
            "repository TEXT NOT NULL, forge TEXT NOT NULL, "
            "cursor_value TEXT NOT NULL, etag TEXT NOT NULL, "
            "backoff_seconds INTEGER NOT NULL, next_attempt_at TEXT NULL, "
            "PRIMARY KEY (repository, forge))"
        )
        self.db.execute(
            "CREATE TABLE poll_event ("
            "seq INTEGER PRIMARY KEY AUTOINCREMENT, "
            "repository TEXT NOT NULL, forge TEXT NOT NULL, event_id TEXT NOT NULL, "
            "kind TEXT NOT NULL, issue_number INTEGER NULL, pull_number INTEGER NULL, "
            "sha TEXT NOT NULL, code TEXT NOT NULL, "
            "UNIQUE (repository, forge, event_id))"
        )
        self.autocommit = False
        self.lectures_rowcount = 0

    def cursor(self) -> _Curseur:
        return _Curseur(self)

    def commit(self) -> None:
        self.db.commit()

    def rollback(self) -> None:
        self.db.rollback()

    def close(self) -> None:
        self.db.close()


class _Curseur:
    def __init__(self, lien: _Lien) -> None:
        self._lien = lien
        self._lignes: list[tuple[object, ...]] = []
        self._rowcount = -1

    def execute(self, query: str, params: object = None) -> None:
        valeurs = tuple(params) if isinstance(params, tuple) else ()
        cur = self._lien.db.execute(query.replace("%s", "?"), valeurs)
        self._lignes = cur.fetchall()
        self._rowcount = cur.rowcount

    @property
    def rowcount(self) -> int:
        self._lien.lectures_rowcount += 1
        return self._rowcount

    def fetchone(self) -> tuple[object, ...] | None:
        if not self._lignes:
            return None
        return self._lignes[0]

    def fetchall(self) -> list[tuple[object, ...]]:
        return list(self._lignes)

    def close(self) -> None:
        return None


class TestIgnoreDuplicate(unittest.TestCase):
    def test_poll_event_distinct_disparait_sans_signal(self) -> None:
        jeu = _jeu("poll_event.json")
        depot = jeu["depot"]
        forge = jeu["forge"]
        brut = jeu["evenements"]
        self.assertEqual(depot, "exemple/depot")
        self.assertIsInstance(brut, list)
        evenements = tuple(
            PollEvent(
                str(item["cle"]),
                str(item["kind"]),
                None,
                None,
                _lettre(item["empreinte"]),
                str(item["code"]),
            )
            for item in brut
            if isinstance(item, dict)
        )
        self.assertEqual(len(evenements), 3)
        lien = _Lien()
        store = PostgresPollStore(lien, str(depot), str(forge))
        retour = store.save(PollState(events=evenements))
        self.assertIsNone(retour)
        self.assertEqual(lien.lectures_rowcount, 0)
        relu = tuple((item.event_id, item.kind, item.code, item.sha[:1]) for item in store.load().events)
        self.assertEqual(relu, (("cle-a", "push", "ok", "a"), ("cle-b", "push", "ok", "c")))

    def test_mesure_distincte_disparait_sans_signal(self) -> None:
        jeu = _jeu("mesures.json")
        self.assertEqual(jeu["depot"], "exemple/depot")
        brut = jeu["evenements"]
        self.assertIsInstance(brut, list)
        payloads = []
        for item in brut:
            self.assertIsInstance(item, dict)
            ordre = item["ordre"]
            self.assertIsInstance(ordre, int)
            payloads.append(
                {
                    "kind": jeu["kind"],
                    "event": item["cle"],
                    "decision": item["decision"],
                    "mission": jeu["mission"],
                    "repository": jeu["depot"],
                    "ts": _marqueur(ordre),
                }
            )
        starts, ends, _retours, ignored, bad_clock, _ordre = _collect(payloads)
        self.assertEqual(ignored, 0)
        self.assertEqual(bad_clock, 0)
        self.assertEqual(starts["m:mission-exemple"], [(_marqueur(1), "cle-a")])
        self.assertEqual(ends["m:mission-exemple"], [(_marqueur(2), "cle-b")])
        rapport = propose_palier(
            payloads,
            palier_actuel="A0",
            seuils=load_seuils("statut: proposes_non_approuves\n"),
        )
        self.assertNotIn("payload_ignore", rapport.motif)
        self.assertEqual(rapport.donnees, "complete")
        self.assertEqual(rapport.motif, ("seuils_non_approuves",))
