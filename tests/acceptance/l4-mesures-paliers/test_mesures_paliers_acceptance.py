"""Acceptation L4 : mesures Axel/retours et proposition sans écriture de palier."""

from __future__ import annotations

import hashlib
import unittest
from datetime import datetime, timezone
from pathlib import Path

from brain_core.autonomy.levels import AutonomyLevel
from brain_core.cycle_journal import write_axel_solicitation, write_retour_arriere
from brain_core.mesures_paliers import (
    SEUILS_REL,
    SeuilsPalier,
    format_rapport,
    load_seuils,
    propose_palier,
)


ROOT = Path(__file__).resolve().parents[3]
POLICY = ROOT / "docs" / "politique-autonomie.yml"
POLICY_PKG = ROOT / "src" / "brain_core" / "politique-autonomie.yml"
SEUILS = ROOT / SEUILS_REL
MODULE = ROOT / "src" / "brain_core" / "mesures_paliers.py"
JOURNAL = ROOT / "src" / "brain_core" / "cycle_journal.py"

_T0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
_T1 = datetime(2026, 12, 1, 10, 30, 0, tzinfo=timezone.utc)
_T2 = datetime(2026, 12, 1, 11, 0, 0, tzinfo=timezone.utc)
_T3 = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)
_T4 = datetime(2026, 12, 1, 13, 0, 0, tzinfo=timezone.utc)
_T5 = datetime(2026, 12, 1, 14, 0, 0, tzinfo=timezone.utc)


def _approved(**overrides: object) -> SeuilsPalier:
    base = {
        "statut": "approuves",
        "missions_min": 2,
        "temps_axel_median_max_s": 3600,
        "retours_arriere_max": 0,
        "source": "test",
        "empreinte": "test",
    }
    base.update(overrides)
    return SeuilsPalier(**base)  # type: ignore[arg-type]


def _require(payload: object) -> dict[str, object]:
    if payload is None:
        raise AssertionError("payload de mesure manquant")
    if not isinstance(payload, dict):
        raise AssertionError("payload de mesure illisible")
    return dict(payload)


def _pair(issue: int, start: datetime, end: datetime, tag: str) -> list[dict[str, object]]:
    a = write_axel_solicitation(
        phase="start",
        event_id=f"{tag}-start",
        repository="owner/repo",
        read_at=start,
        issue=issue,
    )
    b = write_axel_solicitation(
        phase="end",
        event_id=f"{tag}-end",
        repository="owner/repo",
        read_at=end,
        issue=issue,
    )
    return [_require(a), _require(b)]


class TestL4MesuresPaliersAcceptance(unittest.TestCase):
    def test_repo_seuils_are_approved(self) -> None:
        seuils = load_seuils()
        self.assertEqual(seuils.statut, "approuves")
        self.assertTrue(seuils.approuves)
        self.assertEqual(seuils.missions_min, 15)
        self.assertEqual(seuils.temps_axel_median_max_s, 3600)
        self.assertEqual(seuils.retours_arriere_max, 2)
        text = SEUILS.read_text(encoding="utf-8")
        self.assertIn("missions_min", text)
        self.assertIn("temps_axel_median_max_s", text)
        self.assertIn("retours_arriere_max", text)
        self.assertNotIn("absentes ici à dessein", text)

    def test_insufficient_data_keeps_current_level(self) -> None:
        rapport = propose_palier((), palier_actuel="A1", seuils=_approved())
        self.assertEqual(rapport.donnees, "insuffisante")
        self.assertEqual(rapport.palier_propose, "A1")
        self.assertEqual(rapport.palier_actuel, "A1")

    def test_partial_data_keeps_current_level(self) -> None:
        start = _require(
            write_axel_solicitation(
                phase="start",
                event_id="only-start",
                repository="owner/repo",
                read_at=_T0,
                issue=7,
            )
        )
        rapport = propose_palier([start], palier_actuel="A0", seuils=_approved())
        self.assertEqual(rapport.donnees, "partielle")
        self.assertEqual(rapport.palier_propose, "A0")

    def test_duplicate_events_are_idempotent(self) -> None:
        rows = _pair(3, _T0, _T1, "dup")
        rows_dup = rows + [dict(rows[0]), dict(rows[1])]
        first = propose_palier(rows, palier_actuel="A0", seuils=_approved())
        second = propose_palier(rows_dup, palier_actuel="A0", seuils=_approved())
        self.assertEqual(first.temps_axel_total_s, second.temps_axel_total_s)
        self.assertEqual(first.missions_observees, second.missions_observees)
        self.assertEqual(first.temps_axel_total_s, 1800)

    def test_out_of_order_and_bad_clock(self) -> None:
        end_first = _require(
            write_axel_solicitation(
                phase="end",
                event_id="oo-end",
                repository="owner/repo",
                read_at=_T0,
                issue=4,
            )
        )
        start_late = _require(
            write_axel_solicitation(
                phase="start",
                event_id="oo-start",
                repository="owner/repo",
                read_at=_T1,
                issue=4,
            )
        )
        bad = {
            "kind": "axel",
            "ts": "2026-12-01 10:00:00",
            "decision": "start",
            "reason": "solicitation",
            "event": "bad-clock",
            "issue": 5,
            "repository": "owner/repo",
        }
        rapport = propose_palier(
            [end_first, start_late, bad],
            palier_actuel="A0",
            seuils=_approved(),
        )
        self.assertIn(rapport.donnees, {"partielle", "insuffisante"})
        self.assertEqual(rapport.palier_propose, "A0")
        self.assertTrue({"out_of_order", "bad_clock"} & set(rapport.motif))

    def test_valid_pair_then_inverted_stays_partial(self) -> None:
        """Paire valide puis sollicitation inversée : pas de montée."""
        rows = (
            _pair(1, _T0, _T1, "ok1")
            + _pair(2, _T2, _T3, "ok2")
            + [
                _require(
                    write_axel_solicitation(
                        phase="end",
                        event_id="inv-end",
                        repository="owner/repo",
                        read_at=_T4,
                        issue=1,
                    )
                ),
                _require(
                    write_axel_solicitation(
                        phase="start",
                        event_id="inv-start",
                        repository="owner/repo",
                        read_at=_T5,
                        issue=1,
                    )
                ),
            ]
        )
        rapport = propose_palier(rows, palier_actuel="A0", seuils=_approved())
        self.assertEqual(rapport.donnees, "partielle")
        self.assertIn("out_of_order", rapport.motif)
        self.assertEqual(rapport.palier_propose, "A0")
        self.assertEqual(rapport.palier_actuel, "A0")

    def test_complete_with_approved_seuils_can_propose_one_step(self) -> None:
        rows = _pair(1, _T0, _T1, "m1") + _pair(2, _T2, _T3, "m2")
        rapport = propose_palier(rows, palier_actuel=AutonomyLevel.A0, seuils=_approved())
        self.assertEqual(rapport.donnees, "complete")
        self.assertEqual(rapport.palier_actuel, "A0")
        self.assertEqual(rapport.palier_propose, "A1")
        self.assertIn("seuils_atteints", rapport.motif)
        text = format_rapport(rapport)
        self.assertIn("palier_propose: A1", text)
        self.assertIn("donnees: complete", text)

    def test_approved_repo_seuils_stay_current_below_minimum(self) -> None:
        rows = _pair(1, _T0, _T1, "u1") + _pair(2, _T2, _T3, "u2")
        rapport = propose_palier(rows, palier_actuel="A0", seuils=load_seuils())
        self.assertEqual(rapport.palier_propose, "A0")
        self.assertIn("seuils_non_atteints", rapport.motif)
        self.assertNotIn("seuils_non_approuves", rapport.motif)

    def test_retours_are_counted_environment_rollback_ignored(self) -> None:
        rows = _pair(9, _T0, _T1, "r1")
        retour = _require(
            write_retour_arriere(
                kind="revert",
                event_id="rev-1",
                repository="owner/repo",
                read_at=_T2,
                issue=9,
            )
        )
        env = {
            "kind": "environment",
            "ts": "2026-12-01T11:00:00Z",
            "decision": "accepted",
            "reason": "rollback",
            "repository": "owner/repo",
            "environment": "staging",
        }
        rapport = propose_palier(
            rows + [retour, env],
            palier_actuel="A1",
            seuils=_approved(retours_arriere_max=0),
        )
        self.assertEqual(rapport.retours_arriere["revert"], 1)
        self.assertEqual(rapport.retours_arriere["rollback"], 0)
        self.assertEqual(rapport.palier_propose, "A1")
        self.assertIn("seuils_non_atteints", rapport.motif)

    def test_clock_is_injected_not_wall_clock(self) -> None:
        fixed = datetime(2020, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
        payload = _require(
            write_axel_solicitation(
                phase="start",
                event_id="clock",
                repository="owner/repo",
                read_at=fixed,
                mission="m-clock",
            )
        )
        self.assertEqual(payload["ts"], "2020-01-02T03:04:05Z")

    def test_propose_does_not_write_policy_or_autonomy_level(self) -> None:
        before_docs = POLICY.read_bytes()
        before_pkg = POLICY_PKG.read_bytes()
        digest_before = hashlib.sha256(before_docs + before_pkg).hexdigest()
        rows = _pair(1, _T0, _T1, "w1") + _pair(2, _T2, _T3, "w2")
        rapport = propose_palier(rows, palier_actuel="A0", seuils=_approved())
        self.assertEqual(rapport.palier_propose, "A1")
        after_docs = POLICY.read_bytes()
        after_pkg = POLICY_PKG.read_bytes()
        self.assertEqual(before_docs, after_docs)
        self.assertEqual(before_pkg, after_pkg)
        self.assertEqual(digest_before, hashlib.sha256(after_docs + after_pkg).hexdigest())
        self.assertIs(AutonomyLevel.A0, AutonomyLevel("A0"))
        source = MODULE.read_text(encoding="utf-8")
        self.assertNotIn("write_text", source)
        self.assertNotIn("Path.open", source)
        self.assertIn("read_text", source)
        self.assertNotIn("politique-autonomie", source)
        journal = JOURNAL.read_text(encoding="utf-8")
        self.assertIn("write_axel_solicitation", journal)
        self.assertNotIn("politique-autonomie", journal)


if __name__ == "__main__":
    unittest.main()
