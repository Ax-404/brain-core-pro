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

### Jalon code (après J1b) — contrôle fiche story par le Brain

**Objectif :** étendre le contrôle brief existant (refus `brief_incomplet`) pour exiger aussi les champs fiche story : critères d’acceptation, fichiers concernés, hors périmètre, tests attendus. Pas d’implémentation dans ce document.

**Critères d’acceptation (courts) :**

- Un brief sans ces champs → refus `brief_incomplet` (même motif, champs étendus).
- Un brief avec ces champs non vides → passage du contrôle brief (sous réserve des règles déjà en vigueur).
- Aucun changement de `docs/gouvernance.yml`, ruleset ou settings dans ce jalon.
