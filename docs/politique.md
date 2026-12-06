# Politique

Ce texte reformule la politique déjà tenue par `brain_core.autonomy`, `docs/autonomie.md` et les faits durables. Il n'ajoute aucune règle.

## Départ

Le départ est `A0`. Le palier effectif est le plus bas entre la politique, l'incident et le coupe-circuit.

`docs/politique-autonomie.yml` reste `palier_par_defaut: A0` et `auto_merge: false`.

## Fusion et montée

Aucune fusion n'est automatique. Aucun agent ne fusionne. Aucun agent ne monte son palier. (obsolète 2026-12-06 : la fusion automatique est autorisée à A2, bornée, et ce texte ne fusionne pas.)

La fusion humaine reste à Axel. L'automatisme est A2 et ne peut être fait que par Agent Git CI. `merge` est `A2`. `issue`, `approve`, `deploy`, `policy_change`, `scope_change` et `mission_launch` restent `A0`. `code` reste `A1`. `auto_merge` reste `false`.

La politique chargée, le garde-fou et la commande appliquent ces conditions. Une condition manquante refuse l'automatisme. `merges` reste faux. Les conditions sont cumulatives et toutes obligatoires. La demande ne touche aucun fichier de gouvernance : politique d'autonomie, faits durables, workflows CI, ruleset, docs de gouvernance. Les contrôles `test` et le scan des secrets sont verts sur le SHA de tête. Le statut `brain-pro-ci/verification` est `success`, posé par l'app attendue. La branche est à jour avec `main`. Le verdict de revue indépendante est `PRÊT`. Il n'y a pas de migration destructive. Un retour arrière est possible. L'acteur est Agent Git CI. `BRAIN_AUTO_MERGE` absente ou vide arrête. Seule la valeur exacte `oui` autorise. Axel révoque en retirant cette valeur. `oui` n'est pas un secret. Tant que le Brain pro n'est pas redéployé et que le statut n'est pas réellement posé, la fusion automatique reste inopérante.

Une montée n'est possible qu'après 10 fusions et 3 jours d'observation réunis, et seulement par une pull request de gouvernance séparée, fusionnée par le propriétaire.

Le lancement de mission reste en `A0`.

## Production

La preuve « staging validé » est exigée avant une mise en production. Elle ne remplace pas le oui écrit du propriétaire.

## Défaut

Sans règle, le défaut est le refus.
