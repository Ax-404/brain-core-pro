"""Acceptation R2 : plafond de corrections et escalade unique.

Contrat de ``MemoryCorrectionLedger.note`` et de ``PostgresCorrectionStore``.
``_REPO`` est ``Path(__file__).resolve().parents[3]``, la racine du dépôt.
``parents[2]`` est ``tests/``.

``CEILING`` vaut 2. Le premier et le deuxième échecs distincts sont
``counted``, ``relaunch`` vrai, sans escalade. Le troisième échec distinct
est ``stopped``, motif ``plafond_corrections``, ``relaunch`` faux, cible
bloquée. ``AlertPort.emit`` reçoit une seule escalade :

- un objet qui porte ces attributs, ou ces champs nommés ;
- ``reason`` vaut ``plafond_corrections`` ;
- ``target_kind`` vaut ``issue`` ou ``pull`` ;
- ``target_number`` est un entier ;
- ``attempts`` vaut 2 ;
- ``source`` vaut ``tests`` ou ``recette`` ;
- ``summary`` est un résumé court, sans titre, sans corps, sans secret,
  sans saut de ligne.

Le même SHA rend ``replay`` et ne réémet pas. Une tentative nouvelle sur
une cible déjà bloquée ne réémet pas. Un commentaire ou un changement
humain, strictement postérieur, remet le compteur à zéro. Le cycle suivant
qui atteint le plafond réémet une fois. Un commit, un login qui se termine
par ``[bot]``, le compte de service ou ``cursor-agent`` ne remettent pas
le compteur à zéro.

Après redémarrage, ``refusal`` reste ``plafond_corrections`` et
l'orchestrateur ne choisit pas la mission. ``JournalAlert`` écrit une ligne
``event=alerte reason=plafond_corrections`` sans titre, sans corps, sans
secret et sans injection de journal. ``add_comment`` n'est pas appelé.
Aucun réseau.

``Orchestrateur._claim`` interroge d'abord le disjoncteur, puis le plafond,
puis le garde-fou de ``garde.py``.
"""

from __future__ import annotations

import ast
import logging
import unittest
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from brain_core.contracts import (
    MISSION_GO_LABEL,
    IssueRef,
    Mission,
    MissionDecision,
    MissionStatus,
)
from brain_core.corrections import (
    CEILING,
    REASON,
    CorrectionDecision,
    CorrectionRequest,
    CorrectionSignal,
    JournalAlert,
    MemoryCorrectionLedger,
)
from brain_core.garde import SERVICE_ACTOR, GuardDecision, MemoryGuard
from brain_core.lecture import CycleReading, QualifiedIssue
from brain_core.orchestrateur import Orchestrateur, TickOutcome
from brain_core.persistence.correction_store import PostgresCorrectionStore


_REPO = Path(__file__).resolve().parents[3]
_CORRECTIONS = _REPO / "src" / "brain_core" / "corrections.py"
_MAGASIN = _REPO / "src" / "brain_core" / "persistence" / "correction_store.py"
_TICK = _REPO / "src" / "brain_core" / "orchestrateur" / "tick.py"
_DEPOT = "example.invalid/org/projet"
_QUAND = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
_HUMAIN = "acteur-exemple"
_TITRE = "titre-visible"
_CORPS = "corps-visible"
_JETON = "jeton-visible"
_INJECTION = "reason=injecte"
_INTERDITS = (_TITRE, _CORPS, _JETON, _INJECTION)
_LOGIN_SALE = f"{_TITRE} {_CORPS} {_JETON}\n{_INJECTION}"
_MOTIF = "plafond_corrections"
_CHAMPS = ("reason", "target_kind", "target_number", "attempts", "source", "summary")
_FICHE = "\n".join(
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


def _instant(secondes: int) -> datetime:
    return _QUAND + timedelta(seconds=secondes)


def _essai(source: str, kind: str, number: int, rang: int) -> str:
    empreinte = f"{rang:040x}"
    if source == "recette":
        return f"recette:{empreinte}:{kind}:{number}"
    return f"tests:{empreinte}:{number}"


def _demande(
    kind: str,
    number: int,
    source: str,
    attempt: str,
    now: datetime,
    signals: tuple[CorrectionSignal, ...] = (),
) -> CorrectionRequest:
    return CorrectionRequest(kind, number, source, attempt, now, signals)


def _lire(avis: object) -> dict[str, object]:
    if isinstance(avis, Mapping):
        return {nom: avis[nom] if nom in avis else None for nom in _CHAMPS}
    return {nom: getattr(avis, nom, None) for nom in _CHAMPS}


class _Captage:
    """Port d'alerte. ``emit`` accepte un objet ou des champs nommés."""

    def __init__(self) -> None:
        self.avis: list[object] = []

    def emit(self, avis: object | None = None, **champs: object) -> None:
        if avis is not None:
            self.avis.append(avis)
            return
        if len(champs) == 1:
            self.avis.append(next(iter(champs.values())))
            return
        if champs:
            self.avis.append(champs)
            return
        self.avis.append(None)


class _Silencieux:
    def __init__(self, journal: list[str]) -> None:
        self._journal = journal

    def connect(self, *_args: object, **_kwargs: object) -> None:
        self._journal.append("connect")

    def close(self) -> None:
        return None

    def setsockopt(self, *_args: object, **_kwargs: object) -> None:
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


class _Lignes:
    def __init__(self, base: _Base) -> None:
        self._base = base
        self._une: tuple[object, ...] | None = None

    def execute(self, query: str, params: object = None) -> None:
        self._une = self._base.apply(query, params)

    def fetchone(self) -> tuple[object, ...] | None:
        return self._une

    def fetchall(self) -> list[tuple[object, ...]]:
        if self._une is None:
            return []
        return [self._une]

    def close(self) -> None:
        return None


class _Base:
    def __init__(self) -> None:
        self.counters: dict[tuple[object, ...], tuple[object, ...]] = {}
        self.attempts: dict[tuple[object, ...], tuple[object, ...]] = {}

    def cursor(self) -> _Lignes:
        return _Lignes(self)

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None

    def close(self) -> None:
        return None

    def apply(self, query: str, params: object) -> tuple[object, ...] | None:
        if "pg_advisory_xact_lock" in query:
            return None
        if not isinstance(params, tuple):
            raise RuntimeError("paramètres illisibles")
        if "SELECT blocked FROM correction_counter" in query:
            row = self.counters.get((params[0], "issue", params[1]))
            if row is None:
                return None
            return (row[2],)
        if "FROM correction_counter" in query:
            return self.counters.get((params[0], params[1], params[2]))
        if "FROM correction_attempt" in query:
            return self.attempts.get((params[0], params[1], params[2], params[3]))
        if "INSERT INTO correction_counter" in query:
            self.counters[(params[0], params[1], params[2])] = (params[3], params[4], params[5])
            return None
        if "INSERT INTO correction_attempt" in query:
            self.attempts[(params[0], params[1], params[2], params[3])] = (
                params[4],
                params[5],
                params[6],
            )
            return None
        raise RuntimeError("requête inattendue")


class _Adaptateur:
    def __init__(self) -> None:
        self.appels: list[object] = []

    def execute(self, request: object) -> object:
        self.appels.append(request)
        raise RuntimeError("exécution")


class _Forge:
    def __init__(self) -> None:
        self.commentaires: list[tuple[int, str]] = []

    def add_comment(self, issue_number: int, body: str) -> None:
        self.commentaires.append((issue_number, body))

    def list_issues(self, *, state: str = "open", labels: object = None) -> list[object]:
        del state, labels
        return []

    def get_issue(self, number: int) -> object:
        del number
        raise RuntimeError("lecture")


class _Garde:
    def __init__(self) -> None:
        self.appels = 0

    def __call__(self, **kwargs: object) -> GuardDecision:
        self.appels += 1
        number = kwargs["issue_number"]
        if type(number) is not int:
            raise RuntimeError("numéro")
        return GuardDecision("launched", "premier", number)


class _Plafond:
    def __init__(self, actif: bool) -> None:
        self.actif = actif
        self.appels = 0

    def __call__(self, number: int) -> GuardDecision | None:
        self.appels += 1
        if not self.actif:
            return None
        return GuardDecision("refused", _MOTIF, number)


def _methode(source: str, classe: str, nom: str) -> ast.FunctionDef | None:
    arbre = ast.parse(source)
    for noeud in arbre.body:
        if not isinstance(noeud, ast.ClassDef) or noeud.name != classe:
            continue
        for item in noeud.body:
            if isinstance(item, ast.FunctionDef) and item.name == nom:
                return item
    return None


def _appels_self(fonction: ast.FunctionDef) -> list[str]:
    trouves: list[str] = []

    def visiter(noeud: ast.AST) -> None:
        for enfant in ast.iter_child_nodes(noeud):
            if (
                isinstance(enfant, ast.Call)
                and isinstance(enfant.func, ast.Attribute)
                and isinstance(enfant.func.value, ast.Name)
                and enfant.func.value.id == "self"
            ):
                trouves.append(enfant.func.attr)
            visiter(enfant)

    visiter(fonction)
    return trouves


def _cycle(number: int) -> CycleReading:
    ref = IssueRef(_DEPOT, number)
    mission = Mission(
        issue=ref,
        title="sujet",
        body=_FICHE,
        author=_HUMAIN,
        labels=(MISSION_GO_LABEL,),
    )
    decision = MissionDecision(
        status=MissionStatus.ELIGIBLE,
        eligible=True,
        halted=False,
        mission=mission,
    )
    qualifiee = QualifiedIssue(
        ref=ref,
        title="sujet",
        body=_FICHE,
        author=_HUMAIN,
        labels=(MISSION_GO_LABEL,),
        decision=decision,
        state="open",
        updated_at=_QUAND,
    )
    return CycleReading(
        read_at=_QUAND,
        halted=False,
        halt_cause=None,
        error_type=None,
        error_message=None,
        qualified=(qualifiee,),
        missions=(mission,),
        waiting=(),
        refused=(),
    )


class TestR2BoucleCorrectionEscaladeAcceptance(unittest.TestCase):
    def test_racine_parents_trois(self) -> None:
        ici = Path(__file__).resolve()
        self.assertEqual(ici.parents[2].name, "tests")
        self.assertEqual(ici.parents[3], _REPO)
        self.assertTrue(_CORRECTIONS.is_file())
        self.assertTrue(_MAGASIN.is_file())
        self.assertTrue(_TICK.is_file())

    def test_deux_premiers_echecs_comptent_sans_escalade(self) -> None:
        self.assertEqual(CEILING, 2)
        self.assertEqual(REASON, _MOTIF)
        for kind, number in (("issue", 4), ("pull", 8)):
            for source in ("tests", "recette"):
                with self.subTest(kind=kind, source=source):
                    port = _Captage()
                    livre = MemoryCorrectionLedger(_DEPOT, alert=port)
                    premier, second = self._deux(livre, kind, number, source)
                    self.assertEqual((premier.outcome, premier.reason), ("counted", source))
                    self.assertEqual(premier.attempts, 1)
                    self.assertIs(premier.relaunch, True)
                    self.assertEqual((second.outcome, second.reason), ("counted", source))
                    self.assertEqual(second.attempts, 2)
                    self.assertIs(second.relaunch, True)
                    self.assertEqual(port.avis, [])
                    self.assertIs(self._bloque(livre, kind, number), False)
                    if kind == "issue":
                        self.assertIsNone(livre.refusal(number))

    def test_troisieme_echec_escalade_une_fois(self) -> None:
        for kind, number in (("issue", 4), ("pull", 8)):
            for source in ("tests", "recette"):
                with self.subTest(kind=kind, source=source):
                    port = _Captage()
                    livre = MemoryCorrectionLedger(_DEPOT, alert=port)
                    self._deux(livre, kind, number, source)
                    self.assertEqual(port.avis, [])
                    arret = self._noter(livre, kind, number, source, 3, sale=True)
                    self.assertEqual(arret.outcome, "stopped")
                    self.assertEqual(arret.reason, _MOTIF)
                    self.assertIs(arret.relaunch, False)
                    self.assertEqual(arret.attempts, 2)
                    self.assertIs(self._bloque(livre, kind, number), True)
                    if kind == "issue":
                        self.assertEqual(
                            livre.refusal(number),
                            GuardDecision("refused", _MOTIF, number),
                        )
                    self.assertEqual(len(port.avis), 1)
                    self._escalade(port.avis[0], kind, number, source)

    def test_rejeu_et_cible_bloquee_sans_seconde_escalade(self) -> None:
        for kind, number in (("issue", 4), ("pull", 8)):
            with self.subTest(kind=kind):
                port = _Captage()
                livre = MemoryCorrectionLedger(_DEPOT, alert=port)
                self._deux(livre, kind, number, "tests")
                arret = self._noter(livre, kind, number, "tests", 3, sale=False)
                self.assertEqual(arret.outcome, "stopped")
                self.assertEqual(len(port.avis), 1)
                rejeu = self._noter(livre, kind, number, "tests", 3, sale=False)
                self.assertEqual(rejeu.outcome, "replay")
                self.assertIs(rejeu.relaunch, False)
                self.assertEqual(rejeu.reason, _MOTIF)
                self.assertEqual(len(port.avis), 1)
                suite = self._noter(livre, kind, number, "recette", 4, sale=False)
                self.assertEqual(suite.reason, _MOTIF)
                self.assertIs(suite.relaunch, False)
                self.assertEqual(suite.attempts, 2)
                self.assertEqual(len(port.avis), 1)
                self.assertIs(self._bloque(livre, kind, number), True)

    def test_humain_remet_a_zero_et_reemet_une_fois(self) -> None:
        for genre in ("comment", "change"):
            with self.subTest(genre=genre):
                port = _Captage()
                livre = MemoryCorrectionLedger(_DEPOT, alert=port)
                number = 5
                self._deux(livre, "issue", number, "tests")
                self._noter(livre, "issue", number, "tests", 3, sale=False)
                self.assertEqual(len(port.avis), 1)
                autre = self._noter(livre, "pull", 8, "tests", 1, sale=False)
                self.assertEqual((autre.outcome, autre.attempts), ("counted", 1))
                self.assertIs(autre.relaunch, True)
                self.assertEqual(len(port.avis), 1)
                livre.observe(
                    "issue",
                    number,
                    (CorrectionSignal(genre, _HUMAIN, _instant(0)),),
                )
                self.assertIs(self._bloque(livre, "issue", number), True)
                self.assertEqual(self._tentatives(livre, "issue", number), 2)
                for decision in self._sans_remise(livre, number):
                    self.assertEqual(decision.reason, _MOTIF)
                    self.assertIs(decision.relaunch, False)
                    self.assertEqual(decision.attempts, 2)
                self.assertIs(self._bloque(livre, "issue", number), True)
                self.assertEqual(len(port.avis), 1)
                livre.observe(
                    "issue",
                    number,
                    (CorrectionSignal(genre, _HUMAIN, _instant(86_400)),),
                )
                self.assertIs(self._bloque(livre, "issue", number), False)
                self.assertEqual(self._tentatives(livre, "issue", number), 0)
                self.assertIsNone(livre.refusal(number))
                self.assertEqual(len(port.avis), 1)
                relance, suivante = self._deux(livre, "issue", number, "recette", depart=20)
                self.assertEqual(relance.outcome, "counted")
                self.assertEqual(suivante.attempts, 2)
                self.assertIs(suivante.relaunch, True)
                self.assertEqual(len(port.avis), 1)
                encore = self._noter(livre, "issue", number, "tests", 22, sale=True)
                self.assertEqual(encore.outcome, "stopped")
                self.assertEqual(encore.reason, _MOTIF)
                self.assertIs(encore.relaunch, False)
                self.assertEqual(encore.attempts, 2)
                self.assertEqual(len(port.avis), 2)
                self._escalade(port.avis[1], "issue", number, "tests")
                maintien = self._noter(livre, "issue", number, "tests", 23, sale=False)
                self.assertIs(maintien.relaunch, False)
                self.assertEqual(len(port.avis), 2)

    def test_redemarrage_garde_le_blocage(self) -> None:
        port = _Captage()
        livre = MemoryCorrectionLedger(_DEPOT, alert=port)
        number = 7
        self._deux(livre, "issue", number, "tests")
        self._noter(livre, "issue", number, "tests", 3, sale=False)
        etats, vus = livre.snapshot()
        reprise = MemoryCorrectionLedger(_DEPOT, etats, vus)
        self.assertEqual(reprise.refusal(number), GuardDecision("refused", _MOTIF, number))
        self.assertIsNone(reprise.refusal(99))
        cycle = _cycle(number)
        forge = _Forge()
        adaptateur = _Adaptateur()
        ferme = Orchestrateur(repository=_DEPOT, forge=forge, adapter=adaptateur)
        ferme.use_correction_gate(reprise.refusal)
        refuse = ferme.tick(cycle)
        self.assertIs(refuse.outcome, TickOutcome.INACTIVE)
        self.assertIsNone(refuse.execution)
        self.assertIsNone(refuse.active)
        self.assertEqual(adaptateur.appels, [])
        self.assertEqual(forge.commentaires, [])
        self.assertIs(refuse.deploys, False)
        self.assertIs(refuse.comments, False)
        self.assertIs(refuse.merges, False)
        self.assertIs(refuse.closes_issue, False)
        ouvert = Orchestrateur(repository=_DEPOT, forge=_Forge(), adapter=_Adaptateur())
        tenu = ouvert.tick(cycle)
        self.assertIs(tenu.outcome, TickOutcome.HELD)
        self.assertIsNotNone(tenu.active)
        if tenu.active is not None:
            self.assertEqual(tenu.active.issue.number, number)

    def test_magasin_redemarre_sans_seconde_escalade(self) -> None:
        port = _Captage()
        base = _Base()
        number = 6
        magasin = PostgresCorrectionStore(base, _DEPOT, port)
        self._deux(magasin, "issue", number, "recette")
        self._noter(magasin, "issue", number, "recette", 3, sale=False)
        self.assertEqual(len(port.avis), 1)
        rejeu = self._noter(magasin, "issue", number, "recette", 3, sale=False)
        self.assertEqual(rejeu.outcome, "replay")
        self.assertEqual(len(port.avis), 1)
        reprise = PostgresCorrectionStore(base, _DEPOT, port)
        self.assertEqual(reprise.refusal(number), GuardDecision("refused", _MOTIF, number))
        suite = self._noter(reprise, "issue", number, "tests", 4, sale=False)
        self.assertEqual(suite.reason, _MOTIF)
        self.assertIs(suite.relaunch, False)
        self.assertEqual(suite.attempts, 2)
        self.assertEqual(len(port.avis), 1)
        frais = PostgresCorrectionStore(base, _DEPOT, port)
        self.assertEqual(frais.refusal(number), GuardDecision("refused", _MOTIF, number))

    def test_journal_sans_titre_corps_secret_ni_injection(self) -> None:
        livre = MemoryCorrectionLedger(_DEPOT)
        self._deux(livre, "issue", 4, "tests")
        with self.assertLogs("brain_core.corrections", level="WARNING") as captured:
            decision = self._noter(livre, "issue", 4, "tests", 3, sale=True)
        self.assertEqual(decision.outcome, "stopped")
        self.assertEqual(len(captured.records), 1)
        self.assertEqual(len(captured.output), 1)
        record = captured.records[0]
        self.assertEqual(record.name, "brain_core.corrections")
        self.assertEqual(record.levelno, logging.WARNING)
        message = record.getMessage()
        self.assertIn("event=alerte", message)
        self.assertIn("reason=plafond_corrections", message)
        self.assertNotIn("\n", message)
        self.assertNotIn("\r", message)
        for jeton in _INTERDITS:
            self.assertNotIn(jeton, message)
            self.assertNotIn(jeton, captured.output[0])
        self.assertIsInstance(JournalAlert(), JournalAlert)

    def test_ordre_refus_disjoncteur_puis_plafond_puis_garde(self) -> None:
        source = _TICK.read_text(encoding="utf-8")
        arbre = ast.parse(source)
        importe = False
        for noeud in arbre.body:
            if isinstance(noeud, ast.ImportFrom) and noeud.module == "brain_core.garde":
                for alias in noeud.names:
                    if alias.name == "MemoryGuard" and alias.asname is None:
                        importe = True
        self.assertIs(importe, True)
        claim = _methode(source, "Orchestrateur", "_claim")
        self.assertIsInstance(claim, ast.FunctionDef)
        if not isinstance(claim, ast.FunctionDef):
            return
        self.assertEqual(
            _appels_self(claim)[:3],
            ["_breaker_stop", "_blocked", "_guard_claim"],
        )
        garde = _methode(source, "Orchestrateur", "_guard_claim")
        self.assertIsInstance(garde, ast.FunctionDef)
        if not isinstance(garde, ast.FunctionDef):
            return
        noms = {noeud.id for noeud in ast.walk(garde) if isinstance(noeud, ast.Name)}
        self.assertIn("MemoryGuard", noms)
        self.assertEqual(MemoryGuard().__class__.__module__, "brain_core.garde")
        cycle = _cycle(11)
        self._ordre(cycle, disjoncteur=True, plafond=True, garde_atteint=False)
        self._ordre(cycle, disjoncteur=False, plafond=True, garde_atteint=False)
        self._ordre(cycle, disjoncteur=False, plafond=False, garde_atteint=True)

    def test_aucune_ecriture_reseau_ni_commentaire(self) -> None:
        for chemin in (_CORRECTIONS, _MAGASIN):
            texte = chemin.read_text(encoding="utf-8")
            self.assertNotIn("add_comment", texte)
            self.assertNotIn("socket", texte)
            self.assertNotIn("urllib", texte)
            self.assertNotIn("http.client", texte)
            self.assertNotIn("requests", texte)
        port = _Captage()
        forge = _Forge()
        with _sans_reseau() as journal:
            livre = MemoryCorrectionLedger(_DEPOT, alert=port)
            self._deux(livre, "issue", 7, "tests")
            self._noter(livre, "issue", 7, "tests", 3, sale=True)
            etats, vus = livre.snapshot()
            reprise = MemoryCorrectionLedger(_DEPOT, etats, vus)
            ferme = Orchestrateur(repository=_DEPOT, forge=forge, adapter=_Adaptateur())
            ferme.use_correction_gate(reprise.refusal)
            resultat = ferme.tick(_cycle(7))
        self.assertEqual(journal, [])
        self.assertEqual(forge.commentaires, [])
        self.assertIs(resultat.outcome, TickOutcome.INACTIVE)
        self.assertIs(resultat.comments, False)

    def _deux(
        self,
        livre: MemoryCorrectionLedger | PostgresCorrectionStore,
        kind: str,
        number: int,
        source: str,
        depart: int = 1,
    ) -> tuple[CorrectionDecision, CorrectionDecision]:
        premier = self._noter(livre, kind, number, source, depart, sale=False)
        second = self._noter(livre, kind, number, source, depart + 1, sale=False)
        return premier, second

    def _noter(
        self,
        livre: MemoryCorrectionLedger | PostgresCorrectionStore,
        kind: str,
        number: int,
        source: str,
        rang: int,
        *,
        sale: bool,
    ) -> CorrectionDecision:
        signaux: tuple[CorrectionSignal, ...] = ()
        if sale:
            signaux = (CorrectionSignal("commit", _LOGIN_SALE, _instant(rang)),)
        return livre.note(
            _demande(
                kind,
                number,
                source,
                _essai(source, kind, number, rang),
                _instant(rang),
                signaux,
            )
        )

    def _sans_remise(
        self,
        livre: MemoryCorrectionLedger,
        number: int,
    ) -> tuple[CorrectionDecision, ...]:
        essais = (
            (4, (CorrectionSignal("commit", "cursor-agent", _instant(4)),)),
            (5, (CorrectionSignal("comment", SERVICE_ACTOR, _instant(5)),)),
            (6, (CorrectionSignal("comment", "cursor-agent", _instant(6)),)),
            (7, (CorrectionSignal("change", "relais[bot]", _instant(7)),)),
            (8, (CorrectionSignal("commit", _HUMAIN, _instant(8)),)),
        )
        decisions: list[CorrectionDecision] = []
        for rang, signaux in essais:
            decisions.append(
                livre.note(
                    _demande(
                        "issue",
                        number,
                        "tests",
                        _essai("tests", "issue", number, rang),
                        _instant(rang),
                        signaux,
                    )
                )
            )
        return tuple(decisions)

    def _bloque(self, livre: MemoryCorrectionLedger, kind: str, number: int) -> bool:
        etats, _vus = livre.snapshot()
        self.assertIn((kind, number), etats)
        return bool(getattr(etats[(kind, number)], "blocked"))

    def _tentatives(self, livre: MemoryCorrectionLedger, kind: str, number: int) -> int:
        etats, _vus = livre.snapshot()
        self.assertIn((kind, number), etats)
        valeur = getattr(etats[(kind, number)], "attempts")
        self.assertIs(type(valeur), int)
        return valeur

    def _escalade(self, avis: object, kind: str, number: int, source: str) -> None:
        lu = _lire(avis)
        self.assertEqual(lu["reason"], _MOTIF)
        self.assertEqual(lu["target_kind"], kind)
        self.assertIs(type(lu["target_number"]), int)
        self.assertEqual(lu["target_number"], number)
        self.assertIs(type(lu["attempts"]), int)
        self.assertEqual(lu["attempts"], 2)
        self.assertEqual(lu["source"], source)
        resume = lu["summary"]
        self.assertIsInstance(resume, str)
        if not isinstance(resume, str):
            return
        self.assertTrue(resume.strip())
        self.assertLessEqual(len(resume), 120)
        self.assertNotIn("\n", resume)
        self.assertNotIn("\r", resume)
        for jeton in _INTERDITS:
            self.assertNotIn(jeton, resume)

    def _ordre(
        self,
        cycle: CycleReading,
        *,
        disjoncteur: bool,
        plafond: bool,
        garde_atteint: bool,
    ) -> None:
        garde = _Garde()
        porte = _Plafond(plafond)
        bras: list[str] = []

        def coupure(now: datetime, number: int) -> GuardDecision | None:
            del now
            if not disjoncteur:
                return None
            return GuardDecision("stopped", "disjoncteur", number)

        def armer() -> None:
            bras.append("bras")

        adaptateur = _Adaptateur()
        forge = _Forge()
        orch = Orchestrateur(repository=_DEPOT, forge=forge, adapter=adaptateur)
        orch.use_breaker(coupure, armer)
        orch.use_correction_gate(porte)
        if not garde_atteint:
            orch.use_launch_guard(garde)
        resultat = orch.tick(cycle)
        self.assertEqual(adaptateur.appels, [])
        self.assertEqual(forge.commentaires, [])
        if disjoncteur:
            self.assertEqual(porte.appels, 0)
            self.assertEqual(garde.appels, 0)
            self.assertEqual(bras, [])
            self.assertIs(resultat.outcome, TickOutcome.INACTIVE)
            return
        self.assertEqual(porte.appels, 1)
        if plafond:
            self.assertEqual(garde.appels, 0)
            self.assertEqual(bras, [])
            self.assertIs(resultat.outcome, TickOutcome.INACTIVE)
            return
        self.assertEqual(bras, ["bras"])
        self.assertIs(resultat.outcome, TickOutcome.HELD)
