# Promotion

Ce document décrit le passage de staging à la production. Il ne déploie rien. Les décisions déjà rendues par `evaluate_deploy_gate` et `evaluate_production` restent dans `docs/deploiement.md`. `deploys` reste faux. Le tick d'orchestration n'exécute aucune de ces étapes.

## 1. Prérequis

Les constats suivants portent sur le même commit de `main`. Un seul manquant arrête le passage.

Le job `test` de l'intégration continue est vert sur le push de ce commit. Ce résultat est la référence avant promotion. Une absence de passage, un échec, ou un commit de `main` plus récent sans ce résultat arrête le passage.

Le statut `brain-pro-ci/verification` est réussi sur cette tête. Un statut manquant, en attente ou en échec arrête le passage. Publier ce statut ne déploie pas, et fusionner ne déploie pas.

Le journal de cycle en base, table `cycle_journal`, montre un cycle complet après ce commit. Le cycle se termine par une ligne `kind` `summary`. Il n'est pas arrêté : `halt_cause` est absent. Une cause `read_error` ou `stop_issue` arrête le passage. L'étiquette `brain/stop` arrête aussi. Les lignes ne portent ni titre, ni corps, ni jeton, ni adresse, ni hôte.

Les migrations appliquées sont exactement les paires de `src/brain_core/persistence/sql/`. Chaque version a un script `.up.sql` et un script `.down.sql`, sans trou à partir de `0001` :

- `0001_initial_schema`
- `0002_execution_and_closure`
- `0003_mission_loop`
- `0004_launch_request`
- `0005_routing_trace`
- `0006_loop_runtime`
- `0007_launch_guard`
- `0008_poll_cursor`
- `0009_project_environment`
- `0010_correction_ceiling`
- `0011_cycle_journal`

Ces constats sont aussi des codes : `ci_green`, `verification_ok`, `cycle_summary`, `migrations_listed` et `recette_ok`. `brain-lecture promouvoir` les vérifie sur le SHA du code installé avant d'appeler `apply`.

`recette_ok` est le statut `brain-pro-ci/recette` à `success` sur le même SHA que les autres constats. Un statut manquant, en attente, en échec, ou posé sur un autre SHA, arrête le passage. Publier ce statut ne déploie pas. La première production attend L4. Ce code reste exigé.

`schema_migrations` porte ces versions et l'empreinte du script de montée. Une version absente, un trou, une paire incomplète ou une empreinte différente arrête le passage. Le nom de la variable de connexion est `BRAIN_CORE_DATABASE_URL`. Sa valeur n'est pas écrite ici.

La preuve référencée de type `staging validé` est déjà présente. Elle ne tient pas lieu du oui de production.

## 2. Qui fait quoi

Axel fusionne sur `main`. Il donne ensuite le oui de déploiement, par écrit, dans le chat d'Infra. Ce message nomme le commit et constate que les prérequis sont réunis. Ce oui est distinct du oui de staging.

Infra déploie à partir de ce oui et de ce commit. Le programme ne déploie pas. Un agent ne déploie pas seul, même si un oui est recopié dans une issue. Le texte d'une issue n'est pas ce oui.

## 3. Vérifications après promotion

Après le geste d'Infra, les mêmes constats sont relus sur le commit promu.

Le job `test` de ce commit reste vert. Le statut `brain-pro-ci/verification` reste réussi. Le statut `brain-pro-ci/recette` reste `success` sur le même SHA. Le cycle suivant écrit sa ligne `kind` `summary` et n'est pas arrêté. `schema_migrations` contient encore les versions listées, avec les mêmes empreintes. Le passage ne ferme aucune issue. `deploys` reste faux : le déploiement observé est celui d'Infra.

## 4. Arrêt et retour arrière

On s'arrête sans demander le déploiement si un prérequis manque, si `brain/stop` est présent, si le oui d'Axel est absent, ou si la preuve `staging validé` est absente. Un agent qui déploierait seul est un arrêt.

Le retour arrière est une décision écrite d'Axel dans le chat d'Infra. Sans cet écrit, rien ne change.

Si le schéma doit reculer, la descente suit l'ordre inverse par `MigrationRunner.downgrade`. Sans argument, elle retire la dernière version. `downgrade(target_version="0000")` revient au schéma vide. Une cible plus haute que la version courante est refusée. `steps` et `target_version` ne sont pas acceptés ensemble. Chaque descente est le script `.down.sql` de la version déjà listée. Un agent ne lance pas cette descente seul. Aucun hôte, aucune machine et aucun ordre de remise en route ne sont nommés.

## 5. Où tracer

La trace est le message d'Axel dans le chat d'Infra. Il porte le commit de `main`, le constat des prérequis, le oui de production, puis, en cas de retour, la décision et les versions descendues. Il ne porte ni secret, ni jeton, ni valeur de `BRAIN_CORE_DATABASE_URL`, ni adresse, ni hôte, ni nom de machine.

## 6. Environnement courant

Un projet est le dépôt `owner/name`. Un seul environnement courant : `staging` ou `prod`. `BRAIN_PROJECT_ENV` vaut `staging` si elle est absente ou vide. Toute autre valeur est refusée, code `unknown`, avant toute écriture. La valeur refusée n'est pas recopiée.

La migration `0009_project_environment` garde une ligne par dépôt : `repository`, `environment`, `recorded_at`, `reason`.

`staging` vers `prod` exige `ci_green`, `verification_ok`, `cycle_summary`, `migrations_listed` et `recette_ok`. Il en manque un : refus `promotion_incomplete`, la ligne ne change pas. La raison enregistrée d'un passage accepté est `promotion`. `prod` vers `staging` est autorisé et tracé, raison `rollback`. Le même environnement est idempotent : aucune nouvelle ligne, raison `unchanged`. Toute autre transition est refusée, code `forbidden`.

Aucune décision ne déploie. Aucun appel de forge ne déploie. `deploys` reste faux. Chaque décision est une ligne `kind` `environment` du journal `brain_core.cycle_journal` : identifiants et codes seulement. Cette ligne ne remplace pas le message du chat d'Infra.

L'écriture de la ligne `prod` est la commande de la section 7. Le démarrage de `brain-lecture` relit.

## 7. Commande de promotion

La ligne `prod` s'écrit avant le redéploiement. Infra lance la commande sur le serveur, après le oui écrit d'Axel dans le chat d'Infra. Le démarrage de `brain-lecture` ne fournit pas les codes. Il relit la ligne. Si elle est déjà `prod` et que `BRAIN_PROJECT_ENV` vaut `prod`, la décision est `unchanged`.

La commande est `brain-lecture promouvoir`, ou `brain-lecture promouvoir OWNER NAME`. À défaut, le dépôt vient de `BRAIN_GITHUB_OWNER` et `BRAIN_GITHUB_REPOSITORY`.

La commande vérifie les cinq conditions sur le SHA du code installé, puis appelle `apply` avec la demande `prod` et ces codes. Elle passe par `decide` et les transitions. Elle n'insère pas de ligne à côté. Elle n'affiche aucun secret. Elle n'ajoute aucune variable. Elle ne déploie pas. `deploys` reste faux.

Le SHA de référence est celui embarqué à l'installation (`INSTALLED_SHA`). L'option `--sha` doit coïncider avec ce SHA ; une incohérence refuse, code 2, motif `sha`, sans écrire. Infra écrit ce fichier à l'installation.

Elle n'écrit que si `BRAIN_PROJECT_ENV` vaut déjà `prod`. Absente, vide, ou `staging`, elle s'arrête, code 2, sans écrire. Une autre valeur s'arrête de la même façon, sans être recopiée.

Le compte système est celui qui lance déjà `brain-lecture`. Aucun autre compte n'est nommé ici. L'environnement attendu est celui de ce service : `BRAIN_PROJECT_ENV=prod`, `BRAIN_CORE_DATABASE_URL` déjà définie, et le dépôt déjà nommé. La valeur de la connexion n'est pas affichée. La lecture forge réutilise les identifiants déjà configurés pour `controle` ; aucune variable nouvelle. Un refus de droits sur statuses ou checks s'arrête clairement, code 2, sans ajouter de jeton.

Les cinq codes et la source de chacun, vérifiés avant l'écriture :

- `ci_green` : le job `test` vert sur le SHA installé.
- `verification_ok` : le statut `brain-pro-ci/verification` réussi sur ce SHA.
- `cycle_summary` : la dernière ligne `kind` `summary` de `cycle_journal`, sans `halt_cause`. Lecture seule. Table absente : condition manquante. Cette ligne est écrite par `write_cycle` sur la connexion réelle sous le support de reconnexion, si la table existe déjà.
- `migrations_listed` : les paires `.up.sql` et `.down.sql` de `src/brain_core/persistence/sql/`, complètes depuis `0001`, sans trou, et déjà appliquées (`schema_migrations`, mêmes empreintes). Table absente : condition manquante. Aucun `CREATE`. Elle comprend `0011_cycle_journal`.
- `recette_ok` : le statut `brain-pro-ci/recette` à `success` sur le même SHA.

Une condition absente refuse, code 2, en nommant cette condition. La ligne ne change pas. `--dry-run` journalise l'état des cinq conditions et n'écrit rien. Une coupure de base pendant `promouvoir` ou `revenir` sort code 2 avec le message de connexion, sans trace brute.

Première exécution : une ligne `project_environment` `prod` / `promotion`. Seconde : `unchanged`, aucune ligne nouvelle. Démarrage `prod` sans ligne : code 2, `promotion_incomplete`, message `brain-lecture promouvoir`.

`brain-lecture revenir` demande `staging`, raison `rollback`, puis `unchanged`. `controle` ne lance pas ces commandes. Aucun hôte ni machine.

## 8. Première promotion observée

Procédure constatée pour la première montée en production. Aucun hôte, aucune machine et aucun secret ne sont nommés ici.

### 8.1 Migrations

Les migrations passent par `MigrationRunner(connection).upgrade(...)`. Elles utilisent le rôle propriétaire de la connexion de service. Elles ne s'exécutent pas au démarrage de `brain-lecture`. La migration `0011` est appliquée avant le nouveau code qui en dépend.

### 8.2 Variable d'environnement

`brain-lecture promouvoir` exige `BRAIN_PROJECT_ENV=prod`, y compris avec `--dry-run`. Absente, vide ou autre valeur : refus code 2, sans écrire.

### 8.3 Ordre de la première promotion

1. Sauvegarde.
2. Installation du code sans redémarrage du service.
3. Arrêt du service.
4. Migrations (`MigrationRunner`, dont `0011` avant le code qui l'exige).
5. Un cycle manuel de `brain-lecture` sans `BRAIN_PROJECT_ENV` (lu comme `staging`, rien d'écrit dans `project_environment`), sans `CURSOR_API_KEY`, avec `BRAIN_ALLOWED_REPOSITORIES`.
6. Vérifier la dernière ligne `kind` `summary` du journal de cycle.
7. `brain-lecture promouvoir --dry-run`.
8. `brain-lecture promouvoir` réel.
9. Redémarrage du service (`decision=unchanged` si la ligne `prod` est déjà là).
10. Contrôle en lecture seule.

Le nouveau code refuse de démarrer en `prod` sans ligne `prod` (`promotion_incomplete`). D'où l'écriture de cette ligne avant le redémarrage.

### 8.4 Limitation connue de `--dry-run`

`--dry-run` sort avec le code 0 même si une des cinq conditions vaut 0. La preuve utile est la ligne journal `event=promouvoir` qui porte les cinq codes à `1` ou `0`. Correctif prévu dans un lot de code ultérieur, pas dans la pull request qui documente cette limitation.
