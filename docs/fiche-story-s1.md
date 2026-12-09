# Fiche story — S1 (fuites host / IP / tailnet / machines)

**Statut :** en vigueur à la fusion de cette PR.

## 1. Jalon et PRD

- **Jalon :** S1
- **PRD / plan :** `docs/plan-securite-machine.md` — section S1 (jalons gouvernance S1–S6)
- **Extraits utiles** (cités, pas tout) :
  - S1 : détecter et refuser l’introduction dans un diff de fuites d’infrastructure (hôte, IP, tailnet, machine), en plus des secrets.
  - Dépôt public : aucune valeur réelle dans les fixtures.
  - S1–S6 = PR gouvernance chacune ; fusion Axel seule.

## 2. Objectif du lot

Contrôle machine `brain_core.fuites_infra` refusant tout diff qui introduit une fuite d’infrastructure, en complément de `scripts/ci/scan_secrets.py` (intact).

## 3. Critères d’acceptation (vérifiables)

**Nominaux**

- [x] Motif host / IP / tailnet / machine → échec avec motif stable **sans réafficher la valeur**.
- [x] Sans ces motifs → le contrôle passe.

**Négatifs**

- [x] Placeholders exclus (`owner/repo`, `example.invalid`, plages doc IPv4/IPv6) + tests.
- [x] Entrée illisible / non UTF-8 : fail-closed par section (`errors="replace"`), sans aveugler les autres fichiers.
- [x] Aucune écriture hors rapport ; pas de réseau ; pas de fuite de valeur dans logs / `rendre` / `str` / `repr`.

## 4. Fichiers / modules

- Chemins : `src/brain_core/fuites_infra.py`, `scripts/ci/fuites_infra.py` (entrée CI), `tests/test_fuites_infra.py`, `tests/test_fuites_infra_ci.py`, `docs/fiche-story-s1.md`, `docs/plan-securite-machine.md`, `docs/faits-durables.md` ; étape job `test` dans `.github/workflows/ci.yml` (commit gouvernance séparé).
- Acceptation : `tests/acceptance/s1_fuites_infra/` (écrit avant le code, fil distinct — L1 ; ne pas retoucher).

## 5. Hors périmètre

- Ruleset, settings, nouveau check obligatoire.
- S2–S6, J3, inventaire d’infra réelle.
- `scripts/ci/`, `docs/gouvernance.yml`, `scripts/ci/scan_secrets.py`.
- Mutation de `tests/acceptance/s1_fuites_infra/` après le commit d’acceptation.

## 6. Zones interdites (gouvernance)

Ne pas toucher sans PR gouvernance séparée et oui Axel :

- `docs/gouvernance.yml` (liste unique)
- `scripts/ci/`, `.github/workflows/`
- ruleset, settings dépôt
- tout chemin listé dans `docs/gouvernance.yml`

## 7. Tests attendus

- **Unitaires :** `tests/test_fuites_infra.py`
- **Acceptation :** `tests/acceptance/s1_fuites_infra/`
- **CI :** job `test` existant — étape `python scripts/ci/fuites_infra.py` (même base `DIFF_CONTROL_BASE` que `diff_control`) ; aucun appel modèle

## 8. Preuves

- Commits (SHA courts) : à compléter à l’ouverture de PR
- Commandes locales : `pytest tests/acceptance/s1_fuites_infra tests/test_fuites_infra.py`
- CI job `test` : à la fusion

## 9. Clés L3 — corps de la PR

```text
auteur-modele: <jeton>
relecteur-modele: <jeton>
revue: presente
```
