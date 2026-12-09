# Fiche story — S6 (preuve revue L3 liée au SHA de tête)

**Statut :** en vigueur à la fusion de cette PR.

## 1. Jalon et PRD

- **Jalon :** S6
- **PRD / plan :** `docs/plan-securite-machine.md` — section S6 (jalons gouvernance S1–S6)
- **Extraits utiles** (cités, pas tout) :
  - S6 : preuve de revue L3 liée au SHA de tête exact (comme S5).
  - NFKC des clés ; refus des clés répétées divergentes ; `pull_request` y compris `edited`.
  - S1–S6 = PR gouvernance chacune ; fusion Axel seule.

## 2. Objectif du lot

Aligner L3 : déclaration (`auteur-modele` / `relecteur-modele` / `revue: presente`) et preuve CI liées au SHA de tête exact, avec NFKC et refus des clés divergentes.

## 3. Critères d’acceptation (vérifiables)

**Nominaux**

- [x] Corps PR avec clés L3 valides (NFKC) → `scripts/ci/revue_croisee.py` OK sur le job de la tête.
- [x] Preuve lot CI L3 + SHA court/long = HEAD.
- [x] Événement `edited` relance L3 sur le corps à jour.
- [x] Formes Unicode NFKC = mêmes clés.

**Négatifs**

- [x] Même modèle, champ manquant, jeton falsifié, `revue` absente → refus.
- [x] Preuve L3 d’un ancêtre/autre SHA pour la tête → refus.
- [x] Clé L3 répétée avec valeurs divergentes → refus.
- [x] Hors `pull_request` sans corps → sortie calme.

## 4. Fichiers / modules

- Chemins : `src/brain_core/revue_croisee.py`, `scripts/ci/revue_croisee.py`, `.github/workflows/ci.yml` (`edited` + tête), `docs/fiche-story-s6.md`, `docs/faits-durables.md`.
- Acceptation : `tests/acceptance/s6_revue_l3_sha/` (écrit avant le code, fil distinct — L1 ; ne pas retoucher).
- Ne pas toucher `tests/acceptance/l3-revue-croisee/`.

## 5. Hors périmètre

- Nouveau check required, ruleset, settings, nouveau workflow obligatoire.
- Appel réseau forge ou modèle dans l’oracle / la CI.
- Mutation de `tests/acceptance/s6_revue_l3_sha/` après le commit d’acceptation.
- Ouverture ou fusion de PR.

## 6. Zones interdites (gouvernance)

Ne pas toucher sans PR gouvernance séparée et oui Axel :

- `docs/gouvernance.yml` (liste unique)
- ruleset, settings dépôt
- tout chemin listé dans `docs/gouvernance.yml` hors le lot signalé (`scripts/ci/`, `.github/workflows/`)

## 7. Tests attendus

- **Unitaires :** `tests/test_revue_croisee.py`
- **Acceptation :** `tests/acceptance/s6_revue_l3_sha/`
- **CI :** aucun appel modèle ; oracles déterministes seulement

## 8. Preuves

- Commits (SHA courts) : à compléter à l’ouverture de PR
- Commandes locales : `pytest tests/acceptance/s6_revue_l3_sha tests/test_revue_croisee.py`
- CI job `test` : à la fusion

## 9. Clés L3 — corps de la PR

```text
auteur-modele: <jeton>
relecteur-modele: <jeton>
revue: presente
```
