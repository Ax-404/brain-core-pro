# Persistance PostgreSQL (`brain_core.persistence`)

Ce document décrit la couche de persistance PostgreSQL dédiée de `brain-core-pro`.
Aucune donnée n'est importée et aucune base partagée n'est décrite : le schéma est neuf, autonome et réversible.

## 1. Configuration de connexion (`brain_core.persistence.connection`)

La chaîne de connexion est lue à la demande depuis la variable d'environnement `BRAIN_CORE_DATABASE_URL` via `DatabaseConfig.from_env()`.

Exemple de configuration fictive :

```text
BRAIN_CORE_DATABASE_URL=postgresql://utilisateur@db.example.invalid:5432/brain_core
```

- Aucun secret, mot de passe ou hôte réel ne doit apparaître dans le dépôt.
- `DatabaseConfig.__repr__()` et `redact_dsn()` masquent systématiquement tout identifiant éventuel.
- Aucun appel réseau n'est effectué à l'importation du paquet ; le pilote PostgreSQL (`psycopg` ou `psycopg2`) n'est résolu qu'au moment d'appeler `open_connection()`.

## 2. Migrations réversibles (`brain_core.persistence.migrations`)

Les migrations SQL vivent dans `src/brain_core/persistence/sql/` (empaquetées dans le wheel et chargées via `importlib.resources`) avec une numérotation neuve commençant à `0001`.
Chaque version comprend obligatoirement une paire `NNNN_nom.up.sql` et `NNNN_nom.down.sql` :

- `0001_initial_schema` : tables `tracked_issues` et `tracked_pull_requests` (issues et pull requests séparées, contrainte `head_branch <> base_branch`, correspondance optionnelle `sync_issue_number`).
- `0002_execution_and_closure` : tables `execution_runs`, `verification_evidences` et `closure_proofs` (contrainte `branch <> base_branch` et `closes_automatically = FALSE`).

`MigrationRunner` suit les versions appliquées et leur empreinte SHA-256 dans la table `schema_migrations`, vérifie l'intégrité des empreintes avant toute opération, et permet :

- `upgrade()` ou `upgrade(target_version="0001")` ;
- `downgrade(steps=1)` ou `downgrade(target_version="0000")` pour revenir proprement à un schéma vide.

## 3. Dépôt paramétré (`brain_core.persistence.repository`)

`PostgresRepository` s'appuie sur `ConnectionProtocol` (sous-ensemble DB-API 2.0) et n'exécute que des requêtes SQL paramétrées (`%s`) dans des transactions explicites :

- gestion idempotente des issues (`upsert_issue`, `get_issue`, `find_issues_by_sync_number`, `list_issues`) ;
- gestion idempotente des pull requests (`upsert_pull_request`, `get_pull_request`) ;
- enregistrement atomique des exécutions et de leurs vérifications (`record_execution_run`, `list_execution_runs`, `list_verification_evidences`) ;
- enregistrement des preuves de clôture (`record_closure_proof`, `list_closure_proofs`) sans jamais modifier l'état d'ouverture d'une issue.

## 4. Tests sans réseau réel

- Les tests unitaires hors réseau valident la configuration, le masquage de DSN, le chargeur de migrations, l'exécuteur de migrations, les modèles et les requêtes paramétrées du dépôt sans contacter de serveur.
- Si les binaires PostgreSQL locaux (`initdb`, `pg_ctl`) sont présents sur la machine, la suite exécute également un test d'intégration sur une instance temporaire locale limitée à un socket Unix (`-h ""`, aucun port TCP ouvert).

## 5. Schéma

Les scripts de montée créent des tables vides. Ils n'insèrent aucune ligne métier. La base décrite est celle de cette instance : aucune autre base n'est nommée, aucune ligne n'est importée, et rien dans le schéma ne désigne une base partagée. `BRAIN_CORE_DATABASE_URL` reste lue depuis l'environnement au moment de la connexion.

`schema_migrations` est créée par `MigrationRunner.ensure_tracking_table`. Elle porte `version` (clé), `name`, `checksum` et `applied_at`. Avant une montée ou une descente, les empreintes déjà enregistrées sont revérifiées contre le texte des scripts.

`tracked_issues` suit une issue par forge, dépôt et numéro, avec unicité sur ce triplet. La forge est `github` ou `gitea`. Le numéro est strictement positif. `sync_issue_number` est nul ou strictement positif. L'état est `open` ou `closed`. `labels` est un tableau JSON. `is_pull_request` part faux. Le titre, le corps et l'auteur sont présents ; l'auteur n'est pas vide.

`tracked_pull_requests` est une table distincte, unicité sur la forge, le dépôt et le numéro. L'état est `open`, `closed` ou `merged`. `head_branch` et `base_branch` sont non vides et distinctes. `head_sha`, s'il est présent, est quarante chiffres hexadécimaux. Le lien vers l'issue est facultatif et, s'il est retiré, devient nul.

`execution_runs` rattache une exécution à une issue. L'adaptateur, les deux branches et le résumé sont non vides. Les branches sont distinctes. L'état reprend `noop`, `succeeded`, `failed` et `skipped`. `executed` part faux. Le lien vers une pull request est facultatif.

`verification_evidences` rattache un contrôle à une exécution. Le nom et le résumé sont non vides. Le résultat est `passed`, `failed`, `pending` ou `skipped`.

`closure_proofs` rattache une preuve à une issue. Le résumé est non vide. `commit_sha`, s'il est présent, a la même forme que `head_sha`. `valid` part faux. `reasons` est un tableau JSON.

La descente retire les tables dans l'ordre inverse. `0002` supprime `closure_proofs`, `verification_evidences` puis `execution_runs`. `0001` supprime `tracked_pull_requests` puis `tracked_issues`. `downgrade()` sans argument annule la dernière version appliquée. `downgrade(target_version="0000")` revient à un schéma vide et retire les lignes correspondantes de `schema_migrations`. Une cible plus haute que la version courante est refusée. `steps` et `target_version` ne sont pas acceptés ensemble.

## 6. Fermeture

Aucune fermeture n'est automatique. `closure_proofs.closes_automatically` vaut `FALSE` par défaut, et une contrainte refuse toute autre valeur. `record_closure_proof` insère cette colonne à `FALSE`. Une ligne lue avec une autre valeur est une erreur. L'enregistrement ne modifie pas `tracked_issues.state`.

`evaluate_closure_proof` peut juger une preuve valide lorsqu'elle a un résumé et que chaque vérification est passée. `closes_automatically` reste faux. La décision ne ferme pas l'issue.
