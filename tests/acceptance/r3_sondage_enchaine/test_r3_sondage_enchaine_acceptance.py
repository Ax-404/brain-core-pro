"""Le code devra fournir ``MissingRuntimeIdError`` dans
``brain_core.orchestrateur.errors`` : refus typé si l'identifiant de tâche
manque à la reprise, sans nouveau démarrage.

Acceptation R3 : un tick relit la tâche déjà lancée.

Aujourd'hui ``Orchestrateur.tick`` consomme un cycle et s'arrête. Une
boucle ouverte en phase ``execution``, avec ``runtime_id`` et sans
résultat terminé, est relue par ``HarnessExecutionAdapter.query_runtime``
puis ``HarnessPort.query``. ``execute`` et ``HarnessPort.start`` ne sont
pas rappelés. Ce n'est ni un second ``read_once``, ni ``poll_once``.

Si la relecture dit que la tâche est encore en cours, le tick revient
``held`` sur ``execution``. Une seule requête par tick : pas de boucle
sans borne, pas d'attente. Si la relecture dit que la tâche est terminée
(réussite ou échec), le même tick avance l'étape suivante,
``verification``, sans réveil extérieur et sans aller jusqu'à la clôture.
La mission suivante n'est pas démarrée. Une seule boucle reste ouverte.

La reprise visée est une boucle ``execution`` sans ``runtime_id`` et sans
résultat d'exécution. ``MissingRuntimeIdError`` sous-classe
``InvalidOrchestrateurError``. Le message ne recopie ni le titre, ni le
corps, ni le jeton. La phase ``authorization`` sans identifiant reste le
premier démarrage, hors de ce refus.

``_REPO`` est ``Path(__file__).resolve().parents[3]``, la racine du dépôt.
Aucun réseau. Données factices.
"""

from __future__ import annotations

import importlib
import signal
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from brain_core.contracts import MISSION_GO_LABEL
from brain_core.forge.ports import ForgeError, ForgeIssue
from brain_core.harnais import (
    Authorization,
    HarnessExecutionAdapter,
    HarnessPort,
    HarnessResult,
    Runtime,
    RuntimeStatus,
)
from brain_core.lecture import CycleReading, read_once
from brain_core.orchestrateur import (
    InvalidOrchestrateurError,
    LoopPhase,
    Orchestrateur,
    TickOutcome,
    TickResult,
)
from brain_core.orchestrateur.errors import OrchestrateurError


_REPO = Path(__file__).resolve().parents[3]
_DEPOT = "depot/public"
_AUTEUR = "auteur-exemple"
_QUAND = datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc)
_PREMIERE = 2
_SECONDE = 5
_TACHE = "tache-ouverte"
_TITRE = "titre-visible"
_JETON = "jeton-factice"
_CORPS = "\n".join(
    (
        "### OBJECTIF",
        "faire",
        "### FINI QUAND",
        "termine",
        "### JAMAIS",
        "rien",
        "### CRITÈRES D'ACCEPTATION",
        "un critère",
        "### FICHIERS CONCERNÉS",
        "paquet/exemple.py",
        "### HORS PÉRIMÈTRE",
        "hors de ce lot",
        "### TESTS ATTENDUS",
        "unittest du lot",
    )
)
_FICHES = (_TITRE, _CORPS, _JETON, "paquet/exemple.py")


class _LectureInterdite(BaseException):
    """Second cycle : le tick doit relire la tâche, pas la forge."""


class _SommeilInterdit(BaseException):
    """Le tick ne s'endort pas en attendant un réveil extérieur."""


class _SondageNonBorne(BaseException):
    """Plus d'une requête de tâche dans le même tick."""


class _TempsDepasse(BaseException):
    """Le tick ne revient pas."""


class _Horloge:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> datetime:
        self.calls += 1
        return _QUAND


class _Forge:
    def __init__(self, issues: tuple[ForgeIssue, ...]) -> None:
        self.issues = list(issues)
        self.calls: list[str] = []

    def list_issues(self, *, state: str = "open", labels: object = None) -> list[ForgeIssue]:
        del labels
        self.calls.append("list_issues")
        return [issue for issue in self.issues if issue.state == state]

    def get_issue(self, number: int) -> ForgeIssue:
        self.calls.append("get_issue")
        for issue in self.issues:
            if issue.number == number:
                return issue
        raise ForgeError("absente")

    def create_issue(self, **kwargs: object) -> None:
        del kwargs
        self.calls.append("create_issue")

    def add_comment(self, issue_number: int, body: str) -> None:
        del issue_number, body
        self.calls.append("add_comment")

    def open_pull_request(self, **kwargs: object) -> None:
        del kwargs
        self.calls.append("open_pull_request")


class _Transport:
    """Port de tâche factice. ``query`` sert la relecture, ``start`` un démarrage."""

    def __init__(self, status: RuntimeStatus) -> None:
        self.status = status
        self.starts = 0
        self.queries = 0
        self.cancels = 0
        self.identifiants: list[str] = []
        self._dans_ce_tick = 0

    def ouvrir_tick(self) -> None:
        self._dans_ce_tick = 0

    def start(self, task: object, authorization: object) -> Runtime:
        del authorization
        self.starts += 1
        harness_id = getattr(task, "harness_id", "")
        return Runtime(runtime_id="tache-nouvelle", harness_id=harness_id)

    def query(self, runtime: Runtime) -> HarnessResult:
        self.queries += 1
        self._dans_ce_tick += 1
        self.identifiants.append(runtime.runtime_id)
        if self._dans_ce_tick > 1:
            raise _SondageNonBorne()
        return HarnessResult(runtime_id=runtime.runtime_id, status=self.status)

    def cancel(self, runtime: Runtime) -> HarnessResult:
        self.cancels += 1
        return HarnessResult(runtime_id=runtime.runtime_id, status=RuntimeStatus.CANCELLED)


class _Suivi:
    def __init__(self, adapter: HarnessExecutionAdapter) -> None:
        self.requetes: list[str] = []
        origine = adapter.query_runtime

        def enveloppe(request: object, runtime_id: str) -> object:
            self.requetes.append(runtime_id)
            return origine(request, runtime_id)

        adapter.query_runtime = enveloppe


class _Journal:
    def __init__(self, ouvert: dict[str, object] | None) -> None:
        self._open = None if ouvert is None else dict(ouvert)
        self.saved: list[dict[str, object]] = []

    def load_open_loop(self) -> dict[str, object] | None:
        if self._open is None:
            return None
        return dict(self._open)

    def save_open_loop(self, payload: dict[str, object]) -> None:
        self.saved.append(dict(payload))
        if payload.get("finished") is True:
            self._open = None
            return
        self._open = dict(payload)


class _Silencieux:
    def __init__(self, journal: list[str]) -> None:
        self._journal = journal

    def connect(self, *_args: object, **_kwargs: object) -> None:
        self._journal.append("connect")

    def close(self) -> None:
        return None

    def setsockopt(self, *_args: object, **_kwargs: object) -> None:
        return None


def _issue(number: int) -> ForgeIssue:
    return ForgeIssue(
        number=number,
        title=_TITRE,
        body=_CORPS,
        author=_AUTEUR,
        state="open",
        labels=(MISSION_GO_LABEL,),
    )


def _etat(*, runtime: str | None, champ_runtime: bool) -> dict[str, object]:
    brut: dict[str, object] = {
        "repository": _DEPOT,
        "issue_number": _PREMIERE,
        "title": _TITRE,
        "body": _CORPS,
        "author": _AUTEUR,
        "labels": (MISSION_GO_LABEL,),
        "phase": LoopPhase.EXECUTION.value,
        "verification_passed": False,
        "summary": "Tâche en cours.",
    }
    if champ_runtime:
        brut["runtime_id"] = runtime
    return brut


def _refus_absent() -> type[BaseException] | None:
    module = importlib.import_module("brain_core.orchestrateur.errors")
    trouve = getattr(module, "MissingRuntimeIdError", None)
    if isinstance(trouve, type) and issubclass(trouve, BaseException):
        return trouve
    return None


@contextmanager
def _sans_reseau() -> Iterator[list[str]]:
    journal: list[str] = []

    def prise(nom: str):
        def _ouvrir(*_args: object, **_kwargs: object) -> _Silencieux:
            journal.append(nom)
            return _Silencieux(journal)

        return _ouvrir

    with (
        patch("socket.socket", prise("socket")),
        patch("socket.create_connection", prise("connexion")),
    ):
        yield journal


@contextmanager
def _borne() -> Iterator[None]:
    def _lever(_sig: int, _frame: object) -> None:
        raise _TempsDepasse()

    ancien = signal.signal(signal.SIGALRM, _lever)
    signal.setitimer(signal.ITIMER_REAL, 2)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, ancien)


class AcceptationR3SondageEnchaine(unittest.TestCase):
    def test_racine_parents_trois(self) -> None:
        racine = Path(__file__).resolve().parents[3]
        self.assertEqual(_REPO, racine)
        self.assertEqual(Path(__file__).resolve().parents[2].name, "tests")
        self.assertTrue((racine / "src" / "brain_core" / "orchestrateur" / "tick.py").is_file())
        self.assertTrue((racine / "src" / "brain_core" / "harnais" / "port.py").is_file())
        self.assertTrue((racine / "src" / "brain_core" / "sondage.py").is_file())

    def test_relecture_interroge_sans_relancer(self) -> None:
        forge, transport, suivi, journal, orchestrateur, cycle = self._monter(RuntimeStatus.RUNNING)
        resultat = self._tick(orchestrateur, cycle, transport)
        self.assertIs(resultat.outcome, TickOutcome.HELD)
        self.assertIs(resultat.phase, LoopPhase.EXECUTION)
        self.assertIsNone(resultat.execution)
        self.assertFalse(resultat.started)
        self.assertEqual(resultat.active.issue.number, _PREMIERE)  # type: ignore[union-attr]
        self.assertEqual(transport.starts, 0)
        self.assertEqual(transport.queries, 1)
        self.assertEqual(transport.cancels, 0)
        self.assertEqual(transport.identifiants, [_TACHE])
        self.assertEqual(suivi.requetes, [_TACHE])
        self.assertEqual(forge.calls, [])
        self.assertEqual(journal.saved[-1]["runtime_id"], _TACHE)
        self.assertEqual(journal.saved[-1]["issue_number"], _PREMIERE)
        self.assertIs(journal.saved[-1]["finished"], False)
        self._sans_effet(resultat)

    def test_tache_en_cours_tick_borne(self) -> None:
        forge, transport, suivi, _journal, orchestrateur, cycle = self._monter(RuntimeStatus.RUNNING)
        premier = self._tick(orchestrateur, cycle, transport)
        second = self._tick(orchestrateur, cycle, transport)
        self.assertIs(premier.outcome, TickOutcome.HELD)
        self.assertIs(second.outcome, TickOutcome.HELD)
        self.assertIs(premier.phase, LoopPhase.EXECUTION)
        self.assertIs(second.phase, LoopPhase.EXECUTION)
        self.assertIsNone(premier.execution)
        self.assertIsNone(second.execution)
        self.assertEqual(transport.starts, 0)
        self.assertEqual(transport.queries, 2)
        self.assertEqual(suivi.requetes, [_TACHE, _TACHE])
        self.assertEqual(forge.calls, [])
        self.assertEqual(premier.active.issue.number, _PREMIERE)  # type: ignore[union-attr]
        self.assertEqual(second.active.issue.number, _PREMIERE)  # type: ignore[union-attr]

    def test_tache_terminee_avance_etape_suivante(self) -> None:
        _forge, transport, suivi, journal, orchestrateur, cycle = self._monter(RuntimeStatus.SUCCEEDED)
        resultat = self._tick(orchestrateur, cycle, transport)
        self._etape_suivante(resultat, journal, transport, suivi, "succeeded", True)

    def test_tache_echouee_avance_etape_suivante(self) -> None:
        _forge, transport, suivi, journal, orchestrateur, cycle = self._monter(RuntimeStatus.FAILED)
        resultat = self._tick(orchestrateur, cycle, transport)
        self._etape_suivante(resultat, journal, transport, suivi, "failed", False)

    def test_une_seule_boucle_sans_seconde_mission(self) -> None:
        forge, transport, suivi, journal, orchestrateur, cycle = self._monter(RuntimeStatus.RUNNING)
        resultat = self._tick(orchestrateur, cycle, transport)
        self.assertEqual(resultat.active.issue.number, _PREMIERE)  # type: ignore[union-attr]
        self.assertEqual(transport.starts, 0)
        self.assertEqual(suivi.requetes, [_TACHE])
        self.assertEqual(forge.calls, [])
        numeros = [item.get("issue_number") for item in journal.saved]
        self.assertIn(_PREMIERE, numeros)
        self.assertNotIn(_SECONDE, numeros)
        ouvert = journal.load_open_loop()
        self.assertIsNotNone(ouvert)
        self.assertEqual(ouvert["issue_number"], _PREMIERE)  # type: ignore[index]
        self.assertIs(ouvert["finished"], False)  # type: ignore[index]
        self.assertEqual(orchestrateur.active_mission.issue.number, _PREMIERE)  # type: ignore[union-attr]

    def test_identifiant_absent_refus_type(self) -> None:
        self._refus(champ_runtime=False, runtime=None)

    def test_identifiant_nul_refus_type(self) -> None:
        self._refus(champ_runtime=True, runtime=None)

    def _etape_suivante(
        self,
        resultat: TickResult,
        journal: _Journal,
        transport: _Transport,
        suivi: _Suivi,
        statut: str,
        executee: bool,
    ) -> None:
        self.assertIs(resultat.phase, LoopPhase.VERIFICATION)
        self.assertIsNot(resultat.phase, LoopPhase.CLOSURE)
        self.assertIsNot(resultat.outcome, TickOutcome.INACTIVE)
        self.assertIsNot(resultat.outcome, TickOutcome.HALTED)
        self.assertEqual(resultat.active.issue.number, _PREMIERE)  # type: ignore[union-attr]
        self.assertFalse(resultat.closes_issue)
        self._sans_effet(resultat)
        self.assertEqual(transport.starts, 0)
        self.assertEqual(transport.queries, 1)
        self.assertEqual(transport.cancels, 0)
        self.assertEqual(suivi.requetes, [_TACHE])
        self.assertGreaterEqual(len(journal.saved), 1)
        dernier = journal.saved[-1]
        self.assertEqual(dernier["phase"], LoopPhase.VERIFICATION.value)
        self.assertEqual(dernier["issue_number"], _PREMIERE)
        self.assertIs(dernier["finished"], False)
        self.assertEqual(dernier["execution_status"], statut)
        self.assertIs(dernier["executed"], executee)
        self.assertEqual(dernier["runtime_id"], _TACHE)
        self.assertIs(dernier["verification_passed"], False)
        self.assertNotIn(_SECONDE, [item.get("issue_number") for item in journal.saved])
        ouvert = journal.load_open_loop()
        self.assertIsNotNone(ouvert)
        self.assertEqual(ouvert["issue_number"], _PREMIERE)  # type: ignore[index]

    def _refus(self, *, champ_runtime: bool, runtime: str | None) -> None:
        refus = _refus_absent()
        self.assertIsNotNone(refus, "MissingRuntimeIdError manque dans brain_core.orchestrateur.errors")
        self.assertTrue(issubclass(refus, InvalidOrchestrateurError))
        self.assertTrue(issubclass(refus, OrchestrateurError))
        forge, transport, suivi, journal, orchestrateur, cycle = self._monter(
            RuntimeStatus.RUNNING,
            runtime=runtime,
            champ_runtime=champ_runtime,
        )
        with self.assertRaises(refus) as capture:
            self._tick(orchestrateur, cycle, transport)
        texte = str(capture.exception)
        for marque in _FICHES:
            self.assertNotIn(marque, texte)
        self.assertEqual(transport.starts, 0)
        self.assertEqual(transport.queries, 0)
        self.assertEqual(transport.cancels, 0)
        self.assertEqual(suivi.requetes, [])
        self.assertEqual(forge.calls, [])
        self.assertNotIn(_SECONDE, [item.get("issue_number") for item in journal.saved])

    def _monter(
        self,
        status: RuntimeStatus,
        *,
        runtime: str | None = _TACHE,
        champ_runtime: bool = True,
    ) -> tuple[_Forge, _Transport, _Suivi, _Journal, Orchestrateur, CycleReading]:
        forge = _Forge((_issue(_PREMIERE), _issue(_SECONDE)))
        horloge = _Horloge()
        cycle = read_once(
            forge,
            repository=_DEPOT,
            clock=horloge,
            authorized_authors=(_AUTEUR,),
        )
        self.assertFalse(cycle.halted)
        self.assertEqual({mission.issue.number for mission in cycle.missions}, {_PREMIERE, _SECONDE})
        forge.calls.clear()
        self.assertEqual(horloge.calls, 1)
        transport = _Transport(status)
        adapter = HarnessExecutionAdapter(transport, authorization=Authorization(_JETON))
        self.assertIsInstance(adapter._port, HarnessPort)
        suivi = _Suivi(adapter)
        journal = _Journal(_etat(runtime=runtime, champ_runtime=champ_runtime))
        orchestrateur = Orchestrateur(
            repository=_DEPOT,
            forge=forge,
            adapter=adapter,
            clock=horloge,
            authorized_authors=(_AUTEUR,),
            journal=journal,
        )
        return forge, transport, suivi, journal, orchestrateur, cycle

    def _tick(self, orchestrateur: Orchestrateur, cycle: CycleReading, transport: _Transport) -> TickResult:
        transport.ouvrir_tick()
        with (
            _sans_reseau() as journal,
            _borne(),
            patch("brain_core.orchestrateur.tick.read_once", side_effect=_LectureInterdite),
            patch("time.sleep", side_effect=_SommeilInterdit),
        ):
            resultat = orchestrateur.tick(cycle)
        self.assertEqual(journal, [])
        return resultat

    def _sans_effet(self, resultat: TickResult) -> None:
        self.assertFalse(resultat.merges)
        self.assertFalse(resultat.deploys)
        self.assertFalse(resultat.comments)
        self.assertFalse(resultat.closes_issue)


if __name__ == "__main__":
    unittest.main()
