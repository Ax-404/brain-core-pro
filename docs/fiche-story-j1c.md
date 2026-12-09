# Fiche story — J1c (contrôle fiche story par le Brain)

**Statut :** en vigueur à la fusion de cette PR.

## 1. Jalon et PRD

- **Jalon :** J1c
- **PRD / plan :** `docs/plan-securite-machine.md` — section « Jalon code (après J1b) — contrôle fiche story par le Brain (J1c) »
- **Extraits utiles** (cités, pas tout) :
  - Étendre le contrôle brief existant (refus `brief_incomplet`) pour exiger aussi critères d’acceptation, fichiers concernés, hors périmètre, tests attendus.
  - Aucun changement de `docs/gouvernance.yml`, ruleset ou settings dans ce jalon.

## 2. Objectif du lot

Exiger les quatre champs de fiche story non vides dans le contrôle brief, via `controler_fiche` / `ControleFiche` dans `brain_core.harnais.brief`, sans toucher `garde.py`.

## 3. Critères d’acceptation (vérifiables)

**Nominaux**

- [ ] Un brief avec les sept champs non vides passe `controler_fiche` ; `read_brief` renvoie le triplet ; le garde peut lancer sous réserve des règles déjà en vigueur.
- [ ] Titres avec apostrophe / guillemets typographiques (U+2018/U+2019/U+201C/U+201D) reconnus après normalisation.
- [ ] Rejeu déterministe (deux appels, même triplet).

**Négatifs**

- [ ] Champ absent, vide ou espaces → `brief_incomplet` avec le champ manquant nommé.
- [ ] Fiche absente → `fiche_absente` ; illisible / UTF-8 invalide → `fiche_illisible` ; pas d’exception.
- [ ] Titre hors normalisation (guillemets « ») → refus `brief_incomplet`.

## 4. Fichiers / modules

- Chemins touchés : `src/brain_core/harnais/brief.py`, `tests/test_brief.py`, tests unitaires qui fournissent un brief complet au garde, `docs/fiche-story-j1c.md`.
- Chemins d’acceptation : `tests/acceptance/j1c_fiche_story/` (écrits avant le code, fil Acceptation distinct — L1).

## 5. Hors périmètre

- Brainiac, CLI, export prod.
- `docs/gouvernance.yml`, ruleset, settings dépôt, workflows CI.
- Mutation de `tests/acceptance/*` déjà présents sur main ; mutation de `j1c_fiche_story/` après le commit d’acceptation.
- Édition de `src/brain_core/garde.py` (liste de gouvernance).

## 6. Zones interdites (gouvernance)

Ne pas toucher sans PR gouvernance séparée et oui Axel :

- `docs/gouvernance.yml` (liste unique)
- ruleset, settings dépôt
- tout chemin listé dans `docs/gouvernance.yml` (dont `src/brain_core/garde.py`)

`src/brain_core/harnais/brief.py` n’est pas dans la liste.

## 7. Tests attendus

- **Unitaires :** `tests/test_brief.py` (`controler_fiche`, normalisation, chemins).
- **Acceptation :** `tests/acceptance/j1c_fiche_story/` (fil Acceptation, commit séparé).
- **CI :** aucun appel réseau ni modèle ; oracles déterministes ; job `test` existant.

## 8. Preuves

- Commits (SHA courts) : `7a15b8f` (acceptation L1) ; `ae7a883` (contrôle brief + fiche) ; merge `main` `#77`
- Commandes locales : `pytest tests/test_brief.py tests/acceptance/j1c_fiche_story` ; suite `tests/` verte
- CI job `test` : voir tête de branche après push

## 9. Clés L3 — corps de la PR

```text
auteur-modele: <jeton>
relecteur-modele: <jeton>
revue: presente
```
