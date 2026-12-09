# Fiche story — J1b (renforcements rejeu)

**Statut :** APPROUVÉE (2026-12-09). Go code accordé.

## 1. Jalon et PRD

- **Jalon :** J1b
- **PRD :** `docs/prd-harnais-evals.md` — approuvé (2026-12-09)
- **Extraits PRD utiles** (cités, pas tout) :
  - J1b : « Renforcements éventuels du module sans affaiblir l’acceptation J1a » ; hors scope : Brainiac, export prod.
  - F5 : kinds `status` / `environment` / `event` sans oracle → écart `illisible` ; champ interdit ou `ts` non UTC → `refus`.
  - NF-C / décision 8 : fixtures synthétiques uniquement ; jamais d’export prod.
  - Décision 3 : pytest seul, pas de CLI.

## 2. Objectif du lot

Compléter l’acceptation J1a là où le module couvre déjà le contrat mais les fixtures manquent : kind `event` → `illisible`, contrats négatifs `retour` / `halt_cause`, sans élargir le périmètre ni toucher Brainiac.

## 3. Critères d’acceptation (vérifiables)

**Nominaux**

- [x] Fixture + scénario : payload `kind: event` → écart `illisible` (symétrique `status` / `environment` déjà en J1a).
- [x] Fixture + scénario : payload `kind: retour` valide (`decision` ∈ {`revert`,`rollback`,`reopen`}, refs mesures OK) → pas d’écart contrat ; le cas d’observation attendu est stable et déterministe (double exécution).
- [x] Les tests d’acceptation J1a sous `tests/acceptance/rejeu_j1a/` restent verts sans modification qui les affaiblit (verrou L1).
- [x] Aucun appel réseau ni modèle dans les tests ajoutés ; oracles déterministes seulement.

**Négatifs**

- [x] `retour` avec `decision` hors ensemble → `refus`.
- [x] `retour` avec `sha` présent mais longueur ≠ 40 → `refus`.
- [x] `summary` avec `halt_cause` présent mais hors motif code → `refus`.
- [x] Aucune fixture ajoutée ne contient marqueur secret / DSN / URL / jeton (même contrôle que J1a `test_fixtures_sans_secret`).

## 4. Fichiers / modules

- Chemins ou paquets touchés : `src/brain_core/rejeu.py` (seulement si un trou de contrat apparaît ; sinon fixtures/tests seuls), `tests/test_rejeu.py`, `tests/acceptance/rejeu_j1a/` (ajouts sous `fixtures/` et `scenarios/` + cas d’acceptation).
- Chemins d’acceptation : `tests/acceptance/rejeu_j1a/` (même mission ; pas de nouveau chemin mission).

## 5. Hors périmètre

- Brainiac (J3), CLI `brain-rejeu`, export prod, oracles pour `status`/`environment`/`event` au-delà de `illisible`.
- J1c (contrôle fiche story par le Brain) — lot distinct après J1b.
- `docs/gouvernance.yml`, ruleset, settings dépôt.
- Mutation des tests d’acceptation J1a existants (ajout seulement).

## 6. Zones interdites (gouvernance)

Ne pas toucher sans PR gouvernance séparée et oui Axel :

- `docs/gouvernance.yml` (liste unique)
- ruleset, settings dépôt
- tout chemin listé dans `docs/gouvernance.yml`

## 7. Tests attendus

- **Unitaires :** cas `event` / `retour` / `halt_cause` dans `tests/test_rejeu.py` si logique touchée.
- **Acceptation :** ajouts sous `tests/acceptance/rejeu_j1a/` (écrits avant le code si code nouveau, agent distinct du codeur — L1).
- **CI :** aucun appel modèle ; oracles déterministes seulement ; job `test` existant.

## 8. Preuves

- Commits (SHA courts) : `0a1aef6` (acceptation + docs) ; tête après preuves : à confirmer au push
- Commandes locales : `pytest tests/acceptance/rejeu_j1a tests/test_rejeu.py` — 22 passed
- Contrôles locaux (base `77f01b2`) : ruff / mypy / bandit / anti-slop / pytest verts ; verrou L1 **échoue** sur les ajouts sous `tests/acceptance/rejeu_j1a/` (mission déjà déclarée sur `main`) — attendu, à trancher par Axel (exception gouvernance ou fusion)
- CI job `test` : après push, tête exacte ; verrou L1 non vert tant qu’Axel n’a pas tranché

## 9. Clés L3 — corps de la PR

```text
auteur-modele: <jeton>
relecteur-modele: <jeton>
revue: presente
```
