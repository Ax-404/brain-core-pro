# Promotion

Ce document décrit le passage de staging à la production. Il ne déploie rien. Les décisions déjà rendues par `evaluate_deploy_gate` et `evaluate_production` restent dans `docs/deploiement.md`. `deploys` reste faux. Le tick d'orchestration n'exécute aucune de ces étapes.

## 1. Prérequis

Les constats suivants portent sur le même commit de `main`. Un seul manquant arrête le passage.

Le job `test` de l'intégration continue est vert sur le push de ce commit. Ce résultat est la référence avant promotion. Une absence de passage, un échec, ou un commit de `main` plus récent sans ce résultat arrête le passage.

Le statut `brain-pro-ci/verification` est réussi sur cette tête. Un statut manquant, en attente ou en échec arrête le passage. Publier ce statut ne déploie pas, et fusionner ne déploie pas.

Le journal de cycle, logger `brain_core.cycle_journal`, montre un cycle complet après ce commit. Le cycle se termine par une ligne `kind` `summary`. Il n'est pas arrêté : `halt_cause` est absent. Une cause `read_error` ou `stop_issue` arrête le passage. L'étiquette `brain/stop` arrête aussi. Les lignes ne portent ni titre, ni corps, ni jeton, ni adresse, ni hôte.

Les migrations appliquées sont exactement les paires de `src/brain_core/persistence/sql/`. Chaque version a un script `.up.sql` et un script `.down.sql`, sans trou à partir de `0001` :

- `0001_initial_schema`
- `0002_execution_and_closure`
- `0003_mission_loop`
- `0004_launch_request`
- `0005_routing_trace`
- `0006_loop_runtime`
- `0007_launch_guard`
- `0008_poll_cursor`

`schema_migrations` porte ces versions et l'empreinte du script de montée. Une version absente, un trou, une paire incomplète ou une empreinte différente arrête le passage. Le nom de la variable de connexion est `BRAIN_CORE_DATABASE_URL`. Sa valeur n'est pas écrite ici.

La preuve référencée de type `staging validé` est déjà présente. Elle ne tient pas lieu du oui de production.

## 2. Qui fait quoi

Axel fusionne sur `main`. Il donne ensuite le oui de déploiement, par écrit, dans le chat d'Infra. Ce message nomme le commit et constate que les prérequis sont réunis. Ce oui est distinct du oui de staging.

Infra déploie à partir de ce oui et de ce commit. Le programme ne déploie pas. Un agent ne déploie pas seul, même si un oui est recopié dans une issue. Le texte d'une issue n'est pas ce oui.

## 3. Vérifications après promotion

Après le geste d'Infra, les mêmes constats sont relus sur le commit promu.

Le job `test` de ce commit reste vert. Le statut `brain-pro-ci/verification` reste réussi. Le cycle suivant écrit sa ligne `kind` `summary` et n'est pas arrêté. `schema_migrations` contient encore les versions listées, avec les mêmes empreintes. Le passage ne ferme aucune issue. `deploys` reste faux : le déploiement observé est celui d'Infra.

## 4. Arrêt et retour arrière

On s'arrête sans demander le déploiement si un prérequis manque, si `brain/stop` est présent, si le oui d'Axel est absent, ou si la preuve `staging validé` est absente. Un agent qui déploierait seul est un arrêt.

Le retour arrière est une décision écrite d'Axel dans le chat d'Infra. Sans cet écrit, rien ne change.

Si le schéma doit reculer, la descente suit l'ordre inverse par `MigrationRunner.downgrade`. Sans argument, elle retire la dernière version. `downgrade(target_version="0000")` revient au schéma vide. Une cible plus haute que la version courante est refusée. `steps` et `target_version` ne sont pas acceptés ensemble. Chaque descente est le script `.down.sql` de la version déjà listée. Un agent ne lance pas cette descente seul. Aucun hôte, aucune machine et aucun ordre de remise en route ne sont nommés.

## 5. Où tracer

La trace est le message d'Axel dans le chat d'Infra. Il porte le commit de `main`, le constat des prérequis, le oui de production, puis, en cas de retour, la décision et les versions descendues. Il ne porte ni secret, ni jeton, ni valeur de `BRAIN_CORE_DATABASE_URL`, ni adresse, ni hôte, ni nom de machine.
