# Fiche story — G1 (éligibilité fusion gouvernance)

**Statut :** codé — en vigueur à la fusion Axel.

## 1. Jalon et PRD

- **Jalon :** G1
- **PRD / plan :** `docs/plan-securite-machine.md` — jalons gouvernance S1–S6, réutilisés ici
- **Extraits utiles** (cités, pas tout) :
  - S5 : la preuve de vert CI cite le SHA exact de la tête livrée.
  - S6 : la preuve de revue L3 est liée au même SHA.
  - S1 : un diff qui introduit une fuite d'infrastructure est refusé, sans réafficher la valeur.
  - S1–S6 = PR gouvernance chacune ; fusion Axel seule.

## 2. Objectif du lot

Oracle déterministe `brain_core.eligibilite_gouvernance` : une PR qui touche la gouvernance, hors méta-gouvernance, est éligible au statut `brain-pro-ci/fusion-eligible` seulement si le palier actif est A2 ou A3 et si les critères 1 à 9 passent. L'oracle ne fusionne pas et ne pose pas le statut.

## 3. Critères d'acceptation (vérifiables)

**Nominaux**

- [x] Fiche approuvée sur main, liste de fichiers exacte non vide, diff inclus dans cette liste.
- [x] Gouvernance hors exclusion (`docs/politique.md`, `src/brain_core/garde.py`, `src/brain_core/forge/author.py`).
- [x] Palier A2 ou A3, CI S5 verte sur la tête, revue S6 PRÊT, retard 0, diff S1 sans fuite, `git-ci/verdict` success sur la tête.

**Négatifs**

- [x] Critère manquant ou forme invalide : refus au premier motif stable, puis arrêt.
- [x] Méta-gouvernance (prédicat explicite, y compris si l'entrée manque encore dans `docs/gouvernance.yml`) : `meta_gouvernance`.
- [x] Chemin hors gouvernance, palier autre que A2/A3, S5/S6/S1 en échec, verdict autre : refus. `fusionne` reste faux.

## 4. Fichiers / modules

- Chemins : `src/brain_core/eligibilite_gouvernance.py`, `tests/test_eligibilite_gouvernance.py`, `docs/fiche-story-g1.md`, `docs/faits-durables.md`.
- Acceptation : `tests/acceptance/g1_fusion_gouvernance/` (écrit avant le code, fil distinct — L1 ; ne pas retoucher).
- Pas de `ci.yml`, ruleset ni settings dans ce lot.

## 5. Hors périmètre

- Fusion réelle, ruleset, settings, workflow, check required, Auto-review.
- Ouverture de pull request.
- Affaiblissement de S1, S5 ou S6.

## 6. Zones interdites (gouvernance)

Ne pas toucher sans PR gouvernance séparée et oui Axel :

- `docs/gouvernance.yml` (liste unique)
- ruleset, settings dépôt
- tout chemin listé dans `docs/gouvernance.yml` hors la ligne ajoutée à `docs/faits-durables.md`

## 7. Tests attendus

- **Unitaires :** `tests/test_eligibilite_gouvernance.py`
- **Acceptation :** `tests/acceptance/g1_fusion_gouvernance/`
- **CI :** aucun appel modèle ; oracle déterministe seulement

## 8. Preuves

- Commits (SHA courts) : à compléter à l'ouverture de PR
- Commandes locales : `pytest tests/acceptance/g1_fusion_gouvernance tests/test_eligibilite_gouvernance.py`
- CI job `test` : à la fusion

## 9. Clés L3 — corps de la PR

```text
auteur-modele: <jeton>
relecteur-modele: <jeton>
revue: presente
```
