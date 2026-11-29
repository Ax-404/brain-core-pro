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
