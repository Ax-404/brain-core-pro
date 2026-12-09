# Modèle — fiche story (lot / jalon)

Remplir une fiche par lot. Garder court. Citer le PRD, ne pas le recopier.

## 1. Jalon et PRD

- **Jalon :** `<id>` (ex. J1a)
- **PRD :** `docs/<prd>.md` — lien et statut (approuvé / proposé)
- **Extraits PRD utiles** (cités, pas tout) :
  - …
  - …

## 2. Objectif du lot

Une ou deux phrases. Ce que ce lot livre, rien d’autre.

## 3. Critères d’acceptation (vérifiables)

**Nominaux**

- [ ] …
- [ ] …

**Négatifs**

- [ ] …
- [ ] …

## 4. Fichiers / modules

- Chemins ou paquets touchés : …
- Chemins d’acceptation : `tests/acceptance/<mission>/`

## 5. Hors périmètre

- …
- …

## 6. Zones interdites (gouvernance)

Ne pas toucher sans PR gouvernance séparée et oui Axel :

- `docs/gouvernance.yml` (liste unique)
- ruleset, settings dépôt
- tout chemin listé dans `docs/gouvernance.yml`

## 7. Tests attendus

- **Unitaires :** …
- **Acceptation :** `tests/acceptance/<mission>/` (écrits avant le code, agent distinct du codeur — L1)
- **CI :** aucun appel modèle ; oracles déterministes seulement

## 8. Preuves

- Commits (SHA courts) : …
- Commandes locales : …
- CI job `test` : vert / échec + motif

## 9. Clés L3 — corps de la PR

Toute PR (y compris docs-only) porte ces trois lignes machine-lisibles :

```text
auteur-modele: <jeton>
relecteur-modele: <jeton>
revue: presente
```

Même modèle, champ manquant ou falsifié, revue absente → refus CI (`scripts/ci/revue_croisee.py`).
