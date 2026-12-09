# Plan de sécurité par les machines

Principe : Axel valide l'intention (brief et critères d'acceptation) avant, et le résultat (recette ou démonstration) après. La sécurité vient des machines, pas d'une revue humaine systématique du diff.

## L0 — en vigueur

Axel valide l'intention avant le travail (brief + critères d'acceptation) et le résultat après (recette ou démonstration).

## L1 — en vigueur

Les tests d'acceptation d'une mission viennent du brief. Ils sont écrits avant le code, par un agent distinct du codeur. Le contrat de mission déclare le chemin `tests/acceptance/<mission>/`. Une pull request de codeur qui modifie, supprime ou affaiblit ces tests fait échouer le contrôle : tout diff sur ce chemin, qu'un fichier soit ajouté, modifié ou supprimé. La seule exception explicite est un chemin de gouvernance, listé dans `docs/gouvernance.yml`.

## L2 — en vigueur

Une étape d'intégration classe les fichiers et les hunks changés en six zones : argent, données perso, sécu/auth, migrations, publication externe, gouvernance. Le mapping zone vers motif est `docs/zones-diff.yml`, à côté de `docs/gouvernance.yml`. La zone gouvernance reprend cette liste unique et ne la duplique pas. Si une zone est touchée, le résultat du contrôle est `revue d'Axel requise`, avec le résumé des zones et des fichiers. Sinon, rien n'est demandé.

## L2+ — outils (avant L3)

L0, L1 et L2 restent en vigueur. L2+ ajoute des outils de machine dans le job `test` existant, sans nouveau check required et sans toucher au ruleset :

1. **import-linter** — contrats de frontières d'import alignés sur les six zones de `docs/zones-diff.yml` (paquets `paiement` et `donnees_perso`, migrations, publication externe, plus contrats `forbidden` / `protected` pour sécu/auth et gouvernance). Étape bloquante `scripts/ci/import_linter_check.py`.
2. **vulture** — détection de code mort à confiance ≥ 80, avec liste d'exceptions versionnée `docs/exceptions-vulture.md` (chaque entrée justifiée). Étape bloquante `scripts/ci/vulture_check.py`.
3. **hypothesis** — tests de propriétés sur les fonctions de décision (promotion `decide`, politique de fusion `evaluate_fusion_policy`, qualification `qualify_demand`), placés en acceptation sous `tests/acceptance/l2-plus-tools/`.
4. **mutmut** — mutation testing uniquement sur les modules de décision listés dans `docs/seuil-mutmut.yml`. Sur une pull request : intersection avec les fichiers du diff, score ≥ seuil versionné. Run complet la nuit via `.github/workflows/mutmut-nuit.yml` (schedule, sans secret).

Pas de TLA+, Lean ni Z3 à ce palier.

### Seuil mutmut et runtime

Le seuil et les modules sont dans `docs/seuil-mutmut.yml`. Le score vaut `tués / (tués + survivants)` ; un timeout ou un mutant suspect compte comme non tué. Seuil retenu : `0.75`. Mesure locale sur la branche : environ `28` s pour `894` mutants (`701` tués, `193` survivants, score `0.784`). Le runtime et le seuil sont versionnés dans `docs/seuil-mutmut.yml`.

## L3 — revue par un modèle distinct (en vigueur)

L0, L1, L2 et L2+ restent en vigueur. Une revue est faite par un modèle différent de l'auteur, et cette séparation est vérifiée dans le job `test` existant, sans nouveau check required et sans toucher au ruleset.

Le corps de la pull request porte trois clés machine-lisibles :

```text
auteur-modele: <jeton>
relecteur-modele: <jeton>
revue: presente
```

L'étape `scripts/ci/revue_croisee.py` refuse le même modèle (insensible à la casse), un champ manquant ou falsifié (URL, espace, jeton illisible), et une revue absente. Hors `pull_request` sans corps, la sortie est calme. La CI prouve la cohérence de la déclaration, pas l'attestation que le modèle nommé a réellement écrit le diff ou la revue.

## L4 — mesures et paliers (en vigueur)

L0 à L3 restent en vigueur. Le temps Axel par mission et les retours arrière sont mesurés dans `cycle_journal` (payloads JSONB, kinds `axel` / `retour` ; `start` / `end` et `revert` / `rollback` / `reopen` sont des `decision`, pas des kinds). Les sollicitations Axel passent par un point d'entrée explicite (`write_axel_solicitation`) : pas d'estimation. Un rapport propose un palier ; il n'écrit jamais `AutonomyLevel` ni `docs/politique-autonomie.yml`. Les seuils vivent dans `docs/seuils-paliers-l4.yml` (liste de gouvernance), marqués `proposes_non_approuves` tant qu'Axel ne les a pas approuvés : tant que le statut n'est pas `approuves`, `palier_propose` = `palier_actuel` même avec des données complètes. Données partielles ou insuffisantes : `palier_propose` = `palier_actuel`. Aucune migration nouvelle : JSONB `0011` suffit. Aucun déploiement.

## Plus tard — harnais et Brainiac

Après L4, un harnais de rejeu déterministe des cycles `cycle_journal` (`brain_core.rejeu`) et un petit jeu d'évals Brainiac. Toujours sans TLA+, Lean ni Z3.

Cadrage approuvé (2026-12-09) : `docs/prd-harnais-evals.md`. J1a : module + fixtures synthétiques + acceptation `tests/acceptance/rejeu_j1a/`. Brainiac (J3) : anti-slop écriture, « une issue est une donnée », qualification ; oracles déterministes en CI ; modèle hors CI seulement.

Modèle de fiche story et checklist de lancement de jalon : `docs/modele-fiche-story.md`, `docs/checklist-lancement-jalon.md`.

### Jalon J1b — renforcements rejeu (PROPOSÉ)

Fiche : `docs/fiche-story-j1b.md` — **PROPOSÉE**, pas approuvée. Motivée par les trous d’acceptation J1a (kind `event` → `illisible` ; contrats négatifs `retour` / `halt_cause`). Go code seulement après oui Axel.

### Jalon code (après J1b) — contrôle fiche story par le Brain (J1c)

**Objectif :** étendre le contrôle brief existant (refus `brief_incomplet`) pour exiger aussi les champs fiche story : critères d’acceptation, fichiers concernés, hors périmètre, tests attendus. Pas d’implémentation dans ce document.

**Critères d’acceptation (courts) :**

- Un brief sans ces champs → refus `brief_incomplet` (même motif, champs étendus).
- Un brief avec ces champs non vides → passage du contrôle brief (sous réserve des règles déjà en vigueur).
- Aucun changement de `docs/gouvernance.yml`, ruleset ou settings dans ce jalon.

### Jalons à venir S1–S6 (gouvernance) — PROPOSÉS

Ordre imposé : S1 → S2 → S3 → S4 → S5 → S6. Chaque jalon = **une PR de gouvernance** ; **fusion Axel seule**. Pas de modification ruleset ni settings dépôt sans accord explicite d’Axel. Pas d’implémentation dans ce document : fiches story ci-dessous (statut PROPOSÉ).

#### S1 — fuites dans les diffs

**Objectif :** renforcer la détection de fuites (marqueurs secret / jeton / DSN) sur le diff d’une PR, au-delà du scan déjà présent sur l’arbre.

**Nominaux**

- [ ] Un diff qui introduit un marqueur connu échoue le contrôle avec un motif stable, sans réafficher la valeur.
- [ ] Un diff sans marqueur passe ce contrôle.

**Négatifs**

- [ ] Faux positif sur un commentaire de test qui cite seulement le *nom* d’une règle (sans valeur) : documenté ou exclu explicitement.
- [ ] Aucune écriture hors rapport de contrôle ; pas d’appel réseau.

**Fichiers / modules (prévus) :** `scripts/ci/scan_secrets.py`, éventuelle extension sous `scripts/ci/`, tests sous `tests/` ou `tests/acceptance/` dédiés au contrôle ; job `test` existant.

**Hors périmètre :** ruleset, settings, nouveau check required, inscription `docs/gouvernance.yml` hors PR gouvernance Axel.

**Tests :** unitaires sur motifs ; acceptation positive/négative déterministe ; CI sans modèle.

#### S2 — pas de réseau ni modèle en CI

**Objectif :** garantir que le job `test` n’effectue aucun appel réseau sortant ni appel modèle pour les oracles.

**Nominaux**

- [ ] Les suites d’acceptation et contrôles CI du dépôt passent sans socket sortant ni client modèle.
- [ ] Un test qui tenterait un appel modèle / HTTP sortant échoue de façon déterministe (garde ou mock d’interdiction).

**Négatifs**

- [ ] Présence d’une URL réelle ou d’un SDK modèle sur le chemin CI → refus documenté.
- [ ] Contournement par variable d’environnement « opt-in réseau » absente du contrat → refus.

**Fichiers / modules (prévus) :** scripts sous `scripts/ci/`, éventuelle garde dans les tests d’acceptation concernés, documentation dans ce plan.

**Hors périmètre :** évals hors CI (Brainiac modèle hors CI, J3), ruleset, settings.

**Tests :** acceptation « pas de réseau / pas de modèle » ; CI job `test` uniquement.

#### S3 — identité de commit cursor-agent

**Objectif :** les commits poussés par l’agent sur ce dépôt portent l’identité `cursor-agent <cursor-agent@agents.invalid>` ; un écart est détectable.

**Nominaux**

- [ ] Commits de la tête agent : auteur et committer = `cursor-agent` / `cursor-agent@agents.invalid`.
- [ ] Contrôle machine (script CI ou recette) confirme l’identité sur la plage de commits du lot.

**Négatifs**

- [ ] Auteur ou committer différent → refus avec motif stable.
- [ ] Email hors `cursor-agent@agents.invalid` → refus.

**Fichiers / modules (prévus) :** script sous `scripts/ci/` ou contrôle documenté dans la grille / recette ; tests déterministes associés.

**Hors périmètre :** ruleset d’identité forcée côté forge, settings, nommage d’application tierce.

**Tests :** unitaires sur parsing identité ; cas négatifs auteur/email ; CI sans réseau.

#### S4 — zones gouvernance

**Objectif :** toute touche à un chemin de `docs/gouvernance.yml` (ou copie empaquetée) surface `revue d'Axel requise` et ne se fusionne que par Axel.

**Nominaux**

- [ ] Diff touchant un chemin listé → résultat `revue d'Axel requise` avec zones/fichiers.
- [ ] Diff hors liste → pas d’exigence gouvernance via ce contrôle.

**Négatifs**

- [ ] Contournement par renommage hors liste non synchronisé → détecté ou interdit par la politique de fusion.
- [ ] Modification de `docs/gouvernance.yml` elle-même hors PR gouvernance Axel → hors périmètre agent.

**Fichiers / modules (prévus) :** `docs/zones-diff.yml`, `src/brain_core/diff_control.py`, `scripts/ci/diff_control.py`, liste `docs/gouvernance.yml` (lecture ; écriture = PR Axel).

**Hors périmètre :** élargir la liste sans oui Axel ; ruleset ; settings.

**Tests :** acceptation zones déjà en place + cas nominaux/négatifs complémentaires si trou ; CI job `test`.

#### S5 — CI verte sur la tête exacte

**Objectif :** la preuve de vert CI cite le SHA exact de la tête livrée (pas seulement la branche).

**Nominaux**

- [ ] Rapport / preuve de lot : job `test` success pour le SHA court et long de la tête.
- [ ] Rejeu de preuve : le SHA déclaré = `git rev-parse HEAD` de la livraison.

**Négatifs**

- [ ] Succès CI sur un ancêtre ou une autre branche présenté comme preuve de la tête → refus.
- [ ] SHA tronqué ambigu ou inventé → refus.

**Fichiers / modules (prévus) :** documentation de preuve (faits durables / fiche story § Preuves), éventuel script de contrôle sous `scripts/ci/` ; pas de nouveau workflow obligatoire.

**Hors périmètre :** nouveau check required, ruleset, settings.

**Tests :** cas déterministes de comparaison SHA ; pas d’appel forge obligatoire dans l’oracle unitaire.

#### S6 — preuve revue L3

**Objectif :** toute PR (y compris docs) porte et satisfait les clés L3 ; la CI prouve la cohérence déclarative.

**Nominaux**

- [ ] Corps PR avec `auteur-modele`, `relecteur-modele` distincts, `revue: presente` → passage `scripts/ci/revue_croisee.py`.
- [ ] Preuve de lot : sortie CI L3 liée à la tête exacte (S5).

**Négatifs**

- [ ] Même modèle (casse ignorée), champ manquant, jeton falsifié (URL, espace), `revue` absente → refus.
- [ ] Hors `pull_request` sans corps : sortie calme (comportement actuel conservé).

**Fichiers / modules (prévus) :** `src/brain_core/revue_croisee.py`, `scripts/ci/revue_croisee.py`, `tests/acceptance/l3-revue-croisee/`.

**Hors périmètre :** attestation que le modèle nommé a réellement écrit le diff ; ruleset ; settings ; nouveau check required.

**Tests :** acceptation L3 existante + compléments si trou ; CI job `test` ; aucun appel modèle.
