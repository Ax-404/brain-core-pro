"""Acceptation S5 : CI verte sur la tête exacte, écrite avant le code.

Contrat à réaliser dans ``brain_core.ci_tete``. Ces tests n'exigent ni
script, ni workflow, ni ruleset. L'oracle n'appelle ni la forge, ni git,
ni le réseau. L'appelant fournit la tête et les commits connus.

``controler_tete(tete, preuve, connus) -> ControleTete``.
``rejouer_tete(declare, tete, connus) -> ControleTete``.
``rendre(resultat) -> str``.

Dataclasses gelés, champs exacts, sans validation dans
``__post_init__``. ``JobCi`` : ``nom``, ``statut``, ``conclusion``.
``CommitConnu`` : ``sha``, ``parents``. ``PreuveCi`` : ``sha``, ``jobs``.
``ControleTete`` : ``accepte``, ``motif``, ``sha``. Un champ de mauvais
type ou un résultat incohérent se construit ; les fonctions rendent
``illisible`` au lieu de lever.

``tete`` est la chaîne déjà produite pour la livraison, 40 hex
minuscules. Le module ne lance pas de commande. ``parents`` sont les
parents, jamais les enfants. Il n'y a pas de nom de branche : le lien
se décide par le SHA et cette chaîne de parents.

Un seul motif, le premier qui s'applique : ``illisible``, ``invente``,
``ambigu``, ``ancetre``, ``autre_branche``, ``manquant``, ``echec``,
``attente``. Accepté : ``accepte`` est le booléen vrai, ``motif`` est
``""``, ``sha`` est ``tete``. Refusé : ``accepte`` est le booléen faux,
``motif`` est l'un de ces huit, ``sha`` est ``""``. Aucune exception.
Deux appels donnent le même résultat. L'ordre de ``connus`` ne compte pas.

Forme, sinon ``illisible``. Comparer avec ``type(x) is``, pas
``isinstance``. ``tete`` : ``str`` de 40 hex minuscules. ``preuve`` :
``PreuveCi``, ``sha`` de type ``str``, ``jobs`` de type ``tuple`` dont
chaque élément est un ``JobCi``. ``nom`` et ``statut`` sont des ``str``.
``conclusion`` est ``str`` ou ``None``. ``connus`` est un ``tuple`` de
``CommitConnu``. Chaque SHA et chaque parent fait 40 hex minuscules.
Pas de SHA en double, pas de parent en double dans un commit, pas de
parent égal à son commit. Un parent absent du tuple reste valide. Un
cycle entre deux commits distincts reste valide. Pour ``rejouer_tete``,
``declare`` qui n'est pas ``str`` est ``illisible``.

Ensuite, une tête bien formée absente de ``connus`` est ``invente``,
même si le SHA déclaré est ambigu ou égal à cette tête. Une forme
invalide reste ``illisible`` avant ce cas.

SHA déclaré, sans retirer d'espace ni changer la casse. Chaîne vide,
caractère hors hex minuscule, ou longueur supérieure à 40 : ``invente``.
La chaîne vide est ``invente``, pas ``ambigu``. Longueur 40 : le commit
de ce SHA, sinon ``invente``. Longueur 1 à 6 : ``ambigu`` si elle
préfixe au moins un connu, sinon ``invente``. Longueur 7 à 39 : un seul
préfixe désigne ce commit ; zéro donne ``invente`` ; deux ou plus
donnent ``ambigu``.

Si ce commit n'est pas la tête : ``ancetre`` quand on l'atteint en
suivant seulement les parents, sans compter la tête, en retenant les
SHA déjà vus. Sinon ``autre_branche`` (descendant, cousin, autre ligne).
L'issue des jobs ne change pas ce motif.

Si le commit est la tête, seuls les jobs dont ``nom`` vaut ``test``
comptent. Les autres noms sont ignorés. Zéro job ``test`` :
``manquant``. Un job est un échec si ``conclusion`` vaut ``failure``,
``timed_out``, ``cancelled``, ``canceled``, ``action_required``,
``stale``, ``startup_failure`` ou ``error``. Un job est un succès si
``statut`` vaut ``completed`` et ``conclusion`` vaut ``success``. Tout
autre job ``test`` est en attente. Un échec parmi eux : ``echec``.
Sinon une attente : ``attente``. Sinon le contrôle est accepté.

``rejouer_tete`` s'arrête au lien. Un SHA qui désigne la tête est
accepté, sans regarder de job. Le lot n'est vert que si
``controler_tete`` et ``rejouer_tete(preuve.sha, tete, connus)`` sont
acceptés tous les deux. Le court (7 à 39, préfixe unique) et le long
(40) de la tête passent les deux quand le job ``test`` est un succès.

``rendre``, accepté : ``test success <sept> <quarante>\\n``, les sept
premiers caractères puis le SHA complet de ``resultat.sha``. Refusé
cohérent : ``refus <motif>\\n``. Type incorrect ou champs incohérents :
``refus illisible\\n``. Jamais d'exception. Le refus ne contient pas
de SHA. Pas de journal, pas de sortie standard ni d'erreur.

Imports autorisés dans le module : ``__future__``, ``dataclasses``,
``re``, ``typing``, ``collections``.
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from brain_core.ci_tete import (
    CommitConnu,
    ControleTete,
    JobCi,
    PreuveCi,
    controler_tete,
    rejouer_tete,
    rendre,
)


ROOT = Path(__file__).resolve().parent
REPO = ROOT.parents[2]
MODULE = REPO / "src" / "brain_core" / "ci_tete.py"
_AUTORISES = frozenset({"__future__", "dataclasses", "re", "typing", "collections"})
_APPELS = frozenset({"open", "print", "__import__", "system", "popen", "urlopen"})
_ECHECS = (
    "failure",
    "timed_out",
    "cancelled",
    "canceled",
    "action_required",
    "stale",
    "startup_failure",
    "error",
)
_ATTENTES = ("queued", "in_progress", "pending", "waiting", "requested")


def _sha(char: str) -> str:
    return char * 40


HEAD = _sha("a")
PARENT = _sha("b")
GRAND = _sha("c")
OTHER = _sha("d")
CHILD = _sha("e")
MERGE = _sha("9")
INVENT = _sha("f")
CYCLE_A = _sha("8")
CYCLE_B = _sha("7")
AMBIG_A = "1111111a" + ("0" * 32)
AMBIG_B = "1111111b" + ("0" * 32)
CONNUS = (
    CommitConnu(HEAD, (PARENT,)),
    CommitConnu(PARENT, (GRAND,)),
    CommitConnu(GRAND, ()),
    CommitConnu(OTHER, ()),
    CommitConnu(CHILD, (HEAD,)),
    CommitConnu(MERGE, (PARENT, OTHER)),
    CommitConnu(AMBIG_A, ()),
    CommitConnu(AMBIG_B, ()),
)
_LIENS = (
    ("parent", PARENT, "ancetre"),
    ("parent-court", PARENT[:7], "ancetre"),
    ("grand", GRAND, "ancetre"),
    ("autre", OTHER, "autre_branche"),
    ("autre-court", OTHER[:7], "autre_branche"),
    ("descendant", CHILD, "autre_branche"),
    ("fusion", MERGE, "autre_branche"),
    ("ambigu", "1111111", "ambigu"),
    ("ailleurs", AMBIG_A[:8], "autre_branche"),
    ("invente", INVENT, "invente"),
    ("invente-court", INVENT[:7], "invente"),
    ("trop-court", HEAD[:6], "ambigu"),
    ("trop-court-absent", "f" * 4, "invente"),
    ("casse", "A" * 7, "invente"),
    ("casse-long", "A" * 40, "invente"),
    ("casse-mixte", ("a" * 39) + "A", "invente"),
    ("vide", "", "invente"),
    ("trop-long", HEAD + "a", "invente"),
    ("espace", " " + HEAD[:6], "invente"),
)


def _job(
    nom: str = "test",
    statut: str = "completed",
    conclusion: str | None = "success",
) -> JobCi:
    return JobCi(nom=nom, statut=statut, conclusion=conclusion)


def _vert(sha: str) -> PreuveCi:
    return PreuveCi(sha=sha, jobs=(_job(),))


def _oui(sha: str) -> ControleTete:
    return ControleTete(accepte=True, motif="", sha=sha)


def _refus(motif: str) -> ControleTete:
    return ControleTete(accepte=False, motif=motif, sha="")


def _noms(cls: type) -> list[str]:
    return [item.name for item in dataclasses.fields(cls)]


def _nom_appel(func: ast.expr) -> str:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


class TestFormeS5(unittest.TestCase):
    def test_dossier_et_champs(self) -> None:
        self.assertEqual(ROOT.name, "s5_ci_tete_exacte")
        self.assertNotIn("-", ROOT.name)
        self.assertEqual(_noms(JobCi), ["nom", "statut", "conclusion"])
        self.assertEqual(_noms(CommitConnu), ["sha", "parents"])
        self.assertEqual(_noms(PreuveCi), ["sha", "jobs"])
        self.assertEqual(_noms(ControleTete), ["accepte", "motif", "sha"])
        for cls in (JobCi, CommitConnu, PreuveCi, ControleTete):
            with self.subTest(cls=cls.__name__):
                self.assertTrue(dataclasses.is_dataclass(cls))
                self.assertTrue(cls.__dataclass_params__.frozen)

    def test_gel_et_signatures(self) -> None:
        objets = (
            (_job(), "nom"),
            (CommitConnu(HEAD, ()), "sha"),
            (_vert(HEAD), "sha"),
            (_oui(HEAD), "sha"),
        )
        for obj, champ in objets:
            with self.subTest(champ=champ):
                with self.assertRaises(dataclasses.FrozenInstanceError):
                    setattr(obj, champ, "x")
        self.assertEqual(
            list(inspect.signature(controler_tete).parameters),
            ["tete", "preuve", "connus"],
        )
        self.assertEqual(
            list(inspect.signature(rejouer_tete).parameters),
            ["declare", "tete", "connus"],
        )
        self.assertEqual(list(inspect.signature(rendre).parameters), ["resultat"])

    def test_module_sans_entree_sortie(self) -> None:
        source = MODULE.read_text(encoding="utf-8")
        modules: set[str] = set()
        appels: set[str] = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                modules.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.level or node.module is None:
                    modules.add("relative")
                else:
                    modules.add(node.module.split(".")[0])
            elif isinstance(node, ast.Call):
                appels.add(_nom_appel(node.func))
        self.assertLessEqual(modules, _AUTORISES)
        self.assertTrue(appels.isdisjoint(_APPELS))

    def test_forme_invalide(self) -> None:
        class _Sous(PreuveCi):
            pass

        cas = (
            controler_tete(HEAD[:39], _vert(HEAD), CONNUS),
            controler_tete(_sha("A"), _vert(HEAD), CONNUS),
            controler_tete(HEAD + "\n", _vert(HEAD), CONNUS),
            controler_tete("", _vert(HEAD), CONNUS),
            rejouer_tete(HEAD, _sha("A"), CONNUS),
            rejouer_tete(None, HEAD, CONNUS),
            controler_tete(HEAD, PreuveCi(sha=1, jobs=(_job(),)), CONNUS),
            controler_tete(HEAD, PreuveCi(sha=HEAD, jobs=[_job()]), CONNUS),
            controler_tete(HEAD, _Sous(HEAD, (_job(),)), CONNUS),
            controler_tete(HEAD, PreuveCi(PARENT, (JobCi(1, "completed", "success"),)), CONNUS),
            controler_tete(HEAD, PreuveCi(HEAD, (JobCi("test", "completed", 1),)), CONNUS),
            controler_tete(HEAD, _vert(HEAD), list(CONNUS)),
            controler_tete(INVENT, PreuveCi(sha=1, jobs=()), CONNUS),
        )
        for got in cas:
            with self.subTest(got=got):
                self.assertEqual(got, _refus("illisible"))

    def test_graphe_invalide(self) -> None:
        doublon = CONNUS + (CommitConnu(HEAD, ()),)
        soi = tuple(item for item in CONNUS if item.sha != HEAD)
        soi = soi + (CommitConnu(HEAD, (HEAD,)),)
        parents = tuple(item for item in CONNUS if item.sha != OTHER)
        parents = parents + (CommitConnu(OTHER, (GRAND, GRAND)),)
        parent_court = tuple(item for item in CONNUS if item.sha != OTHER)
        parent_court = parent_court + (CommitConnu(OTHER, ("b",)),)
        for connus in (doublon, soi, parents, parent_court):
            with self.subTest(taille=len(connus)):
                got = controler_tete(HEAD, _vert(HEAD), connus)
                self.assertEqual(got, _refus("illisible"))


class TestNominauxS5(unittest.TestCase):
    def test_court_et_long(self) -> None:
        for declare in (HEAD, HEAD[:7], HEAD[:12], HEAD[:39]):
            with self.subTest(declare=len(declare)):
                got = controler_tete(HEAD, _vert(declare), CONNUS)
                replay = rejouer_tete(declare, HEAD, CONNUS)
                self.assertEqual(got, _oui(HEAD))
                self.assertEqual(replay, _oui(HEAD))
                self.assertIs(type(got.accepte), bool)
                self.assertEqual(rendre(got), f"test success {HEAD[:7]} {HEAD}\n")
                self.assertEqual(rendre(replay), f"test success {HEAD[:7]} {HEAD}\n")

    def test_autres_jobs_ignores_et_ordre(self) -> None:
        jobs = (_job(), _job(nom="lint", statut="completed", conclusion="failure"))
        got = controler_tete(HEAD, PreuveCi(HEAD, jobs), CONNUS)
        inverse = controler_tete(HEAD, _vert(HEAD), tuple(reversed(CONNUS)))
        encore = controler_tete(HEAD, _vert(HEAD), CONNUS)
        self.assertEqual(got, _oui(HEAD))
        self.assertEqual(inverse, _oui(HEAD))
        self.assertEqual(encore, _oui(HEAD))
        self.assertEqual(controler_tete(HEAD, PreuveCi(HEAD, (_job(), _job())), CONNUS), _oui(HEAD))

    def test_rejeu_ne_dispense_pas_du_job(self) -> None:
        replay = rejouer_tete(HEAD, HEAD, CONNUS)
        job = controler_tete(HEAD, PreuveCi(HEAD, (_job(conclusion="failure"),)), CONNUS)
        self.assertEqual(replay, _oui(HEAD))
        self.assertEqual(job, _refus("echec"))

    def test_parents_multiples_et_parent_absent(self) -> None:
        for declare in (PARENT, OTHER, GRAND):
            with self.subTest(declare=declare[:1]):
                self.assertEqual(controler_tete(MERGE, _vert(declare), CONNUS), _refus("ancetre"))
        self.assertEqual(controler_tete(MERGE, _vert(HEAD), CONNUS), _refus("autre_branche"))
        self.assertEqual(controler_tete(MERGE, _vert(MERGE[:7]), CONNUS), _oui(MERGE))
        connus = tuple(item for item in CONNUS if item.sha != HEAD)
        connus = connus + (CommitConnu(HEAD, (INVENT,)),)
        self.assertEqual(controler_tete(HEAD, _vert(HEAD), connus), _oui(HEAD))
        self.assertEqual(controler_tete(HEAD, _vert(INVENT), connus), _refus("invente"))

    def test_silence(self) -> None:
        sortie, erreur = io.StringIO(), io.StringIO()
        with patch("socket.socket", side_effect=RuntimeError("reseau")):
            with patch("subprocess.run", side_effect=RuntimeError("processus")):
                with redirect_stdout(sortie), redirect_stderr(erreur):
                    controler_tete(HEAD, _vert(HEAD), CONNUS)
                    rejouer_tete(HEAD[:7], HEAD, CONNUS)
                    rendre(_oui(HEAD))
        self.assertEqual(sortie.getvalue(), "")
        self.assertEqual(erreur.getvalue(), "")


class TestNegatifsS5(unittest.TestCase):
    def test_lien_et_rapport(self) -> None:
        for nom, declare, motif in _LIENS:
            with self.subTest(nom=nom):
                got = controler_tete(HEAD, _vert(declare), CONNUS)
                self.assertEqual(got, _refus(motif))
                self.assertEqual(rejouer_tete(declare, HEAD, CONNUS), _refus(motif))
                texte = rendre(got)
                self.assertEqual(texte, f"refus {motif}\n")
                if declare:
                    self.assertNotIn(declare, texte)
                self.assertNotIn(HEAD, texte)

    def test_tete_absente(self) -> None:
        self.assertEqual(controler_tete(INVENT, _vert(INVENT), CONNUS), _refus("invente"))
        self.assertEqual(controler_tete(INVENT, _vert("1111111"), CONNUS), _refus("invente"))
        self.assertEqual(rejouer_tete(INVENT, INVENT, ()), _refus("invente"))
        self.assertEqual(controler_tete(HEAD, _vert(HEAD), ()), _refus("invente"))

    def test_court_partage_et_cycle(self) -> None:
        partage = HEAD[:7] + "1" + HEAD[8:]
        connus = CONNUS + (CommitConnu(partage, ()),)
        self.assertEqual(controler_tete(HEAD, _vert(HEAD[:7]), connus), _refus("ambigu"))
        self.assertEqual(rejouer_tete(HEAD[:7], HEAD, connus), _refus("ambigu"))
        self.assertEqual(controler_tete(HEAD, _vert(HEAD), connus), _oui(HEAD))
        cycle = CONNUS + (CommitConnu(CYCLE_A, (CYCLE_B,)), CommitConnu(CYCLE_B, (CYCLE_A,)))
        self.assertEqual(controler_tete(CYCLE_A, _vert(CYCLE_B), cycle), _refus("ancetre"))
        self.assertEqual(controler_tete(CYCLE_A, _vert(CYCLE_A), cycle), _oui(CYCLE_A))
        self.assertEqual(rejouer_tete(CYCLE_B[:7], CYCLE_A, cycle), _refus("ancetre"))

    def test_lien_avant_issue_du_job(self) -> None:
        echec = (_job(conclusion="failure"),)
        self.assertEqual(controler_tete(HEAD, PreuveCi(PARENT, echec), CONNUS), _refus("ancetre"))
        self.assertEqual(controler_tete(HEAD, PreuveCi("1111111", echec), CONNUS), _refus("ambigu"))
        self.assertEqual(controler_tete(HEAD, PreuveCi(INVENT, echec), CONNUS), _refus("invente"))

    def test_job_manquant_echec_attente(self) -> None:
        manquants = (
            (),
            (_job(nom="lint"),),
            (_job(nom="Test"),),
            (_job(nom="test "),),
        )
        for jobs in manquants:
            with self.subTest(nom=jobs[0].nom if jobs else ""):
                got = controler_tete(HEAD, PreuveCi(HEAD, jobs), CONNUS)
                self.assertEqual(got, _refus("manquant"))
        for conclusion in _ECHECS:
            with self.subTest(conclusion=conclusion):
                jobs = (_job(conclusion=conclusion),)
                self.assertEqual(controler_tete(HEAD, PreuveCi(HEAD, jobs), CONNUS), _refus("echec"))
        queued = (_job(statut="queued", conclusion="failure"),)
        self.assertEqual(controler_tete(HEAD, PreuveCi(HEAD, queued), CONNUS), _refus("echec"))
        attentes = [_job(statut=statut, conclusion=None) for statut in _ATTENTES]
        attentes.extend(
            (
                _job(conclusion=None),
                _job(conclusion=""),
                _job(conclusion="skipped"),
                _job(conclusion="neutral"),
                _job(conclusion="pending"),
                _job(statut="queued", conclusion="success"),
                _job(conclusion="Success"),
                _job(conclusion="success "),
                _job(statut="completed ", conclusion="success"),
            )
        )
        for job in attentes:
            with self.subTest(statut=job.statut, conclusion=job.conclusion):
                got = controler_tete(HEAD, PreuveCi(HEAD, (job,)), CONNUS)
                self.assertEqual(got, _refus("attente"))
        melange = (_job(conclusion="failure"), _job(statut="queued", conclusion=None))
        self.assertEqual(controler_tete(HEAD, PreuveCi(HEAD, melange), CONNUS), _refus("echec"))
        incomplet = (_job(), _job(statut="in_progress", conclusion=None))
        self.assertEqual(controler_tete(HEAD, PreuveCi(HEAD, incomplet), CONNUS), _refus("attente"))

    def test_rendre_incoherent(self) -> None:
        self.assertEqual(rendre(ControleTete(True, "ancetre", HEAD)), "refus illisible\n")
        self.assertEqual(rendre(ControleTete(False, "", "")), "refus illisible\n")
        self.assertEqual(rendre(object()), "refus illisible\n")


if __name__ == "__main__":
    unittest.main()
