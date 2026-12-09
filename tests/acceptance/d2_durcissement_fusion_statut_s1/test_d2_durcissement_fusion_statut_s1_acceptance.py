"""Acceptation D2 : SHA de fusion, statut CI, motif machine, liste.

Contrat à réaliser dans ``brain_core.autonomy.fusion_policy``,
``brain_core.statut``, ``brain_core.fuites_infra`` et
``docs/gouvernance.yml``. Ce dossier est le seul ajout. L'oracle
n'appelle ni la forge, ni git, ni le réseau. Fixtures synthétiques.

Fusion. ``FusionObservations`` porte ``head_sha`` et ``observed_sha``
(``str`` ou ``None``). Ils lient l'observation au SHA de tête.
``evaluate_fusion_policy`` ajoute ``sha_mismatch``, sans lever, si l'un
est absent (``None``, chaîne vide ou seulement des blancs), si l'un
n'est pas exactement 40 hexadécimaux minuscules, ou si les deux
diffèrent. Pas de retrait d'espace, pas de changement de casse. Deux
SHA égaux mais invalides restent ``sha_mismatch``. ``merges`` reste
``False``. ``conditions_met`` est faux quand le motif est là. La
décision ne reprend pas les SHA fournis. Un autre type lève
``FusionPolicyError`` sans recopier la valeur. ``sha_mismatch`` est un
motif autorisé.

Deux SHA identiques de 40 hex minuscules, reste du constat prêt :
``reasons`` vide, ``conditions_met`` vrai, ``merges`` faux. Un SHA
valide n'ajoute pas ``sha_mismatch`` si un autre motif refuse déjà
(``ci_red``). ``absent_fusion_request`` laisse les SHA absents :
l'évaluation contient ``sha_mismatch`` et ``merges`` est faux.

Statut. Contexte ``brain-pro-ci/verification``. Si ``pull.number`` est
supérieur à 0, ``publish`` ne pose ``success`` que lorsque les
contrôles nommés exactement ``test`` et ``revue-croisee`` ont chacun
la conclusion exacte ``success``. Chaque nom exigé est présent, et
aucune de ses conclusions n'est autre. Sinon fail-closed : pas de
``put_status`` à ``success``, décision qui n'est pas ``pose`` avec
``success`` ni ``idempotent``. Manquant, ``pending``, ``skipped``,
échec ou inconnu : pas ``success``. La casse compte. ``Test``,
``CI / test``, ``revue croisee`` ou ``Revue-croisee`` ne remplacent
pas le nom exact.

``publish_main`` pose ``success`` seulement si le contrôle nommé
``test`` a la conclusion exacte ``success``. ``revue-croisee`` absente
ou ``skipped`` ne retire pas ce succès. ``test`` manquant, ``pending``,
``skipped``, en échec ou inconnu : pas ``success``. ``conclusion_of``
ne rend jamais ``success`` pour ``skipped`` ou une conclusion inconnue.
``conclusion_of("completed", "success")`` reste ``success``.

Fuites. Le motif ``machine`` attrape aussi, sans tenir compte de la
casse, un jeton borné dont le préfixe est ``lxc``, ``ct``, ``vps`` ou
``srv``, suivi d'au moins deux chiffres. Le jeton déjà retenu (une
étiquette, un tiret, au moins deux chiffres) reste ``machine``. Pas de
faux positif sur un identifiant plus long (lettre, chiffre ou ``_``
collé), une version pointée, ni un SHA de 40 hex, même s'il contient
``vps`` puis des chiffres. Rapport, ``str`` et ``repr`` sans la valeur.

Gouvernance. ``docs/gouvernance.yml`` liste le chemin exact
``src/brain_core/eligibilite_gouvernance.py``. ``load_governance_paths``
sur ce fichier, et la liste active lue par ``fusion_policy`` et
``qualification``, classent ce chemin (``path_is_governance`` vrai),
y compris forme ``./`` et antislash. L'entrée n'est pas un commentaire.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from brain_core.autonomy.fusion_policy import (
    ACTOR,
    SWITCH_ON,
    VERDICT_READY,
    FusionConstraints,
    FusionObservations,
    FusionPolicyDecision,
    FusionPolicyError,
    FusionPolicyRequest,
    absent_fusion_request,
    evaluate_fusion_policy,
)
from brain_core.forge.ports import ForgeError
from brain_core.fuites_infra import ControleFuites, controler_diff, rendre
from brain_core.gouvernance_liste import load_governance_paths, path_is_governance
from brain_core.statut import (
    CONTEXT,
    AgentPull,
    ForeignCheck,
    StatusDecision,
    conclusion_of,
    publish,
    publish_main,
)


_SHA_A = "a" * 40
_SHA_B = "b" * 40
_PAS_SUCCESS = (
    "pending",
    "skipped",
    "failure",
    "cancelled",
    "timed_out",
    "action_required",
    "stale",
    "startup_failure",
    "unknown",
    "neutral",
    "Success",
    "SUCCESS",
    "",
)
_CIBLE = "src/brain_core/eligibilite_gouvernance.py"
_REPO = Path(__file__).resolve().parent.parents[2]
_LISTE = _REPO / "docs" / "gouvernance.yml"


def _jeton(gauche: str, droite: str) -> str:
    return gauche + droite


def _lxc() -> str:
    return _jeton("lx" + "c", "101")


def _ct() -> str:
    return _jeton("c" + "t", "107")


def _vps() -> str:
    return _jeton("vp" + "s", "1234")


def _srv() -> str:
    return _jeton("sr" + "v", "02")


def _ancien() -> str:
    return _jeton("bac", "-12")


def _casses(valeur: str) -> tuple[str, ...]:
    return (valeur, valeur.lower(), valeur.upper(), valeur.capitalize())


def _observations(**overrides: object) -> FusionObservations:
    values: dict[str, object] = {
        "test_green": True,
        "secrets_green": True,
        "verification": "success",
        "posted_by_expected_app": True,
        "up_to_date": True,
        "verdict": VERDICT_READY,
        "head_sha": _SHA_A,
        "observed_sha": _SHA_A,
    }
    values.update(overrides)
    return FusionObservations(**values)


def _constraints() -> FusionConstraints:
    return FusionConstraints(
        destructive_migration=False,
        rollback_possible=True,
        actor=ACTOR,
        switch=SWITCH_ON,
        redeployed=True,
        status_live=True,
    )


def _demande(observations: FusionObservations | None = None) -> FusionPolicyRequest:
    return FusionPolicyRequest(
        paths=("README.md",),
        observations=_observations() if observations is None else observations,
        constraints=_constraints(),
    )


def _constater(request: FusionPolicyRequest) -> FusionPolicyDecision:
    decision = evaluate_fusion_policy(request)
    if decision.merges is not False:
        raise AssertionError("merges")
    return decision


def _diff(ligne: str) -> str:
    chemin = "note.md"
    return (
        f"diff --git a/{chemin} b/{chemin}\n"
        f"--- a/{chemin}\n"
        f"+++ b/{chemin}\n"
        "@@ -0,0 +1 @@\n"
        f"+{ligne}\n"
    )


def _triples(result: ControleFuites) -> tuple[tuple[str, int, str], ...]:
    return tuple((item.chemin, item.ligne, item.motif) for item in result.marques)


class _Port:
    def __init__(self) -> None:
        self.pulls: tuple[AgentPull, ...] = ()
        self.checks: dict[str, tuple[ForeignCheck, ...]] = {}
        self.statuts: dict[str, str | None] = {}
        self.poses: list[tuple[str, str]] = []

    def agent_pulls(self) -> tuple[AgentPull, ...]:
        return self.pulls

    def foreign_checks(self, sha: str) -> tuple[ForeignCheck, ...]:
        return self.checks.get(sha, ())

    def current_status(self, sha: str) -> str | None:
        return self.statuts.get(sha)

    def put_status(self, sha: str, state: str) -> str:
        self.poses.append((sha, state))
        self.statuts[sha] = state
        return "ok"


class _Main(_Port):
    def __init__(self, sha: str) -> None:
        super().__init__()
        self._sha = sha

    def main_head(self) -> str:
        if self._sha == "":
            raise ForgeError("tete")
        return self._sha


def _pose_succes(
    poses: list[tuple[str, str]],
    decisions: tuple[StatusDecision, ...],
) -> bool:
    if any(etat == "success" for _sha, etat in poses):
        return True
    return any(
        item.decision == "pose" and item.reason in {"success", "idempotent"}
        for item in decisions
    )


def _publier(
    checks: tuple[ForeignCheck, ...],
) -> tuple[_Port, tuple[StatusDecision, ...]]:
    port = _Port()
    port.pulls = (AgentPull(number=7, sha=_SHA_A, head="mission/3", merged=False),)
    port.checks = {_SHA_A: checks}
    return port, publish(port)


def _publier_main(
    checks: tuple[ForeignCheck, ...],
) -> tuple[_Main, tuple[StatusDecision, ...]]:
    port = _Main(_SHA_A)
    port.checks = {_SHA_A: checks}
    return port, publish_main(port)


class TestFusionSha(unittest.TestCase):
    def test_champs_sha(self) -> None:
        champs = FusionObservations.__dataclass_fields__
        self.assertIn("head_sha", champs)
        self.assertIn("observed_sha", champs)

    def test_concordant_ne_fusionne_pas(self) -> None:
        decision = _constater(_demande())
        self.assertEqual(decision.reasons, ())
        self.assertIs(decision.conditions_met, True)
        self.assertIs(decision.merges, False)
        self.assertNotIn(_SHA_A, decision.reasons)

    def test_sha_valide_laisse_ci_red(self) -> None:
        decision = _constater(_demande(_observations(test_green=False)))
        self.assertEqual(decision.reasons, ("ci_red",))
        self.assertNotIn("sha_mismatch", decision.reasons)
        self.assertIs(decision.merges, False)

    def test_sha_mismatch(self) -> None:
        invalides: tuple[object, ...] = (
            None,
            "",
            " ",
            "   ",
            "\n",
            "\t",
            "a" * 39,
            "a" * 41,
            "A" * 40,
            "a" * 39 + "A",
            "a" * 39 + "g",
            " " + _SHA_A,
            _SHA_A + " ",
            "z" * 40,
        )
        for valeur in invalides:
            for champ in ("head_sha", "observed_sha"):
                with self.subTest(champ=champ, vide=valeur == ""):
                    obs = _observations(**{champ: valeur})
                    decision = _constater(_demande(obs))
                    self.assertIn("sha_mismatch", decision.reasons)
                    self.assertIs(decision.conditions_met, False)
                    self.assertIs(decision.merges, False)
                    if isinstance(valeur, str):
                        self.assertNotIn(valeur, decision.reasons)
        ecart = _constater(_demande(_observations(head_sha=_SHA_A, observed_sha=_SHA_B)))
        self.assertEqual(ecart.reasons, ("sha_mismatch",))
        self.assertIs(ecart.merges, False)
        self.assertNotIn(_SHA_A, ecart.reasons)
        self.assertNotIn(_SHA_B, ecart.reasons)
        majuscules = "A" * 40
        pareil = _constater(
            _demande(_observations(head_sha=majuscules, observed_sha=majuscules))
        )
        self.assertIn("sha_mismatch", pareil.reasons)
        self.assertIs(pareil.merges, False)
        vides = _constater(_demande(_observations(head_sha="", observed_sha="")))
        self.assertIn("sha_mismatch", vides.reasons)
        self.assertIs(vides.merges, False)

    def test_sha_et_ci_rouge(self) -> None:
        decision = _constater(
            _demande(_observations(head_sha=_SHA_A, observed_sha=_SHA_B, test_green=False))
        )
        self.assertIn("sha_mismatch", decision.reasons)
        self.assertIn("ci_red", decision.reasons)
        self.assertIs(decision.conditions_met, False)
        self.assertIs(decision.merges, False)

    def test_demande_absente(self) -> None:
        decision = _constater(absent_fusion_request())
        self.assertIn("sha_mismatch", decision.reasons)
        self.assertIs(decision.conditions_met, False)
        self.assertIs(decision.merges, False)

    def test_type_illisible(self) -> None:
        for champ in ("head_sha", "observed_sha"):
            with self.subTest(champ=champ):
                with self.assertRaises(FusionPolicyError) as caught:
                    _observations(**{champ: 12})
                self.assertNotIn("12", str(caught.exception))


class TestStatutD2(unittest.TestCase):
    def test_pr_deux_controles_success(self) -> None:
        self.assertEqual(CONTEXT, "brain-pro-ci/verification")
        port, decisions = _publier(
            (ForeignCheck("test", "success"), ForeignCheck("revue-croisee", "success"))
        )
        self.assertEqual(port.poses, [(_SHA_A, "success")])
        self.assertEqual([(item.decision, item.reason) for item in decisions], [("pose", "success")])
        self.assertEqual(decisions[0].pull, 7)

    def test_pr_fail_closed(self) -> None:
        manquants = (
            (),
            (ForeignCheck("test", "success"),),
            (ForeignCheck("revue-croisee", "success"),),
            (ForeignCheck("Test", "success"), ForeignCheck("revue-croisee", "success")),
            (ForeignCheck("CI / test", "success"), ForeignCheck("revue-croisee", "success")),
            (ForeignCheck("test", "success"), ForeignCheck("revue croisee", "success")),
            (ForeignCheck("test", "success"), ForeignCheck("Revue-croisee", "success")),
        )
        for checks in manquants:
            with self.subTest(noms=tuple(item.name for item in checks)):
                port, decisions = _publier(checks)
                self.assertFalse(_pose_succes(port.poses, decisions))
        for conclusion in _PAS_SUCCESS:
            for nom in ("test", "revue-croisee"):
                autre = "revue-croisee" if nom == "test" else "test"
                checks = (
                    ForeignCheck(nom, conclusion),
                    ForeignCheck(autre, "success"),
                )
                with self.subTest(nom=nom, conclusion=conclusion):
                    port, decisions = _publier(checks)
                    self.assertFalse(_pose_succes(port.poses, decisions))

    def test_main_test_success(self) -> None:
        cas = (
            (ForeignCheck("test", "success"),),
            (ForeignCheck("test", "success"), ForeignCheck("revue-croisee", "success")),
            (ForeignCheck("test", "success"), ForeignCheck("revue-croisee", "skipped")),
            (ForeignCheck("revue-croisee", "skipped"), ForeignCheck("test", "success")),
        )
        for checks in cas:
            with self.subTest(noms=tuple(item.name for item in checks)):
                port, decisions = _publier_main(checks)
                self.assertEqual(port.poses, [(_SHA_A, "success")])
                self.assertEqual(decisions[0].decision, "pose")
                self.assertEqual(decisions[0].reason, "success")
                self.assertEqual(decisions[0].pull, 0)

    def test_main_test_pas_success(self) -> None:
        cas: list[tuple[ForeignCheck, ...]] = [
            (),
            (ForeignCheck("revue-croisee", "success"),),
            (ForeignCheck("Test", "success"),),
            (ForeignCheck("CI / test", "success"),),
            (ForeignCheck("test", "skipped"), ForeignCheck("revue-croisee", "success")),
        ]
        cas.extend((ForeignCheck("test", conclusion),) for conclusion in _PAS_SUCCESS)
        for checks in cas:
            with self.subTest(detail=tuple((item.name, item.conclusion) for item in checks)):
                port, decisions = _publier_main(checks)
                self.assertFalse(_pose_succes(port.poses, decisions))

    def test_conclusion_skipped_ou_inconnue(self) -> None:
        statuts = ("completed", "queued", "in_progress", "skipped", None, "")
        conclusions = ("skipped", "unknown", "neutral", "Success", "", None)
        for statut in statuts:
            for conclusion in conclusions:
                with self.subTest(statut=statut, conclusion=conclusion):
                    self.assertNotEqual(conclusion_of(statut, conclusion), "success")
        self.assertEqual(conclusion_of("completed", "success"), "success")


class TestMachinesD2(unittest.TestCase):
    def test_formes_machine(self) -> None:
        for valeur in (_lxc(), _ct(), _vps(), _srv(), _ancien()):
            for variante in _casses(valeur):
                with self.subTest(longueur=len(variante)):
                    result = controler_diff(_diff(variante))
                    self.assertEqual(_triples(result), (("note.md", 5, "machine"),))
                    self.assertIs(result.accepte, False)
                    self.assertEqual(result.motif, "machine")
                    self.assertNotIn(variante, rendre(result))
                    self.assertNotIn(variante, repr(result))
                    self.assertEqual(_triples(controler_diff(_diff(variante))), _triples(result))

    def test_pas_de_faux_positif(self) -> None:
        lignes = (
            "head_sha",
            "observed_sha",
            "sha_mismatch",
            "controler_diff",
            "pull_number",
            "context",
            "selector",
            "LxcClient",
            "service_vps",
            "sha256",
            "1.2.3",
            "v1.2.3",
            "python-3.12",
            "3.12.0",
            "api-v2",
            "get_" + _lxc(),
            _lxc() + "_id",
            _lxc() + "Client",
            "exa" + _ct(),
            "ctx" + "107",
            _ct() + "x",
            _ct()[:2],
            _lxc()[:4],
            _srv()[:4],
            "a" * 40,
            _vps() + ("a" * 33),
            ("b" * 16) + _vps() + ("c" * 17),
        )
        for ligne in lignes:
            with self.subTest(longueur=len(ligne)):
                result = controler_diff(_diff(ligne))
                self.assertIs(result.accepte, True)
                self.assertEqual(result.marques, ())
                self.assertNotIn(ligne, rendre(result))

    def test_sha_a_cote_d_une_machine(self) -> None:
        valeur = _srv()
        result = controler_diff(_diff(("d" * 40) + " " + valeur))
        self.assertEqual(_triples(result), (("note.md", 5, "machine"),))
        self.assertNotIn(valeur, rendre(result))
        self.assertNotIn("d" * 40, rendre(result))

    def test_source_sans_jeton(self) -> None:
        source = Path(__file__).read_text(encoding="utf-8")
        for valeur in (_lxc(), _ct(), _vps(), _srv(), _ancien()):
            for variante in _casses(valeur):
                self.assertNotIn(variante, source)
        result = controler_diff(source)
        self.assertIs(result.accepte, True, msg=rendre(result))


class TestGouvernanceD2(unittest.TestCase):
    def test_eligibilite_est_dans_la_liste(self) -> None:
        self.assertTrue((_REPO / _CIBLE).is_file())
        texte = _LISTE.read_text(encoding="utf-8")
        listed = load_governance_paths(texte)
        self.assertIsInstance(listed, tuple)
        self.assertIn(_CIBLE, listed)
        actif = load_governance_paths()
        formes = (_CIBLE, "./" + _CIBLE, _CIBLE.replace("/", "\\"))
        for chemin in formes:
            with self.subTest(chemin=chemin.count("/")):
                self.assertIs(path_is_governance(chemin, listed), True)
                self.assertIs(path_is_governance(chemin, actif), True)
                self.assertIs(path_is_governance(chemin), True)


if __name__ == "__main__":
    unittest.main()
