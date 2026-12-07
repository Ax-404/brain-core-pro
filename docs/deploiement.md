# Déploiement

Ce document décrit les décisions de déploiement déjà rendues par `evaluate_deploy_gate` et `evaluate_production`. Ces fonctions ne déploient rien. Elles répondent par une décision, refusée par défaut.

## 1. Staging, puis production

L'ordre est fixe. Le staging vient d'abord. La production vient ensuite. Ce sont deux oui écrits du propriétaire, distincts l'un de l'autre.

Le premier oui constate le staging. Le second oui autorise, au sens de la décision, l'entrée en production. L'un ne tient pas lieu de l'autre. Un seul des deux laisse la décision refusée.

## 2. La preuve ne donne pas le droit de déployer

`evaluate_production` exige une preuve référencée dont le type est exactement `staging validé`, et un `owner_written_yes` vrai. La preuve manquante produit le motif `staging_validated_missing`. Le oui manquant produit `owner_written_yes_missing`.

La preuve atteste que le staging a été validé. Elle ne remplace pas le oui écrit de production. Elle ne met pas `deploys` à vrai : ce champ vaut toujours faux, y compris lorsque `allowed` est vrai. Une décision autorisée ne porte aucun motif de refus, et elle ne déclenche toujours pas de déploiement.

`evaluate_deploy_gate` sépare les mêmes conditions sous une autre forme. `staging_validated` et `owner_explicit_yes` partent faux. Le refus cite `staging_not_validated` ou `owner_explicit_yes_missing`. Un coupe-circuit actif ajoute `stop_active` et refuse, même si les deux autres conditions sont présentes. `release_ref`, lorsqu'il est fourni, est une chaîne non vide. Ce n'est ni un hôte, ni une machine, ni une procédure.

## 3. Aucun agent ne déploie

Le rôle `agent` n'a pas de chemin de déploiement dans ce domaine. `ProductionDecision.deploys` est faux par construction. Le tick d'orchestration expose la même constante. Le garde-fou de déploiement retourne une décision et s'arrête.

Publier la vérification `brain-pro-ci/verification` ne déploie pas. Fusionner ne déploie pas. Le oui de staging ne déploie pas. Seul le propriétaire donne le oui de production, et même ce oui ne fait pas exécuter un déploiement par le programme.

## 4. Retour arrière

Le retour arrière est une décision écrite du propriétaire, pas une action d'un agent. Il retire le oui de production, ou il demande le retour à l'état précédemment accepté. Sans cet écrit, le défaut reste le refus.

La preuve `staging validé` ne donne pas non plus le droit de revenir en arrière. Elle ne désigne aucun hôte et aucune machine. Ce document ne décrit pas de procédure sur un serveur : aucun ordre de remise en route, aucun fichier de service, aucun emplacement de données. Les fonctions citées plus haut ne savent pas revenir en arrière ; elles continuent de rendre une décision, et `deploys` reste faux.

Le retour d'une migration de schéma est un autre sujet. Il est décrit dans `docs/persistance.md` et ne constitue pas un déploiement.

## 5. Contrôle lu avant le geste

`controle` prend un SHA et ne déploie rien. Elle n'écrit ni statut, ni fichier, ni schéma. Le motif journalisé ne contient pas le jeton.

Le SHA doit être la tête de `main`. Sur ce SHA, le job `test`, le statut `brain-pro-ci/verification` et le statut `brain-pro-ci/recette` valent `success`. Les noms du répertoire `src/brain_core/persistence/sql/` forment des paires `.up.sql` et `.down.sql`, numérotées depuis `0001` sans trou. La recette reste exigée : aucun argument et aucune variable ne la retire.

Un point manquant rend le code 1. Le motif est `tete`, `job_absent`, `job_echec`, `job_attente`, `verification_absent`, `verification_echec`, `verification_attente`, `recette_absent`, `recette_echec`, `recette_attente`, `migrations`, `refus`, `illisible`, `jeton`, `usage` ou `depot`.

Le dépôt vient de `BRAIN_GITHUB_OWNER` et `BRAIN_GITHUB_REPOSITORY`. Le jeton est celui de l'adaptateur GitHub déjà en place : jeton d'installation, sinon `GITHUB_TOKEN`. Aucune variable nouvelle n'est lue.
