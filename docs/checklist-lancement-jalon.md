# Checklist — lancement d’un jalon

Cocher avant de lancer le travail (code ou acceptation). Une case non cochée = pas de go.

- [ ] **Jalon dans un plan approuvé** — id du jalon présent dans le plan / PRD validé par Axel
- [ ] **PRD approuvé** — statut approuvé ; pas de lot code sur un PRD seulement « proposé »
- [ ] **Décisions tranchées respectées** — aucune option ouverte du PRD laissée floue pour ce lot
- [ ] **Dépendances des jalons précédents fusionnées** — branches / PR amont sur `main`
- [ ] **Critères d’acceptation présents** — nominaux + négatifs, vérifiables (voir `docs/modele-fiche-story.md`)
- [ ] **Chemin d’acceptation L1 nouveau** — `tests/acceptance/<mission>/` absent de la base ; jamais d’ajout sous une mission déjà présente sur `main`
- [ ] **Zone gouvernance + fichiers verrouillés** — hors périmètre explicite ; pas de touch à `docs/gouvernance.yml`, ruleset, settings
- [ ] **Données de test synthétiques** — fixtures sans export prod, sans secret, sans PII
- [ ] **Risques / rollback** — revert de PR suffisant ; pas de bascule d’environnement requise pour ce lot
- [ ] **Fiche story rédigée** — conforme à `docs/modele-fiche-story.md`, y compris clés L3 pour la PR
- [ ] **Statut « livré » / « en vigueur »** — seulement après fusion Axel ; jamais à l’initiative du codeur
