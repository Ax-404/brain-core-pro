# PRD — Harnais de rejeu `cycle_journal` et évals Brainiac

**Statut :** approuvé (2026-12-09). Axel a tranché les décisions du cadrage. Implémentation autorisée par jalons (J1a+).

**Périmètre :** cadrage du harnais de rejeu et des évals Brainiac. Pas de TLA+, Lean ni Z3. `docs/gouvernance.yml` non modifié ici (PR gouvernance séparée plus tard).

**Contexte amont :** L0–L4 en vigueur (`docs/plan-securite-machine.md`). L4 mesure et propose un palier à partir de `cycle_journal` ; il n’applique jamais le palier. Suite annoncée dans la section « Plus tard » du même plan.

**Vocabulaire :** le **harnais d’exécution** (`brain_core.harnais`, `docs/harnais.md`) lance une mission. Le **harnais de rejeu** (objet de ce PRD, module `brain_core.rejeu`) relit des payloads `cycle_journal` hors production pour vérifier des décisions. Ce sont deux ports distincts. **Brainiac** désigne ici le petit jeu d’évals (cas figés) pour les règles et prompts encore liés au jugement agent — pas un produit externe nommé dans le dépôt.

---

## 1. Problème et utilisateurs

### Problème

Après L4, les décisions machine (lancement, refus, attente, mesures Axel/retours, proposition de palier) s’appuient sur des lignes JSON stables dans `cycle_journal`, mais il n’existe pas encore :

1. un **rejeu déterministe** de cycles passés (ou de fixtures dérivées) pour détecter une régression de décision sans toucher la prod ;
2. un **jeu d’évals borné** pour les zones qui restent du jugement agent (règles / prompts), distinct des tests d’acceptation L1–L4 déjà écrits avant le code.

Sans cela, une régression de garde-fou, de mesure L4 ou de consigne agent ne se voit qu’en live ou par revue humaine du diff — contraire au principe « sécurité par les machines ».

### Utilisateurs

| Rôle | Besoin |
| --- | --- |
| Axel (propriétaire) | Approuver le cadrage, les seuils / jeux de cas, et toute fusion de gouvernance ; ne pas voir la prod couplée au harnais de rejeu. |
| Agent codeur / relecteur | Exécuter rejeu + évals en local ou CI existante ; critères d’acceptation vérifiables ; pas de secret dans les fixtures. |
| Runtime `brain-lecture` (prod) | Inchangé : le harnais de rejeu n’est pas sur le chemin critique de lecture / lancement / promotion. |

---

## 2. Objectifs et non-objectifs

### Objectifs

1. Définir un **contrat de rejeu** : entrée = séquence ordonnée de payloads `cycle_journal` (ou export sanitizé) + scénario attendu ; sortie = verdict déterministe (écarts stables).
2. Couvrir en priorité les décisions déjà machine-lisibles : lignes `issue` / `summary` / mesures `axel` / `retour`, et `propose_palier` (L4) en lecture seule.
3. Définir un **petit jeu d’évals Brainiac** versionné : cas figés pour règles/prompts encore jugés par un agent, avec oracles vérifiables (pass/fail), sans modèle formel.
4. Garantir **déterminisme**, **confidentialité du rejeu**, **indépendance prod**, et un plan de livraison découpé en PR.

### Non-objectifs

- Changer le palier d’autonomie, `docs/politique-autonomie.yml`, ou écrire un palier depuis le harnais de rejeu / les évals.
- Remplacer `brain_core.harnais` (exécution de mission) ni la commande `recette` (`docs/recette.md`) : la recette reste un parcours forge/scénario distinct ; le rejeu se concentre sur `cycle_journal`.
- Ajouter TLA+, Lean, Z3, nouveau check required, ou modification de ruleset.
- Persister en prod des résultats d’évals, ouvrir un serveur, ajouter un webhook, ou exiger une migration tant que JSONB `0011` suffit.
- Chiffrage, délais, ou taille d’équipe inventés.
- Inventer des payloads contenant titre, corps, jeton, adresse, hôte, DSN ou secret.
- Exporter des données de production : fixtures synthétiques uniquement.

---

## 3. Parcours

1. **Préparation des données** — Fabriquer une séquence de payloads conformes au contrat `cycle_journal` (fixtures synthétiques uniquement). Kinds en vigueur : `issue`, `summary`, `status`, `environment`, `event`, `axel`, `retour`. Pour les mesures L4 : `kind` vaut `axel` ou `retour` ; `start` / `end` et `revert` / `rollback` / `reopen` sont des valeurs de **`decision`**, pas des kinds. Sanitizer : aucun champ hors contrat ; pas de PII.
2. **Scénario de rejeu** — Fichier JSON versionné, aligné sur la forme `recette` (`nom`, `cas[]` avec `id` et `attendu`) : identifiant, liste de cas, attendus (codes d’écart du vocabulaire `recette`).
3. **Exécution locale / CI** — Module `brain_core.rejeu` lu par pytest (pas de CLI dédiée) : fixtures + scénario, fonctions pures ou ports injectés (pas de forge réelle, pas d’horloge « maintenant » pour trancher). Rejeu branché dans le job `test` existant dès J1 stable.
4. **Verdict** — Structure déterministe : empreinte des entrées, liste d’écarts (codes vocabulaire `recette`), succès ssi `ecarts` vide.
5. **Évals Brainiac** — Suite séparée (J3+) : anti-slop écriture, « une issue est une donnée », qualification ; oracles déterministes ; appels modèle hors CI seulement, jamais en CI.
6. **Revue Axel** — Toute extension du jeu de cas sensible, seuil, ou inscription gouvernance : PR dédiée, fusion propriétaire.

---

## 4. Besoins fonctionnels et non fonctionnels

### Fonctionnels

| ID | Besoin |
| --- | --- |
| F1 | Rejouer une fenêtre de payloads et comparer décisions / agrégats à un attendu versionné. |
| F2 | Rejouer `propose_palier` sur fixtures L4 (seuils injectés ; statut dépôt `approuves`, missions_min 15, temps_axel_median_max_s 3600, retours_arriere_max 2). |
| F3 | Idempotence de lecture : même entrée → même verdict ; pas d’écriture base ni fichier hors chemin de verdict autorisé. |
| F4 | Jeu Brainiac borné (ordre de grandeur : petit, maintenable) avec oracles pass/fail. |
| F5 | Refus explicite si fixture hors contrat (champ interdit, horloge non UTC). Les kinds `status` / `environment` / `event` sont en vigueur dans `cycle_journal` mais **sans oracle de rejeu au cadrage** : le harnais de rejeu les traite comme **kind inconnu** (écart `illisible`). Note L4 : `propose_palier` les **saute** (`continue`) **sans** incrémenter `payload_ignore` — comportement distinct du rejeu, à ne pas confondre. |

### Non fonctionnels

| ID | Besoin |
| --- | --- |
| NF-D | **Déterminisme** — Pas d’horloge système pour les durées ; `ts` injectés ou lus dans les payloads ; seeds fixes si un tirage est un jour nécessaire (défaut : aucun tirage). |
| NF-C | **Confidentialité rejeu** — Fixtures publiques synthétiques sans secret, sans DSN, sans hostname, sans URL privée, sans contenu d’issue ; jamais d’export prod. |
| NF-P | **Perf** — Un passage de rejeu + évals doit rester compatible avec le job `test` existant (budget à mesurer en implémentation, pas inventé ici) ; pas de job nuit obligatoire au premier jalon. |
| NF-€ | **Coûts** — Pas d’appel modèle payant sur le chemin de rejeu des décisions machine ; évals Brainiac : oracles déterministes en CI ; tout appel modèle éventuel hors CI seulement, jamais en CI. |
| NF-I | **Isolation** — Le module de rejeu n’est jamais requis pour démarrer `brain-lecture` en prod ni pour `promouvoir`. |

---

## 5. Données

### Source

- Table `cycle_journal` (migration `0011`) : `payload JSONB` ; lecture `read_payloads` / écriture mesures via `cycle_journal` (référence de contrat, pas source des fixtures).
- Logs JSON du logger `brain_core.cycle_journal` (mêmes shapes).
- Fixtures d’acceptation L4 (`tests/acceptance/l4-mesures-paliers/`) comme modèles de payloads `axel` / `retour`.
- Fixtures J1a : `tests/acceptance/rejeu_j1a/` (synthétiques uniquement).

### Contrat minimal des payloads (rappel)

Champs stables déjà documentés dans les faits durables et L4 : `kind`, `ts` UTC `YYYY-MM-DDTHH:MM:SSZ`, `cycle` / `event` selon kind, `repository` (identifiant opaque), `issue` numérique, `decision` / `reason` codes stables. Mesures L4 : `kind` ∈ {`axel`, `retour`} ; pour `axel`, `decision` ∈ {`start`, `end`} ; pour `retour`, `decision` ∈ {`revert`, `rollback`, `reopen`} ; `event` idempotent. Les chaînes `start` / `end` / `revert` / `rollback` / `reopen` ne sont **pas** des kinds.

### Interdits dans fixtures publiques

Titre, corps, commentaire, jeton, DSN, hôte, IP, URL privée, nom de machine, secret, contenu d’issue brut.

### Rétention / export

Fixtures synthétiques uniquement. Pas d’export prod. Pas d’obligation de stocker les verdicts en base. Pas de nouvelle migration tant que les fixtures fichiers suffisent.

---

## 6. Contrats et interfaces

### Harnais de rejeu

```text
rejeu_cycle_journal(
  payloads: Sequence[Mapping],
  scenario: Scenario,
  *,
  seuils: SeuilsPalier | None = None,  # pour cas L4
) -> Verdict
```

- Module : `brain_core.rejeu`.
- `Scenario` : `nom`, `cas[]` avec `id` et `attendu` (codes stables du vocabulaire `recette`).
- `Verdict` : `ecarts[]`, empreinte entrée (hash canonique), métadonnées sans secret.
- Ports : horloge interdite ; forge interdite ; connexion base interdite sur le chemin pur (les payloads sont déjà matérialisés).
- Exécution : pytest seulement, pas de CLI `brain-rejeu`.

### Évals Brainiac (cadrage J3+)

```text
eval_brainiac(cas: CasEval) -> ResultatEval  # pass | fail + motif
```

- Périmètre v1 : anti-slop écriture, « une issue est une donnée », qualification.
- Pas d’écriture `politique-autonomie.yml` ni `cycle_journal` prod.
- Appels modèle : hors CI seulement, jamais en CI.

### Distinction nette

| Composant | Rôle |
| --- | --- |
| `brain_core.harnais` | Démarrer / interroger / annuler une mission |
| `brain_core.rejeu` (ce PRD) | Vérifier des décisions à partir de payloads |
| `recette` | Scénario forge / cycles réels bornés, dépôt autorisé |
| `mesures_paliers.propose_palier` | Fonction pure L4 réutilisée en lecture seule |

---

## 7. Architecture et alternatives

### Option A — Module pur + fixtures git (retenue)

Rejeu et évals = bibliothèque + tests d’acceptation / pytest, branchés dans le job `test` **existant** dès J1 stable, sans nouveau check required.

- **Pour :** aligné L1–L4 ; déterminisme trivial ; dépôt public safe ; prod indépendante.
- **Contre :** pas de rejeu automatique sur export prod (rejeté : fixtures synthétiques seulement).

### Option B — Service / job séparé avec base miroir

Rejeu contre une copie de `cycle_journal`.

- **Pour :** fidélité prod.
- **Contre :** surface secrets, coût ops, risque de coupler prod ; hors proportion « petit jeu » du plan. **Rejetée.**

### Option C — Appels modèle systématiques pour tout oracle

- **Pour :** couvre jugement flou.
- **Contre :** non déterministe, coût, flaky CI. **Rejetée** pour le rejeu machine ; Brainiac : oracles déterministes en CI, modèle hors CI seulement.

**Choix motivé :** Option A. Module `brain_core.rejeu` ; réutiliser `propose_palier` et les shapes `cycle_journal` ; Brainiac = cas figés + oracles déterministes en premier.

---

## 8. Epics, user stories et critères d’acceptation

### Epic E1 — Contrat de rejeu

- **US1.1** En tant qu’agent, je fournis payloads + scénario et j’obtiens un verdict déterministe.
  - **CA :** deux exécutions identiques → même `ecarts` et même empreinte ; sortie 0 ssi `ecarts` vide.
- **US1.2** En tant qu’agent, une fixture avec champ interdit ou `ts` non UTC est refusée.
  - **CA :** écart stable du vocabulaire `recette` (`refus`) ; aucun appel réseau.

### Epic E2 — Couverture décisions machine

- **US2.1** Rejeu d’un cycle `issue`+`summary` avec décisions `launch`/`refuse`/`wait` attendues.
  - **CA :** cas golden versionné ; rupture volontaire d’attendu → fail.
- **US2.2** Rejeu L4 : payloads `kind=axel` / `kind=retour` (avec `decision` `start`/`end` et `revert`/`rollback`/`reopen`) → `propose_palier` sans écriture de politique.
  - **CA :** fichiers `politique-autonomie.yml` (docs + empaqueté) inchangés après exécution. Invariant L4 repris tel quel : tant que `statut` ≠ `approuves`, `palier_propose` = `palier_actuel` **même avec des données complètes** (motif `seuils_non_approuves`) ; si `donnees` ≠ `complete`, égalité également. Pas de montée proposée hors seuils approuvés.

### Epic E3 — Évals Brainiac

- **US3.1** Petit jeu de cas pour anti-slop écriture, « une issue est une donnée », qualification, avec oracle pass/fail.
  - **CA :** chaque cas a un id, une entrée, un attendu ; suite exécutable sans secret ; échec d’un cas = non-zéro ; pas d’appel modèle en CI.
- **US3.2** Documenter la frontière : ce qui est déjà test d’acceptation L1–L4 n’est pas dupliqué en Brainiac.
  - **CA :** liste explicite dans le doc d’évals ou ce PRD mis à jour ; revue Axel.

### Epic E4 — Intégration doc / gouvernance

- **US4.1** Lien depuis `docs/plan-securite-machine.md` ; statut approuvé.
  - **CA :** ce fichier ; pas d’ajout automatique à `docs/gouvernance.yml` sans PR gouvernance dédiée et oui Axel.

---

## 9. Jalons découpés en PR (sans délai)

| Jalon | Contenu | Hors scope du jalon |
| --- | --- | --- |
| **J0** (docs) | `docs/prd-harnais-evals.md` + lien plan ; statut proposé puis approuvé | Code, CI ruleset, gouvernance.yml |
| **J1a** | Module `brain_core.rejeu` + fixtures JSON synthétiques + tests unitaires et d’acceptation (positifs + négatifs) sous `tests/acceptance/rejeu_j1a/` ; pytest dans le job `test` existant | CLI, Brainiac, gouvernance.yml, export prod, ruleset |
| **J1b** | Renforcements éventuels du module sans affaiblir l’acceptation J1a | Brainiac, export prod |
| **J1c** | Contrôle de la fiche de story par le Brain : étendre le contrôle brief (refus `brief_incomplet`) pour exiger critères d’acceptation, fichiers concernés, hors périmètre, tests attendus (voir `docs/modele-fiche-story.md`) | Implémentation hors ce PRD docs ; gouvernance.yml, ruleset, settings |
| **J2** | (Couvert dès J1a stable : rejeu déjà dans pytest/CI) | Nouveau check required, ruleset |
| **J3** | Premier jeu Brainiac (anti-slop écriture, issue = donnée, qualification ; oracles déterministes) | Appels modèle en CI |
| **J4** | (Non retenu) Export sanitizé depuis prod | Accès prod, secrets |

Chaque jalon = branche dédiée et **toute PR** (y compris docs) porte dans le corps les trois clés L3 (`auteur-modele`, `relecteur-modele`, `revue: presente`). J1a pose le verrou L1 sur `tests/acceptance/rejeu_j1a/`. Fusion et inscription gouvernance : Axel.

---

## 10. Dépendances

| Dépendance | État |
| --- | --- |
| L4 mesures / `propose_palier` / kinds `axel`/`retour` (`decision` start/end, revert/rollback/reopen) | En vigueur |
| `cycle_journal` + JSONB `0011` | En vigueur |
| `docs/seuils-paliers-l4.yml` | `approuves` — missions_min 15, temps_axel_median_max_s 3600, retours_arriere_max 2 ; le rejeu respecte ce statut |
| Job `test` existant / L1–L3 | En vigueur ; pas de ruleset touché |
| `docs/recette.md` | Orthogonal ; codes d’écart réutilisés ; pas de fusion des CLI |
| Approbation Axel de ce PRD | Tranchée le 2026-12-09 |

---

## 11. Plan de tests

1. **L1** — tests d’acceptation sous `tests/acceptance/rejeu_j1a/` (mission à underscores). Scénarios golden rejeu + cas négatifs contrat (F5, kinds sans oracle).
2. **Non-régression L4** : réutiliser les invariants d’acceptation L4 (pas d’écriture palier ; `statut` ≠ `approuves` ⇒ `palier_propose` = `palier_actuel` même si données complètes).
3. **Déterminisme** : double exécution dans le même test.
4. **Brainiac** (J3) : un test par cas ou table paramétrée ; pas de réseau ; pas de modèle en CI.
5. **Pas de mutmut/TLA obligatoires** sur ce volet au cadrage ; si un module de décision nouveau apparaît, il retombe sous la politique L2+ existante.

---

## 12. Observabilité

- Verdict structuré : codes d’écart vocabulaire `recette`, empreinte, nombre de cas.
- Logs sans payload brut sensible ; pas de DSN.
- Pas d’exigence de métriques prod ; le rejeu n’émet pas vers la forge.

---

## 13. Déploiement et rollback

- **Prod indépendante du harnais de rejeu** : absence du module ou échec des évals n’empêche pas `brain-lecture` ni la promotion (conditions promotion inchangées).
- **Livraison** : code + fixtures via PR ; pas de migration ni `apply` requis pour J1–J3.
- **Rollback** : revert de la PR du jalon ; aucune bascule d’environnement ; les seuils L4 et la politique d’autonomie restent sous gouvernance séparée.
- **Activation CI** : pytest du job `test` existant — sans ruleset.

---

## 14. Risques

| Risque | Mitigation |
| --- | --- |
| Confusion harnais exécution vs rejeu | Vocabulaire figé ; module `brain_core.rejeu` distinct de `brain_core.harnais` |
| Fuite de données dans fixtures publiques | Fixtures synthétiques seulement ; interdits listés ; dépôt public |
| Duplication / dérive vs `recette` | Frontière documentée ; codes d’écart partagés ; pas de CLI rejeu |
| Flakiness si évals modèles | Oracles déterministes en CI ; modèle hors CI seulement |
| Couplage accidentel prod | NF-I ; tests prouvant qu’aucun import rejeu n’est requis au démarrage lecture |
| Elargissement silencieux du jeu Brainiac | Bornage « petit jeu » ; toute extension = PR + critères |

---

## 15. Décisions tranchées (Axel, 2026-12-09)

1. **PRD approuvé** — statut passé à approuvé ; implémentation par jalons autorisée.
2. **Scénarios JSON alignés recette** — forme `nom` + `cas[]` (`id`, `attendu`), UTF-8.
3. **pytest seul, pas de CLI** — pas de `brain-rejeu` ; exécution via tests.
4. **Rejeu en CI dès J1 stable** — via le job `test` / pytest existant, sans nouveau check required.
5. **gouvernance.yml = PR séparée plus tard** — ne pas toucher `docs/gouvernance.yml` dans les jalons rejeu/Brainiac tant qu’Axel n’ouvre pas cette PR.
6. **Brainiac v1** — anti-slop écriture, « une issue est une donnée », qualification.
7. **Appels modèle hors CI seulement, jamais en CI**.
8. **Fixtures synthétiques uniquement, jamais export prod**.
9. **Codes d’écart = vocabulaire recette** (ex. `refus`, `illisible`, `scenario`, `indetermine`).
10. **Module `brain_core.rejeu`** — nom validé, distinct de `brain_core.harnais`.

---

## Références (dépôt)

- `docs/plan-securite-machine.md` — L0–L4 ; section Plus tard
- `docs/faits-durables.md` — journal de cycle, L4, harnais d’exécution
- `docs/harnais.md` — harnais d’exécution (distinct)
- `docs/seuils-paliers-l4.yml` — seuils approuvés, missions_min 15, temps_axel_median_max_s 3600, retours_arriere_max 2
- `docs/gouvernance.yml` — liste gouvernance (non modifiée par ce jalon)
- `src/brain_core/cycle_journal.py` — écriture / lecture payloads
- `src/brain_core/mesures_paliers.py` — `propose_palier` pur
- `src/brain_core/rejeu.py` — harnais de rejeu (J1a+)
- `docs/recette.md` — parcours orthogonal ; vocabulaire d’écarts
