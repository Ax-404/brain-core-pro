"""Acceptation des transports dont le client est injecté.

Sans client, chaque transport refuse avant tout appel. Avec un faux
client, start, query et cancel délèguent. Le choix cursor reste sur le
transport déjà injecté.
"""

from __future__ import annotations

import unittest

from brain_core.contracts import (
    MISSION_GO_LABEL,
    ExecutionRequest,
    IssueRef,
    Mission,
)
from brain_core.harnais import (
    Authorization,
    AuthorAssignment,
    AuthorRoute,
    HarnessExecutionAdapter,
    HarnessRefusedError,
    HarnessResult,
    ReviewerAssignment,
    Runtime,
    RuntimeStatus,
    Task,
)
from brain_core.harnais.routing import HarnessRegistry
from brain_core.harnais.transports_injectes import IDENTIFIANTS_INJECTES, TransportInjecte


_MESSAGE = "Le transport n'est pas configuré."
_MOTIF = "configuration_absente"
_MARQUE = "factuel"
_IDENTIFIANTS = ("antigravity", "claude-code", "opencode", "orca")


class _Compte:
    """Faux client. Il compte les appels et n'ouvre rien."""

    def __init__(self) -> None:
        self.appels: list[str] = []
        self.harness_id = ""

    def start(self, task: object, authorization: object) -> Runtime:
        del authorization
        self.appels.append("start")
        identifiant = getattr(task, "harness_id", "")
        if not isinstance(identifiant, str) or not identifiant:
            raise AssertionError(identifiant)
        self.harness_id = identifiant
        return Runtime(runtime_id="passage-transport", harness_id=identifiant)

    def query(self, runtime: object) -> HarnessResult:
        self.appels.append("query")
        return HarnessResult(
            runtime_id=_runtime_id(runtime),
            status=RuntimeStatus.SUCCEEDED,
        )

    def cancel(self, runtime: object) -> HarnessResult:
        self.appels.append("cancel")
        return HarnessResult(
            runtime_id=_runtime_id(runtime),
            status=RuntimeStatus.CANCELLED,
        )


def _runtime_id(runtime: object) -> str:
    identifiant = getattr(runtime, "runtime_id", "")
    if not isinstance(identifiant, str) or not identifiant:
        raise AssertionError(identifiant)
    return identifiant


class TestTransportsInjectes(unittest.TestCase):
    def test_quatre_constructions(self) -> None:
        transports = (
            TransportInjecte("antigravity"),
            TransportInjecte("claude-code"),
            TransportInjecte("opencode"),
            TransportInjecte("orca"),
        )
        self.assertEqual(IDENTIFIANTS_INJECTES, frozenset(_IDENTIFIANTS))
        self.assertEqual(
            tuple(transport.harness_id for transport in transports),
            _IDENTIFIANTS,
        )

    def test_sans_client_le_motif_reste_le_meme(self) -> None:
        for identifiant in _IDENTIFIANTS:
            with self.subTest(identifiant=identifiant):
                compte = _Compte()
                transport = TransportInjecte(identifiant)
                tache = _tache(identifiant)
                runtime = Runtime(runtime_id="passage-transport", harness_id=identifiant)
                premier = _motif(lambda: transport.start(tache, Authorization(_MARQUE)))
                second = _motif(lambda: transport.start(tache, Authorization(_MARQUE)))
                self.assertEqual(premier, _MOTIF)
                self.assertEqual(second, premier)
                self.assertEqual(_motif(lambda: transport.query(runtime)), premier)
                self.assertEqual(_motif(lambda: transport.cancel(runtime)), premier)
                self.assertEqual(compte.appels, [])

    def test_avec_client_start_query_et_cancel_deleguent(self) -> None:
        for identifiant in _IDENTIFIANTS:
            with self.subTest(identifiant=identifiant):
                compte = _Compte()
                transport = TransportInjecte(identifiant, compte)
                tache = _tache(identifiant)
                demarre = transport.start(tache, Authorization(_MARQUE))
                lu = transport.query(demarre)
                arrete = transport.cancel(demarre)
                self.assertEqual(compte.appels, ["start", "query", "cancel"])
                self.assertEqual(demarre.harness_id, identifiant)
                self.assertEqual(lu.runtime_id, demarre.runtime_id)
                self.assertIs(lu.status, RuntimeStatus.SUCCEEDED)
                self.assertEqual(arrete.runtime_id, demarre.runtime_id)
                self.assertIs(arrete.status, RuntimeStatus.CANCELLED)

    def test_cursor_n_entre_pas_dans_les_quatre(self) -> None:
        compte = _Compte()
        adapter = HarnessExecutionAdapter(compte, authorization=Authorization(_MARQUE))
        adapter.execute(_demande())
        self.assertEqual(compte.appels, ["start", "query"])
        self.assertEqual(compte.harness_id, "cursor")

    def test_un_autre_identifiant_reste_sur_le_transport_injecte(self) -> None:
        texte = "harnais_par_defaut: cursor\ncursor: admissible\nexemple: admissible\n"
        compte = _Compte()
        adapter = HarnessExecutionAdapter(
            compte,
            authorization=Authorization(_MARQUE),
            known=frozenset({"cursor", "exemple"}),
            registry=HarnessRegistry(text=texte),
        )
        adapter.execute(_demande(("brain/harness-exemple",)))
        self.assertEqual(compte.appels, ["start", "query"])
        self.assertEqual(compte.harness_id, "exemple")

    def test_les_quatre_refusent_sans_appeler_le_transport_injecte(self) -> None:
        for identifiant in _IDENTIFIANTS:
            with self.subTest(identifiant=identifiant):
                compte = _Compte()
                adapter = HarnessExecutionAdapter(
                    compte,
                    authorization=Authorization(_MARQUE),
                )
                demande = _demande((f"brain/harness-{identifiant}",))
                premier = _motif(lambda: adapter.execute(demande))
                second = _motif(lambda: adapter.execute(demande))
                self.assertEqual(premier, _MOTIF)
                self.assertEqual(second, premier)
                self.assertEqual(compte.appels, [])


def _motif(appel: object) -> str:
    if not callable(appel):
        raise AssertionError(appel)
    try:
        appel()
    except HarnessRefusedError as erreur:
        motif = getattr(erreur, "motif", "")
        if motif != _MOTIF or str(erreur) != _MESSAGE or _MARQUE in str(erreur):
            raise AssertionError(motif) from None
        return str(motif)
    raise AssertionError("absent")


def _tache(identifiant: str) -> Task:
    return Task(
        harness_id=identifiant,
        issue_number=7,
        branch="mission/7",
        base_branch="main",
        title="Titre",
        body="Corps",
        author=AuthorAssignment(route=AuthorRoute(profile="default")),
        reviewer=ReviewerAssignment(),
    )


def _demande(harness: tuple[str, ...] = ()) -> ExecutionRequest:
    mission = Mission(
        issue=IssueRef(repository="depot/local", number=7),
        title="Titre",
        body="Corps",
        author="auteur",
        labels=(MISSION_GO_LABEL, *harness),
    )
    return ExecutionRequest(
        mission=mission,
        branch="mission/7",
        base_branch="main",
    )


if __name__ == "__main__":
    unittest.main()
