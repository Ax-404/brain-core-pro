# Fiche story — S5 (CI verte sur la tête exacte)

**Statut :** en vigueur à la fusion de cette PR.

## 1. Jalon et PRD

- **Jalon :** S5
- **PRD / plan :** `docs/plan-securite-machine.md` — section S5 (jalons gouvernance S1–S6)
- **Extraits utiles** (cités, pas tout) :
  - S5 : la preuve de vert CI cite le SHA exact de la tête livrée (pas seulement la branche).
  - Cas déterministes de comparaison SHA ; pas d’appel forge obligatoire dans l’oracle unitaire.
  - S1–S6 = PR gouvernance chacune ; fusion Axel seule.

## 2. Objectif du lot

Contrôle machine `brain_core.ci_tete` qui n’accepte une preuve CI que si le SHA déclaré désigne la tête livrée et que le job `test` est un succès.

## 3. Critères d’acceptation (vérifiables)

**Nominaux**

- [x] Preuve : job `test` success pour le SHA court et long de la tête.
- [x] Rejeu : le SHA déclaré résout exactement la tête livrée.

**Négatifs**

- [x] Succès CI sur un ancêtre ou une autre branche présenté comme preuve de la tête → refus.
- [x] SHA tronqué ambigu ou inventé → refus.
- [x] Check manquant, en failure ou en pending → refus.

## 4. Fichiers / modules

- Chemins : `src/brain_core/ci_tete.py`, `tests/test_ci_tete.py`, `docs/fiche-story-s5.md`, `docs/faits-durables.md`.
- Acceptation : `tests/acceptance/s5_ci_tete_exacte/` (écrit avant le code, fil distinct — L1 ; ne pas retoucher).
- Pas de script CI ni de branchement `ci.yml` dans ce lot (oracle pur).

## 5. Hors périmètre

- Nouveau check required, ruleset, settings, nouveau workflow obligatoire.
- Appel réseau forge dans l’oracle.
- Mutation de `tests/acceptance/s5_ci_tete_exacte/` après le commit d’acceptation.
- S2–S4, S6, J3.

## 6. Zones interdites (gouvernance)

Ne pas toucher sans PR gouvernance séparée et oui Axel :

- `docs/gouvernance.yml` (liste unique)
- `scripts/ci/`, `.github/workflows/`
- ruleset, settings dépôt
- tout chemin listé dans `docs/gouvernance.yml`

## 7. Tests attendus

- **Unitaires :** `tests/test_ci_tete.py`
- **Acceptation :** `tests/acceptance/s5_ci_tete_exacte/`
- **CI :** aucun appel modèle ; oracles déterministes seulement

## 8. Preuves

- Commits (SHA courts) : à compléter à l’ouverture de PR
- Commandes locales : `pytest tests/acceptance/s5_ci_tete_exacte tests/test_ci_tete.py`
- CI job `test` : à la fusion

## 9. Clés L3 — corps de la PR

```text
auteur-modele: <jeton>
relecteur-modele: <jeton>
revue: presente
```
