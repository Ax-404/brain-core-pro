# Autonomie (`brain_core.autonomy`)

Ce document décrit le module d'autonomie. Il est pur : aucun appel réseau, aucun rappel entrant, et aucune fusion ne sont effectués. Le module ne met rien en production.

## 1. Paliers

Les seuls paliers sont `A0`, `A1`, `A2` et `A3`. `A0` est le plus bas, `A3` le plus haut.

- `AutonomyPolicy()` et `effective_level()` partent en `A0` lorsqu'aucune politique n'est fournie.
- `parse_policy` applique le même défaut si `palier_par_defaut` est absent.
- Le texte `docs/politique-autonomie.yml` fixe ce défaut à `A0` et `auto_merge: false`. `merge` y est `A2`.

`auto_merge: true` est rejeté. Aucune fusion automatique n'existe. (obsolète 2026-12-06 : le fichier place `merge` à `A2` pour Agent Git CI, sous conditions. Ce module ne fusionne toujours pas.)

## 2. Palier effectif

`effective_level` retourne le plus bas des trois plafonds :

- la politique ;
- les incidents actifs ;
- l'interrupteur.

Sans incident actif, le plafond incident est `A3` : il n'abaisse rien. Interrupteur au repos : plafond `A3`. Un plafond haut ne relève jamais un plafond plus bas.

## 3. Incidents et baisse automatique

Un `Incident` porte une référence opaque, un résumé, et un plafond `A0`, `A1` ou `A2`. Dès qu'il est actif, `effective_level` prend ce plafond en compte, sans pull request de gouvernance. Plusieurs incidents actifs : le plafond le plus bas l'emporte. Un incident inactif ne compte plus.

La fin de la contrainte ramène le palier effectif au plus bas des plafonds encore présents. Elle ne modifie pas la politique et ne constitue pas la montée décrite à la section 6.

## 4. Interrupteur

`Interrupteur(engaged=True, reference=...)` impose `A0` et exige une référence opaque. Au repos, l'interrupteur n'ajoute pas de contrainte.

## 5. Garde-fou de fusion

`evaluate_merge_guard` ne fusionne pas.

- Un acteur `agent` est toujours refusé (`agent_cannot_merge`), même avec un oui écrit.
- Une demande `automatic=True` est toujours refusée (`automatic_merge_forbidden`).
- Lorsque `merge` est `A2`, le garde-fou appelle le constat des conditions. Une condition manquante refuse l'automatisme. `merges_automatically` reste faux.
- `agent_may_merge` et `merges_automatically` valent toujours faux.
- Un acteur `owner` n'est pas refusé par ce garde-fou seulement s'il présente un oui écrit et que la demande n'est pas automatique. La décision n'accomplit pas la fusion.

## 6. Preuves référencées

`ReferencedProof` exige une référence, un type et un résumé, tous non vides. La référence est un identifiant opaque : une URL est refusée. Il en va de même pour l'incident, l'interrupteur enclenché, la fusion observée et la pull request de gouvernance.

## 7. Observation et montée

`evaluate_level_rise` n'applique jamais la montée. `applied` vaut toujours faux et `granted_level` reste le palier courant, même lorsque `eligible` est vrai.

Les chiffres sont ceux de `docs/seuils-paliers-l4.yml` : 15 missions, médiane au plus 3600 secondes, au plus 2 retours arrière. 15 demandes de fusion égalent 15 missions. Une mission comptée est une demande de fusion. Les trois conditions sont ensemble. La pull request de gouvernance qui porte le oui reste distincte de ces 15. Pas de délai en jours. Pas de suite consécutive.

Une montée n'est admissible que si toutes les conditions suivantes sont réunies :

- un seul cran à la fois (`A0` vers `A1`, `A1` vers `A2`, ou `A2` vers `A3`) ;
- une `GovernancePullRequest` séparée est fournie, avec `owner_approved=True` ;
- la référence de cette pull request est distincte de chacune des fusions observées.

La liste des fusions sert à cette séparation. L'absence de pull request de gouvernance, ou un oui qui n'est pas écrit par l'appelant, rend la montée inadmissible. Rien dans ce module n'écrit ensuite un palier plus haut.

## 8. Lancement de mission

`evaluate_mission_launch` retourne toujours le palier `A0`. Le champ `promoted` vaut toujours faux. Un palier effectif plus haut n'est pas repris pour le lancement.

## 9. Mise en production

`evaluate_production` exige à la fois :

- une preuve dont le type est exactement `staging validé` ;
- `owner_written_yes=True`.

La preuve seule ne remplace pas le oui écrit. Le oui seul ne remplace pas la preuve. `deploys` vaut toujours faux : la fonction ne met rien en production.
