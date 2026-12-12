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

## L3 — revue déclarée (en vigueur)

L0, L1, L2 et L2+ restent en vigueur. Le même modèle peut servir plusieurs fois, comme en M1. La déclaration est vérifiée dans le job `test` existant, sans nouveau check required et sans toucher au ruleset.

Le corps de la pull request porte trois clés machine-lisibles :

```text
auteur-modele: <jeton>
relecteur-modele: <jeton>
revue: presente
```

L'étape `scripts/ci/revue_croisee.py` accepte le même modèle sur les deux clés. Elle refuse un champ manquant, un jeton falsifié (URL, espace, jeton illisible), et une revue absente. Hors `pull_request` sans corps, la sortie est calme. La CI prouve la cohérence de la déclaration (contrôle déclaratif).

Cible alignée perso (mise en œuvre = jalon S6, pas d’implémentation dans ce document) : normalisation NFKC des clés L3 ; refus si une clé est répétée avec des valeurs divergentes ; déclencheur `pull_request` y compris `edited` ; preuve de revue liée au SHA de tête de la PR.

## L4 — mesures et paliers (en vigueur)

L0 à L3 restent en vigueur. Le temps Axel par mission et les retours arrière sont mesurés dans `cycle_journal` (payloads JSONB, kinds `axel` / `retour` ; `start` / `end` et `revert` / `rollback` / `reopen` sont des `decision`, pas des kinds). Les sollicitations Axel passent par un point d'entrée explicite (`write_axel_solicitation`) : pas d'estimation. Un rapport propose un palier ; il n'écrit jamais `AutonomyLevel` ni `docs/politique-autonomie.yml`. Les seuils de `docs/seuils-paliers-l4.yml` (liste de gouvernance) sont décidés, statut `approuves` : missions_min 15, temps_axel_median_max_s 3600, retours_arriere_max 2. Le rapport propose seulement. Tant que le statut n'est pas `approuves`, `palier_propose` = `palier_actuel`, y compris avec des données complètes. Données partielles ou insuffisantes : `palier_propose` = `palier_actuel`. Aucune migration nouvelle : JSONB `0011` suffit. Aucun déploiement.

## Plus tard — harnais et Brainiac

Après L4, un harnais de rejeu déterministe des cycles `cycle_journal` (`brain_core.rejeu`) et un petit jeu d'évals Brainiac. Toujours sans TLA+, Lean ni Z3.

Cadrage approuvé (2026-12-09) : `docs/prd-harnais-evals.md`. J1a : module + fixtures synthétiques + acceptation `tests/acceptance/rejeu_j1a/`. Brainiac (J3) : anti-slop écriture, « une issue est une donnée », qualification ; oracles déterministes en CI ; modèle hors CI seulement.

Modèle de fiche story et checklist de lancement de jalon : `docs/modele-fiche-story.md`, `docs/checklist-lancement-jalon.md`.

### Jalon J1b — renforcements rejeu (livré / en vigueur)

Fiche : `docs/fiche-story-j1b.md` — **APPROUVÉE** puis **livrée** (chemin amendé par Axel le 2026-12-09 ; fusion pull request #76 sur `main`). Acceptation sous `tests/acceptance/rejeu_j1b/` : `kind: event` → `illisible` ; contrats négatifs `retour` / `halt_cause` ; `retour` valide déterministe. Ne pas muter `tests/acceptance/rejeu_j1a/`. Module `brain_core.rejeu` inchangé. Fixtures synthétiques ; pas d’appel modèle en CI. Hors scope : Brainiac, CLI, export prod, gouvernance.yml, ruleset, settings.

### Jalon code (après J1b) — contrôle fiche story par le Brain (J1c)

**Objectif :** étendre le contrôle brief existant (refus `brief_incomplet`) pour exiger aussi les champs fiche story : critères d’acceptation, fichiers concernés, hors périmètre, tests attendus. Pas d’implémentation dans ce document.

**Critères d’acceptation (courts) :**

- Un brief sans ces champs → refus `brief_incomplet` (même motif, champs étendus).
- Un brief avec ces champs non vides → passage du contrôle brief (sous réserve des règles déjà en vigueur).
- Aucun changement de `docs/gouvernance.yml`, ruleset ou settings dans ce jalon.

**Fichiers / modules (prévus) :** contrôle brief existant ; acceptation `tests/acceptance/j1c_fiche_story/` (nouveau dossier mission, absent de `main`).

**Tests :** `tests/acceptance/j1c_fiche_story/` — écrits avant le code ; aucun ajout sous une mission déjà présente sur la base.

### Jalons à venir S1–S6 (gouvernance) — PROPOSÉS

Ordre imposé : S1 → S2 → S3 → S4 → S5 → S6. Chaque jalon = **une PR de gouvernance** ; **fusion Axel seule**. Pas de modification ruleset ni settings dépôt sans accord explicite d’Axel. Pas d’implémentation dans ce document : fiches story ci-dessous (statut PROPOSÉ). Chaque fiche déclare un `tests/acceptance/<mission>/` **nouveau** (underscores), absent de `main` ; pas d’ajout sous une mission déjà sur la base (verrou L1). Les libellés « livré » / « en vigueur » ne sont posés qu’à la fusion Axel, jamais à l’initiative du codeur.

#### S1 — fuites host / IP / tailnet / machines dans les diffs

**Objectif :** détecter et refuser l’introduction dans un diff de fuites d’infrastructure (noms d’hôte, adresses IP, identifiants de tailnet, noms de machines), en plus des marqueurs secret déjà couverts ailleurs. Dépôt public : aucune valeur réelle dans les fixtures.

**Nominaux**

- [x] Un diff qui introduit un motif host / IP / tailnet / machine échoue avec un motif stable, sans réafficher la valeur. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Un diff sans ces motifs (ni secret) passe ce contrôle. *(implémenté sur branche ; en vigueur à la fusion Axel)*

**Négatifs**

- [x] Faux positif sur un placeholder documenté (ex. `owner/repo`, `example.invalid`) : exclu explicitement. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Aucune écriture hors rapport ; pas d’appel réseau ; pas de fuite dans les logs de contrôle. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Entrée illisible / non UTF-8 : `errors="replace"` par section, sans repli global. *(implémenté sur branche ; en vigueur à la fusion Axel)*

**Fichiers / modules :** `src/brain_core/fuites_infra.py` (`controler_diff` / `rendre`), entrée CI `scripts/ci/fuites_infra.py`, `tests/test_fuites_infra.py`, `tests/test_fuites_infra_ci.py`, `tests/acceptance/s1_fuites_infra/`, fiche `docs/fiche-story-s1.md` ; `scripts/ci/scan_secrets.py` intact ; étape dans le job `test` de `.github/workflows/ci.yml` (commit gouvernance séparé) ; `docs/gouvernance.yml` inchangé (`scripts/ci/` déjà préfixe).

**Hors périmètre :** ruleset, settings, nouveau check required ; inventaire d’infra réelle.

**Tests :** `tests/acceptance/s1_fuites_infra/` (nouveau dossier mission, absent de `main`) ; unitaires sur motifs ; CI sans modèle.

#### S2 — pas de réseau ni modèle en CI

**Objectif :** garantir que le job `test` n’effectue aucun appel réseau sortant ni appel modèle pour les oracles.

**Nominaux**

- [x] Les suites d’acceptation et contrôles CI du dépôt passent sans socket sortant ni client modèle. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Un test qui tenterait un appel modèle / HTTP sortant échoue de façon déterministe (garde ou mock d’interdiction). *(implémenté sur branche ; en vigueur à la fusion Axel)*

**Négatifs**

- [x] Présence d’une URL réelle ou d’un SDK modèle sur le chemin CI → refus documenté. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Contournement par variable d’environnement « opt-in réseau » absente du contrat → refus. *(implémenté sur branche ; en vigueur à la fusion Axel)*

**Fichiers / modules :** `src/brain_core/pas_reseau_ci.py` (`controler_chemin`, `activer_garde`, `rendre`), entrée `scripts/ci/pas_reseau_ci.py`, `tests/conftest.py`, `tests/test_pas_reseau_ci.py`, `tests/acceptance/s2_pas_reseau_ci/` ; étape du job `test` dans `.github/workflows/ci.yml`. Le chemin est ce job : scripts CI, modules locaux importés, conftest et ce workflow. `docs/gouvernance.yml` inchangé (`scripts/ci/` déjà préfixe).

**Hors périmètre :** évals hors CI (Brainiac modèle hors CI, J3), ruleset, settings.

**Tests :** `tests/acceptance/s2_pas_reseau_ci/` (nouveau dossier mission, absent de `main`) ; CI job `test` uniquement.

#### S3 — identité de commit agent

**Objectif :** contrôler l’identité auteur/committer des commits agent sur ce dépôt. **Décision (11/12/2026) :** l’identité de commit du lot est le login `brain-pro-dev-bot[bot]`.

**Nominaux**

- [x] Le contrôle machine confirme l’auteur et le committer sur la plage de commits du lot. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Écart d’identité → refus avec motif stable `ecart`. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Le lot retire l’identifiant numérique de l’application GitHub des fichiers suivis. Le login reste. *(implémenté sur branche ; en vigueur à la fusion Axel)*

**Négatifs**

- [x] Identité hors login → refus avec motif stable `login`. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Pas de ruleset dans ce lot. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Réintroduire la forme numérique d’adresse de l’application dans un fichier suivi → refus de l’oracle. *(implémenté sur branche ; en vigueur à la fusion Axel)*

**Fichiers / modules :** `src/brain_core/identite_agent.py` (`parser_identite`, `controler_plage`, `rendre`), entrée `scripts/ci/identite_agent.py`, login inchangé dans `src/brain_core/identities.py`, `docs/faits-durables.md`, `docs/grille-relecteur.md`, `tests/test_identite_agent.py`, `tests/acceptance/s3_identite_agent/` ; étape du job `test` dans `.github/workflows/ci.yml`. CI sans réseau pour ce contrôle.

**Hors périmètre :** ruleset / settings ; S4 ; création de compte.

**Tests :** `tests/acceptance/s3_identite_agent/` (nouveau dossier mission, absent de `main`) ; parsing identité ; cas négatifs ; CI sans réseau.

#### S4 — signaler un chemin de gouvernance

**Objectif :** couper le signal et le refus de fusion agent. Le palier effectif reste A0 : aucune fusion n’est branchée. Ce jalon n’est **pas** un contrôle d’intégrité / schéma YAML de `gouvernance.yml`, et il n’élargit pas cette liste.

Un chemin méta — la liste, `scripts/ci`, les workflows, le dossier `tests/acceptance/g1_fusion_gouvernance`, et le prédicat méta déjà écrit (`_meta_chemin` et le critère méta de `eligibilite_gouvernance`) — produit un refus de fusion agent, le signal écrit `revue d'Axel requise`, et l’étape du job `test` sort 0.

Un autre chemin de la liste produit le signal seul, sans refus général, sortie 0. Il reste éligible plus tard en A2 ou A3. Aucune fusion n’a lieu ici.

Un chemin hors liste n’est pas un refus de gouvernance.

Une liste vide ou illisible fait échouer le contrôle S4 seulement. Le classement de zones reste sortie 0.

Ce n’est pas un second refus unique pour toute la liste.

**Nominaux**

- [x] Chemin méta → refus de fusion agent, signal écrit, étape du job `test` à 0. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Autre chemin listé → signal seul, sortie 0, pas de fusion, éligible plus tard en A2 ou A3. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Chemin hors liste → pas un refus de gouvernance. *(implémenté sur branche ; en vigueur à la fusion Axel)*

**Négatifs**

- [x] Liste vide ou illisible → échec du contrôle S4, sans changer la sortie 0 du classement de zones. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Pas un second refus unique pour toute la liste. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [ ] Validation « YAML bien formé » / schéma de `gouvernance.yml` : hors scope de S4.

**Fichiers / modules :** `src/brain_core/gouvernance_signal.py` (`controler_chemins`, `rendre`, `ecrire_signal`), entrée `scripts/ci/gouvernance_signal.py`, étape du job `test` dans `.github/workflows/ci.yml`, `tests/test_gouvernance_signal.py`, `tests/acceptance/s4_gouvernance_signal/`. Le prédicat méta de `src/brain_core/eligibilite_gouvernance.py` est réutilisé ; ce module n’est pas modifié. `docs/gouvernance.yml` inchangé. CI sans réseau pour ce contrôle. Le verrou des dossiers d’acceptation déjà sur `main` n’est pas assoupli.

**Hors périmètre :** intégrité YAML ; élargir la liste ; fusion ; palier au-delà de A0 ; ruleset ; settings ; S6.

**Tests :** `tests/acceptance/s4_gouvernance_signal/` (nouveau dossier mission, absent de `main`) ; CI job `test`.

#### S5 — CI verte sur la tête exacte

**Objectif :** la preuve de vert CI cite le SHA exact de la tête livrée (pas seulement la branche).

**Nominaux**

- [x] Rapport / preuve de lot : job `test` success pour le SHA court et long de la tête. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Rejeu de preuve : le SHA déclaré = `git rev-parse HEAD` de la livraison. *(implémenté sur branche ; en vigueur à la fusion Axel)*

**Négatifs**

- [x] Succès CI sur un ancêtre ou une autre branche présenté comme preuve de la tête → refus. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] SHA tronqué ambigu ou inventé → refus. *(implémenté sur branche ; en vigueur à la fusion Axel)*

**Fichiers / modules :** documentation de preuve (faits durables / fiche story § Preuves), éventuel script de contrôle sous `scripts/ci/` ; `tests/acceptance/s5_ci_tete_exacte/` ; pas de nouveau workflow obligatoire.

**Hors périmètre :** nouveau check required, ruleset, settings.

**Tests :** `tests/acceptance/s5_ci_tete_exacte/` ; cas déterministes de comparaison SHA ; pas d’appel forge obligatoire dans l’oracle unitaire.

#### S6 — preuve revue L3 liée au SHA de tête

**Objectif :** aligner L3 sur la cible perso : la preuve de revue L3 (clés `auteur-modele` / `relecteur-modele` / `revue: presente` + passage CI) est **explicitement liée au SHA de tête** de la PR (même exigence de tête exacte que S5), avec NFKC des clés, refus des clés répétées divergentes, et déclencheur `pull_request` y compris `edited`. **Implémentation = ce jalon S6.**

**Nominaux**

- [x] Corps PR avec clés L3 valides (après NFKC) ; le même modèle peut figurer deux fois → passage `scripts/ci/revue_croisee.py` sur le job de la tête. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Preuve de lot : sortie CI L3 + SHA tête (court et long) coïncident avec `git rev-parse HEAD`. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Événement `pull_request` de type `edited` relance le contrôle L3 sur le corps à jour. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Clés L3 présentées sous formes Unicode équivalentes (NFKC) sont traitées comme les mêmes clés. *(implémenté sur branche ; en vigueur à la fusion Axel)*

**Négatifs**

- [x] Champ manquant, jeton falsifié, `revue` absente → refus. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Preuve L3 d’un ancêtre / autre SHA présentée comme preuve de la tête → refus. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Même clé L3 répétée avec des valeurs divergentes → refus. *(implémenté sur branche ; en vigueur à la fusion Axel)*
- [x] Hors `pull_request` sans corps : sortie calme (comportement actuel conservé). *(implémenté sur branche ; en vigueur à la fusion Axel)*

**Fichiers / modules :** `src/brain_core/revue_croisee.py`, `scripts/ci/revue_croisee.py`, `.github/workflows/ci.yml` (types `pull_request` dont `edited`), `tests/acceptance/s6_revue_l3_sha/`.

**Hors périmètre :** ruleset ; settings ; nouveau check required.

**Tests :** `tests/acceptance/s6_revue_l3_sha/` (ne pas ajouter sous `tests/acceptance/l3-revue-croisee/`) ; CI job `test` ; aucun appel modèle.

### Jalons proposés (non approuvés) — fiches courtes

Statut **PROPOSÉ** partout. Pas d’implémentation ici. Pas de ruleset / settings sans accord Axel.

#### Registre harnais / relais quota (fail-closed)

**Objectif :** registre versionné des harnais / relais de quota (Antigravity, Claude Code, Cursor, modèle maison, opencode, codex, t3code, orca) ; hors registre ou illisible → **fail-closed** (refus de lancement).

**Nominaux :** entrée connue + quota admissible → passage ; registre lu de façon déterministe.  
**Négatifs :** entrée absente / illisible / quota épuisé → refus ; pas d’appel modèle en CI pour ce contrôle.  
**Fichiers (prévus) :** doc + évent. YAML sous `docs/` ; adaptateur harnais ; `tests/acceptance/registre_harnais_quota/`.  
**Hors périmètre :** installer les outils (décision ouverte) ; secrets dans le registre public.  
**Tests :** `tests/acceptance/registre_harnais_quota/` (nouveau dossier mission, absent de `main`).

#### Correctif dry-run promotion exit ≠ 0

**Objectif :** `brain-lecture promouvoir --dry-run` sort **code ≠ 0** si une des cinq conditions est fausse (limitation actuelle documentée §8.4 de `docs/promotion.md` : exit 0 même si condition à 0).

**Nominaux :** dry-run avec cinq conditions à 1 → exit 0, rien écrit ; dry-run avec au moins une à 0 → exit ≠ 0, rien écrit.  
**Négatifs :** dry-run n’écrit ni DDL ni DML ; message sans secret.  
**Fichiers (prévus) :** `src/brain_core/` promotion / commande ; `tests/acceptance/promouvoir_dry_run/` ; `docs/promotion.md`.  
**Hors périmètre :** changer les cinq conditions ; ruleset.  
**Tests :** `tests/acceptance/promouvoir_dry_run/` (nouveau dossier mission, absent de `main`) ; pas d’ajout sous une mission déjà sur la base.

#### Investigation « ignore duplicate » CI prod

**Objectif :** cadrer une investigation (docs + critères) du comportement « ignore duplicate » observé en CI / prod — sans données réelles ni secrets dans le dépôt public.

**Nominaux :** note d’investigation avec hypothèses, oracles reproductibles sur fixtures synthétiques, conclusion proposée à Axel.  
**Négatifs :** pas d’export prod ; pas d’IP / hostname / secret dans la note.  
**Fichiers (prévus) :** note sous `docs/` ou lot dédié ; `tests/acceptance/ignore_duplicate/` si trou confirmé.  
**Hors périmètre :** correctif code avant conclusion ; toucher la prod.  
**Tests :** `tests/acceptance/ignore_duplicate/` (nouveau dossier mission, absent de `main`).

#### Paliers A0–A3 pro à cadrer

**Objectif :** cadrer (PRD / politique) le sens opérationnel des paliers `A0`–`A3` pour le Brain pro, sans écrire `docs/politique-autonomie.yml` ici.

**Nominaux :** document de cadrage proposé ; décisions listées pour Axel.  
**Négatifs :** aucune montée de palier automatique ; pas d’écriture politique sans PR gouvernance.  
**Fichiers (prévus) :** doc de cadrage ; liens `docs/autonomie.md` / `docs/politique.md` ; `tests/acceptance/paliers_a0_a3/`.  
**Hors périmètre :** fusion de politique ; L4 `propose_palier` déjà en vigueur (ne pas confondre).  
**Tests :** `tests/acceptance/paliers_a0_a3/` (nouveau dossier mission, absent de `main`).

#### Ajouts crew Lauren Tan à cadrer

**Objectif :** cadrer d’éventuels ajouts « crew » inspirés des pratiques Lauren Tan (rôles, relais, revue) — **proposition seulement**.

**Nominaux :** brief de cadrage avec périmètre, non-objectifs, critères d’acceptation futurs.  
**Négatifs :** pas d’installation d’outil ; pas de changement de gouvernance sans oui Axel.  
**Fichiers (prévus) :** doc de cadrage sous `docs/` ; `tests/acceptance/crew_lauren_tan/`.  
**Hors périmètre :** implémentation crew ; règles forge.  
**Tests :** `tests/acceptance/crew_lauren_tan/` (nouveau dossier mission, absent de `main`).

#### Grille revue OWASP

**Objectif :** étendre ou compléter la grille de relecture avec des points OWASP applicables (ASVS / Top 10) au périmètre de ce dépôt, sans checklist générique hors sujet.

**Nominaux :** grille proposée liée à `docs/grille-relecteur.md` ; items vérifiables.  
**Négatifs :** pas d’exigence de scan externe payant en CI sans accord ; pas de secret dans la grille.  
**Fichiers (prévus) :** `docs/grille-relecteur.md` (ou annexe) ; `tests/acceptance/grille_owasp/`.  
**Hors périmètre :** ruleset ; nouveau check required sans oui Axel.  
**Tests :** `tests/acceptance/grille_owasp/` (nouveau dossier mission, absent de `main`).

### Décisions ouvertes (Axel)

1. **Ordre J3 vs S1–S6** — Brainiac (J3) avant, après, ou entrelacé avec les jalons gouvernance S1–S6 ?
2. **Identité S3** — tranchée le 11/12/2026 : l’identité de commit du lot est le login `brain-pro-dev-bot[bot]`.
3. **Installer Antigravity / Claude Code / modèle maison** — oui/non, lesquels, et sous quelles frontières (registre fail-closed ci-dessus).
4. **Approbation des seuils L4** — tranchée le 2026-12-11 : `docs/seuils-paliers-l4.yml` a le statut `approuves`, missions_min 15, temps_axel_median_max_s 3600, retours_arriere_max 2.
