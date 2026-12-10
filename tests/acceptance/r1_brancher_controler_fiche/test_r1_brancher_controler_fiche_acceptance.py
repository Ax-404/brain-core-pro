"""Acceptation R1 : le garde branche ``controler_fiche``.

Contrat de ``brain_core.garde._opened``. Ce dossier est le seul ajout.
``_REPO`` est ``Path(__file__).resolve().parents[3]``, la racine du dépôt.
``parents[2]`` est ``tests/`` et ne l'est pas.

``garde.py`` importe ``controler_fiche``. ``_opened`` refuse
``brief_incomplet`` quand ``controler_fiche(claim.view.body).accepte``
est faux, et lance sinon, avec la raison déjà choisie : ``premier`` au
premier lancement, ``evenement_humain`` après un événement humain et le
délai écoulé. ``read_brief`` n'est plus référencé dans ``garde.py``.

Sept titres, texte non vide après strip :
``### OBJECTIF``, ``### FINI QUAND``, ``### JAMAIS``,
``### CRITÈRES D'ACCEPTATION``, ``### FICHIERS CONCERNÉS``,
``### HORS PÉRIMÈTRE``, ``### TESTS ATTENDUS``.
U+2018, U+2019, U+201C et U+201D dans un titre sont acceptés.
Un champ absent, vide ou fait d'espaces, un corps vide ou blanc, des
titres dans le désordre, ou un titre ``« »`` hors normalisation :
``("refused", "brief_incomplet")``, tracé une fois.

``fiche_absente`` et ``fiche_illisible`` ne sont pas des
``GuardDecision.reason``. Le champ manquant n'est ni dans la décision
ni dans le journal.

Avant ce contrôle : rejeu du même essai, ``plafond_journalier``,
``sans_evenement_humain``, ``delai_non_ecoule``. Une fiche incomplète
ne fait pas sortir d'exception. ``_opened`` n'a pas de ``try`` qui
avale une erreur pour lancer.

``MemoryGuard`` et ``evaluate``. Pas de base Postgres.
"""

from __future__ import annotations

import ast
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from brain_core.garde import (
    SERVICE_ACTOR,
    GuardClaim,
    GuardConfig,
    GuardDecision,
    IssueView,
    MemoryGuard,
    evaluate,
)
from brain_core.harnais.brief import ControleFiche, controler_fiche


_REPO = Path(__file__).resolve().parents[3]
_GARDE = _REPO / "src" / "brain_core" / "garde.py"
_DEPOT = "example.invalid/org/projet"
_QUAND = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)
_ACTEUR = "acteur-exemple"
_TITRES = (
    "### OBJECTIF",
    "### FINI QUAND",
    "### JAMAIS",
    "### CRITÈRES D'ACCEPTATION",
    "### FICHIERS CONCERNÉS",
    "### HORS PÉRIMÈTRE",
    "### TESTS ATTENDUS",
)
_TEXTES = (
    "faire",
    "termine",
    "rien",
    "un critère",
    "paquet/exemple.py",
    "hors de ce lot",
    "unittest du lot",
)
_CHAMPS = (
    "objectif",
    "fini quand",
    "jamais",
    "critères d'acceptation",
    "fichiers concernés",
    "hors périmètre",
    "tests attendus",
)
_MOTIF = "brief_incomplet"
_GUILLEMETS = (0x2018, 0x2019, 0x201C, 0x201D)
_LARGE = GuardConfig(min_interval_seconds=100, daily_cap=3)


def _fiche(
    textes: tuple[str, ...] | None = None,
    titres: tuple[str, ...] | None = None,
) -> str:
    valeurs = _TEXTES if textes is None else textes
    entetes = _TITRES if titres is None else titres
    lignes: list[str] = []
    for index, titre in enumerate(entetes):
        lignes.append(titre)
        if index < len(valeurs):
            lignes.append(valeurs[index])
    return "\n".join(lignes)


def _variante(index: int, texte: str | None) -> str:
    titres: list[str] = []
    textes: list[str] = []
    for rang, (titre, valeur) in enumerate(zip(_TITRES, _TEXTES, strict=True)):
        if rang == index and texte is None:
            continue
        titres.append(titre)
        textes.append(valeur if rang != index else str(texte))
    return _fiche(tuple(textes), tuple(titres))


def _typographie() -> str:
    paires = {
        3: ("\u201c", "\u201d"),
        4: ("\u2018", "\u2019"),
        5: ("\u201c", "\u201d"),
        6: ("\u2018", "\u2019"),
    }
    titres: list[str] = []
    for index, titre in enumerate(_TITRES):
        paire = paires.get(index)
        if paire is None:
            titres.append(titre)
            continue
        gauche, droite = paire
        reste = titre[4:].replace("'", "\u2019")
        titres.append(f"### {gauche}{reste}{droite}")
    return _fiche(titres=tuple(titres))


def _est_corps(noeud: ast.AST) -> bool:
    return (
        isinstance(noeud, ast.Attribute)
        and noeud.attr == "body"
        and isinstance(noeud.value, ast.Attribute)
        and noeud.value.attr == "view"
        and isinstance(noeud.value.value, ast.Name)
        and noeud.value.value.id == "claim"
    )


def _opened(arbre: ast.AST) -> ast.FunctionDef | None:
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.FunctionDef) and noeud.name == "_opened":
            return noeud
    return None


def _appels(fonction: ast.FunctionDef) -> list[ast.Call]:
    trouves: list[ast.Call] = []
    for noeud in ast.walk(fonction):
        if isinstance(noeud, ast.Call) and isinstance(noeud.func, ast.Name):
            if noeud.func.id == "controler_fiche":
                trouves.append(noeud)
    return trouves


def _lit_accepte(fonction: ast.FunctionDef, appel: ast.Call) -> bool:
    noms: set[str] = set()
    for noeud in ast.walk(fonction):
        if isinstance(noeud, ast.Assign) and noeud.value is appel:
            for cible in noeud.targets:
                if isinstance(cible, ast.Name):
                    noms.add(cible.id)
        if isinstance(noeud, ast.AnnAssign) and noeud.value is appel:
            if isinstance(noeud.target, ast.Name):
                noms.add(noeud.target.id)
        if isinstance(noeud, ast.NamedExpr) and noeud.value is appel:
            if isinstance(noeud.target, ast.Name):
                noms.add(noeud.target.id)
    for noeud in ast.walk(fonction):
        if not isinstance(noeud, ast.Attribute) or noeud.attr != "accepte":
            continue
        if noeud.value is appel:
            return True
        if isinstance(noeud.value, ast.Name) and noeud.value.id in noms:
            return True
        if isinstance(noeud.value, ast.NamedExpr) and noeud.value.value is appel:
            return True
    return False


class TestR1BrancherControlerFicheAcceptance(unittest.TestCase):
    def test_racine_parents_trois(self) -> None:
        ici = Path(__file__).resolve()
        self.assertEqual(ici.parents[2].name, "tests")
        self.assertEqual(ici.parents[3], _REPO)
        self.assertTrue(_GARDE.is_file())

    def test_garde_importe_controler_fiche_sans_read_brief(self) -> None:
        source = _GARDE.read_text(encoding="utf-8")
        lignes = [
            f"{numero}: {ligne}"
            for numero, ligne in enumerate(source.splitlines(), start=1)
            if "read_brief" in ligne
        ]
        self.assertEqual(lignes, [])
        arbre = ast.parse(source)
        importe = False
        for noeud in arbre.body:
            if not isinstance(noeud, ast.ImportFrom):
                continue
            if noeud.module != "brain_core.harnais.brief":
                continue
            for alias in noeud.names:
                self.assertNotEqual(alias.name, "read_brief")
                if alias.name == "controler_fiche" and alias.asname is None:
                    importe = True
        self.assertIs(importe, True)
        fonction = _opened(arbre)
        self.assertIsNotNone(fonction)
        self.assertIsInstance(fonction, ast.FunctionDef)
        if not isinstance(fonction, ast.FunctionDef):
            return
        appels = _appels(fonction)
        self.assertEqual(len(appels), 1)
        appel = appels[0]
        arguments = [noeud for noeud in appel.args if _est_corps(noeud)]
        self.assertEqual(len(arguments), 1)
        self.assertEqual(appel.keywords, [])
        self.assertIs(_lit_accepte(fonction, appel), True)
        self.assertFalse(any(isinstance(noeud, ast.Try) for noeud in ast.walk(fonction)))
        constantes = {
            noeud.value
            for noeud in ast.walk(fonction)
            if isinstance(noeud, ast.Constant) and isinstance(noeud.value, str)
        }
        self.assertIn(_MOTIF, constantes)
        self.assertIn("refused", constantes)
        self.assertIn("launched", constantes)
        self.assertNotIn("fiche_absente", constantes)
        self.assertNotIn("fiche_illisible", constantes)

    def test_sept_champs_premier_puis_evenement_humain(self) -> None:
        corps = _fiche()
        controle = controler_fiche(corps)
        self.assertIs(controle.accepte, True)
        self.assertEqual(controle.motif, "")
        self.assertEqual(controle.champ, "")
        garde = MemoryGuard(_LARGE)
        demande = self._demande(corps, attempt="premier-lot", now=_QUAND, number=4)
        via, insere = evaluate((), demande, _LARGE)
        premier = self._poser(garde, corps, attempt="premier-lot", now=_QUAND, number=4)
        self.assertEqual((premier.outcome, premier.reason), ("launched", "premier"))
        self.assertEqual((via.outcome, via.reason), ("launched", "premier"))
        self.assertIs(insere, True)
        avant = tuple(garde.records)
        plus_tard = _QUAND + timedelta(seconds=100)
        acteurs = ((_ACTEUR, _QUAND + timedelta(seconds=1)),)
        suivi = self._poser(
            garde,
            corps,
            attempt="suivi-lot",
            now=plus_tard,
            number=4,
            actors=acteurs,
        )
        demande_suivi = self._demande(
            corps,
            attempt="suivi-lot",
            now=plus_tard,
            number=4,
            actors=acteurs,
        )
        via_suivi, insere_suivi = evaluate(avant, demande_suivi, _LARGE)
        self.assertEqual((suivi.outcome, suivi.reason), ("launched", "evenement_humain"))
        self.assertEqual((via_suivi.outcome, via_suivi.reason), ("launched", "evenement_humain"))
        self.assertIs(insere_suivi, True)

    def test_titres_typographiques_acceptes(self) -> None:
        corps = _typographie()
        points = {ord(car) for car in corps}
        for point in _GUILLEMETS:
            self.assertIn(point, points)
        controle = controler_fiche(corps)
        self.assertIs(controle.accepte, True)
        decision, via = self._paire(corps, attempt="typo", number=5)
        self.assertEqual((decision.outcome, decision.reason), ("launched", "premier"))
        self.assertEqual((via.outcome, via.reason), ("launched", "premier"))

    def test_champ_absent_vide_ou_espaces_trace_une_fois(self) -> None:
        for index, champ in enumerate(_CHAMPS):
            for nom, corps in (
                (f"absent-{index}", _variante(index, None)),
                (f"vide-{index}", _variante(index, "")),
                (f"espaces-{index}", _variante(index, " \t ")),
            ):
                with self.subTest(nom=nom):
                    self._refus_trace(corps, champ, attempt=nom)

    def test_corps_vide_blancs_desordre_et_guillemets(self) -> None:
        for nom, corps in (
            ("vide", ""),
            ("espaces", "   "),
            ("tabulation", "\t"),
            ("sauts", "\n\n"),
            ("blancs", " \t\n "),
        ):
            with self.subTest(nom=nom):
                self._refus_trace(corps, "objectif", attempt=nom)
        titres = list(_TITRES)
        textes = list(_TEXTES)
        titres[4], titres[5] = titres[5], titres[4]
        textes[4], textes[5] = textes[5], textes[4]
        self._refus_trace(
            _fiche(tuple(textes), tuple(titres)),
            "fichiers concernés",
            attempt="desordre",
        )
        hors = list(_TITRES)
        hors[3] = "### \u00abCRITÈRES D'ACCEPTATION\u00bb"
        corps = _fiche(titres=tuple(hors))
        self.assertIn("\u00ab", corps)
        self.assertIn("\u00bb", corps)
        for point in _GUILLEMETS:
            self.assertNotIn(chr(point), corps)
        self._refus_trace(corps, "critères d'acceptation", attempt="guillemets")

    def test_priorite_rejeu_plafond_evenement_et_delai(self) -> None:
        garde = MemoryGuard(_LARGE)
        self._poser(garde, _fiche(), attempt="meme", now=_QUAND, number=8)
        avant = tuple(garde.records)
        acteurs = ((_ACTEUR, _QUAND + timedelta(seconds=1)),)
        tot = _QUAND + timedelta(seconds=10)
        encore = self._poser(
            garde,
            "",
            attempt="meme",
            now=tot,
            number=8,
            actors=acteurs,
        )
        self.assertEqual((encore.outcome, encore.reason), ("launched", "premier"))
        self.assertEqual(len(garde.records), 1)
        via, insere = evaluate(
            avant,
            self._demande("", attempt="meme", now=tot, number=8, actors=acteurs),
            _LARGE,
        )
        self.assertEqual((via.outcome, via.reason), ("launched", "premier"))
        self.assertIs(insere, False)

        plafond_cfg = GuardConfig(min_interval_seconds=100, daily_cap=1)
        garde_cap = MemoryGuard(plafond_cfg)
        self._poser(garde_cap, _fiche(), attempt="un", now=_QUAND, number=11)
        avant_cap = tuple(garde_cap.records)
        coupe = self._poser(garde_cap, "", attempt="deux", now=_QUAND, number=12)
        self.assertEqual((coupe.outcome, coupe.reason), ("stopped", "plafond_journalier"))
        via_cap, _insere_cap = evaluate(
            avant_cap,
            self._demande("", attempt="deux", now=_QUAND, number=12),
            plafond_cfg,
        )
        self.assertEqual((via_cap.outcome, via_cap.reason), ("stopped", "plafond_journalier"))

        garde_humain = MemoryGuard(_LARGE)
        self._poser(garde_humain, _fiche(), attempt="base", now=_QUAND, number=9)
        avant_humain = tuple(garde_humain.records)
        tard = _QUAND + timedelta(seconds=500)
        sans = self._poser(garde_humain, "", attempt="sans", now=tard, number=9)
        self.assertEqual((sans.outcome, sans.reason), ("refused", "sans_evenement_humain"))
        via_sans, _insere_sans = evaluate(
            avant_humain,
            self._demande("", attempt="sans", now=tard, number=9),
            _LARGE,
        )
        self.assertEqual((via_sans.outcome, via_sans.reason), ("refused", "sans_evenement_humain"))
        service = self._poser(
            garde_humain,
            "",
            attempt="service",
            now=tard,
            number=9,
            actors=((SERVICE_ACTOR, _QUAND + timedelta(seconds=1)),),
        )
        self.assertEqual((service.outcome, service.reason), ("refused", "sans_evenement_humain"))

        garde_delai = MemoryGuard(_LARGE)
        self._poser(garde_delai, _fiche(), attempt="base", now=_QUAND, number=10)
        avant_delai = tuple(garde_delai.records)
        tot_delai = self._poser(
            garde_delai,
            "",
            attempt="tot",
            now=tot,
            number=10,
            actors=acteurs,
        )
        self.assertEqual((tot_delai.outcome, tot_delai.reason), ("refused", "delai_non_ecoule"))
        via_delai, _insere_delai = evaluate(
            avant_delai,
            self._demande("", attempt="tot", now=tot, number=10, actors=acteurs),
            _LARGE,
        )
        self.assertEqual((via_delai.outcome, via_delai.reason), ("refused", "delai_non_ecoule"))

    def test_fiche_incomplete_ne_leve_pas_et_erreur_ne_lance_pas(self) -> None:
        for nom, corps in (("vide", ""), ("absent", _variante(0, None))):
            with self.subTest(nom=nom):
                decision, via = self._paire(corps, attempt=nom, number=13)
                self.assertEqual((decision.outcome, decision.reason), ("refused", _MOTIF))
                self.assertEqual((via.outcome, via.reason), ("refused", _MOTIF))

        def _lever(_source: object) -> ControleFiche:
            raise RuntimeError("controle-fiche")

        corps = _fiche()
        with patch("brain_core.garde.controler_fiche", side_effect=_lever, create=True):
            self._pas_lance(corps, attempt="bombe-memoire", number=14)
            self._pas_lance_evaluate(corps, attempt="bombe-evaluate", number=15)

    def test_oracle_accepte_decide_sans_motif_fiche(self) -> None:
        cas = (
            (
                "accepte-faux-absente",
                ControleFiche(False, "fiche_absente", "objectif"),
                _fiche(),
                ("refused", _MOTIF),
                "fiche_absente",
                "objectif",
            ),
            (
                "accepte-faux-illisible",
                ControleFiche(False, "fiche_illisible", "jamais"),
                _fiche(),
                ("refused", _MOTIF),
                "fiche_illisible",
                "jamais",
            ),
            (
                "accepte-vrai-corps-vide",
                ControleFiche(True, "", ""),
                "",
                ("launched", "premier"),
                "",
                "",
            ),
        )
        for nom, retour, corps, attendu, motif, champ in cas:
            with self.subTest(nom=nom):
                self._oracle(nom, retour, corps, attendu, motif, champ)

    def _oracle(
        self,
        nom: str,
        retour: ControleFiche,
        corps: str,
        attendu: tuple[str, str],
        motif: str,
        champ: str,
    ) -> None:
        cfg = GuardConfig()
        demande = self._demande(corps, attempt=nom, now=_QUAND, number=16)
        with patch("brain_core.garde.controler_fiche", return_value=retour, create=True):
            garde = MemoryGuard(cfg)
            with self.assertLogs("brain_core.garde", level="INFO") as journal:
                decision = garde.claim(
                    repository=_DEPOT,
                    issue_number=16,
                    view=demande.view,
                    now=_QUAND,
                    attempt=nom,
                )
            via, insere = evaluate((), demande, cfg)
        self.assertEqual((decision.outcome, decision.reason), attendu)
        self.assertEqual((via.outcome, via.reason), attendu)
        self.assertIs(insere, True)
        self.assertEqual(decision.issue_number, 16)
        lignes = [ligne for ligne in journal.output if "event=decision" in ligne]
        self.assertEqual(len(lignes), 1)
        self.assertIn(f"outcome={attendu[0]}", lignes[0])
        self.assertIn(f"reason={attendu[1]}", lignes[0])
        if motif:
            self.assertNotIn(motif, decision.reason)
            self.assertNotIn(motif, "\n".join(journal.output))
        if champ:
            self.assertNotIn(champ, repr(decision))
            self.assertNotIn(champ, "\n".join(journal.output))
            self.assertNotIn(champ, garde.records[0].reason)

    def _refus_trace(self, corps: str, champ: str, *, attempt: str) -> None:
        controle = controler_fiche(corps)
        self.assertIs(controle.accepte, False)
        self.assertEqual(controle.motif, _MOTIF)
        self.assertEqual(controle.champ, champ)
        cfg = GuardConfig()
        demande = self._demande(corps, attempt=attempt, now=_QUAND, number=7)
        garde = MemoryGuard(cfg)
        with self.assertLogs("brain_core.garde", level="INFO") as journal:
            decision = garde.claim(
                repository=_DEPOT,
                issue_number=7,
                view=demande.view,
                now=_QUAND,
                attempt=attempt,
            )
        via, insere = evaluate((), demande, cfg)
        self.assertEqual((decision.outcome, decision.reason), ("refused", _MOTIF))
        self.assertEqual((via.outcome, via.reason), ("refused", _MOTIF))
        self.assertIs(insere, True)
        self.assertEqual(len(garde.records), 1)
        self.assertEqual(garde.records[0].reason, _MOTIF)
        texte = "\n".join(journal.output)
        lignes = [ligne for ligne in journal.output if "event=decision" in ligne]
        self.assertEqual(len(lignes), 1)
        self.assertIn("outcome=refused", lignes[0])
        self.assertIn("reason=brief_incomplet", lignes[0])
        self.assertNotIn(champ, repr(decision))
        self.assertNotIn(champ, texte)
        self.assertNotIn("fiche_absente", decision.reason)
        self.assertNotIn("fiche_illisible", decision.reason)
        self.assertNotIn("fiche_absente", texte)
        self.assertNotIn("fiche_illisible", texte)
        encore: GuardDecision | None = None
        with self.assertRaises(AssertionError):
            with self.assertLogs("brain_core.garde", level="INFO"):
                encore = garde.claim(
                    repository=_DEPOT,
                    issue_number=7,
                    view=demande.view,
                    now=_QUAND,
                    attempt=attempt,
                )
        self.assertIsInstance(encore, GuardDecision)
        if isinstance(encore, GuardDecision):
            self.assertEqual((encore.outcome, encore.reason), ("refused", _MOTIF))
        self.assertEqual(len(garde.records), 1)
        rejeu, reinsere = evaluate(tuple(garde.records), demande, cfg)
        self.assertEqual((rejeu.outcome, rejeu.reason), ("refused", _MOTIF))
        self.assertIs(reinsere, False)

    def _paire(
        self,
        corps: str,
        *,
        attempt: str,
        number: int,
    ) -> tuple[GuardDecision, GuardDecision]:
        cfg = GuardConfig()
        demande = self._demande(corps, attempt=attempt, now=_QUAND, number=number)
        garde = MemoryGuard(cfg)
        decision = garde.claim(
            repository=_DEPOT,
            issue_number=number,
            view=demande.view,
            now=_QUAND,
            attempt=attempt,
        )
        via, _insere = evaluate((), demande, cfg)
        return decision, via

    def _pas_lance(self, corps: str, *, attempt: str, number: int) -> None:
        garde = MemoryGuard()
        decision: GuardDecision | None = None
        try:
            decision = self._poser(garde, corps, attempt=attempt, now=_QUAND, number=number)
        except RuntimeError:
            decision = None
        if decision is not None:
            self.assertNotEqual(decision.outcome, "launched")
        self.assertNotIn("launched", [item.outcome for item in garde.records])

    def _pas_lance_evaluate(self, corps: str, *, attempt: str, number: int) -> None:
        demande = self._demande(corps, attempt=attempt, now=_QUAND, number=number)
        decision: GuardDecision | None = None
        try:
            decision, _insere = evaluate((), demande, GuardConfig())
        except RuntimeError:
            decision = None
        if decision is not None:
            self.assertNotEqual(decision.outcome, "launched")

    def _poser(
        self,
        garde: MemoryGuard,
        corps: str,
        *,
        attempt: str,
        now: datetime,
        number: int,
        actors: tuple[tuple[str, datetime], ...] = (),
    ) -> GuardDecision:
        return garde.claim(
            repository=_DEPOT,
            issue_number=number,
            view=self._vue(corps, actors),
            now=now,
            attempt=attempt,
        )

    def _demande(
        self,
        corps: str,
        *,
        attempt: str,
        now: datetime,
        number: int,
        actors: tuple[tuple[str, datetime], ...] = (),
    ) -> GuardClaim:
        return GuardClaim(
            repository=_DEPOT,
            issue_number=number,
            view=self._vue(corps, actors),
            now=now,
            attempt=attempt,
        )

    def _vue(
        self,
        corps: str,
        actors: tuple[tuple[str, datetime], ...] = (),
    ) -> IssueView:
        return IssueView(
            title="Titre",
            body=corps,
            state="open",
            labels=("mission",),
            actors=actors,
        )
