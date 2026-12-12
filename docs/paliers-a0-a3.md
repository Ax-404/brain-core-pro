# Cadre des paliers A0 à A3

Ce document cadre. Il n'applique aucune décision. Le palier effectif reste A0. Il cite les documents déjà en vigueur et ne les remplace pas. Il n'écrit pas le palier. Il ne refait pas les seuils.

Les textes cités sont `docs/autonomie.md`, `docs/politique.md`, `docs/politique-autonomie.yml`, `docs/faits-durables.md` et `docs/seuils-paliers-l4.yml`.

## A0

A0 est le plus bas. C'est le départ, et c'est le palier effectif.

`docs/politique-autonomie.yml` fixe `palier_par_defaut` à A0 et `auto_merge` à false. `issue`, `approve`, `deploy`, `policy_change`, `scope_change` et `mission_launch` y sont A0. `deploy`, `policy_change`, `scope_change` et `mission_launch` n'acceptent que A0.

L'interrupteur enclenché impose A0.

`evaluate_mission_launch` retourne le palier A0 et `promoted` faux. Tant que `code` est A0, rien n'est lancé. Tant que `approve` est A0, la décision est calculée et `add_comment` n'est pas appelé. Tant que le palier est A0, une proposition de faits durables reste un texte préparé : le fichier n'est pas modifié, aucun commentaire n'est envoyé, le harnais ne démarre pas.

La plage de nuit ne change aucun palier d'action. `docs/politique-autonomie.yml` la place de 23 h à 8 h, heure d'été comprise, fuseau Europe/Paris.

`deploys` reste faux. La mise en production exige la preuve `staging validé` et le oui écrit du propriétaire. Le programme ne déploie pas.

## A1

`code` est A1. Une montée depuis A0 est un seul cran. `evaluate_level_rise` n'écrit pas le palier : `applied` reste faux, `granted_level` reste le palier courant.

## A2

`merge` est A2, pour Agent Git CI seulement. La fusion humaine reste à Axel. `auto_merge` reste false. Le module ne fusionne pas. `merges` reste faux. `agent_may_merge` et `merges_automatically` restent faux.

Un acteur `owner` n'est pas refusé par le garde-fou seulement avec un oui écrit et une demande non automatique. Cette décision n'accomplit pas la fusion.

Les conditions cumulatives sont déjà dans `docs/politique-autonomie.yml`. Elles sont toutes obligatoires. Ce document n'en ajoute pas.

- aucun fichier de gouvernance touché (politique d'autonomie, faits durables, workflows CI, ruleset, docs de gouvernance) ;
- contrôles test et scan des secrets verts sur le SHA de tête ;
- statut `brain-pro-ci/verification` à success, posé par l'app attendue ;
- branche à jour avec main ;
- verdict de revue indépendante PRÊT ;
- pas de migration destructive ;
- retour arrière possible ;
- acteur Agent Git CI ;
- `BRAIN_AUTO_MERGE` présente et égale à la valeur exacte oui.

Une condition manquante refuse l'automatisme. Absente ou vide, cette valeur est arrêtée. Axel révoque en retirant cette valeur. oui n'est pas un secret. Tant que le Brain pro n'est pas redéployé et que le statut n'est pas réellement posé, la fusion automatique reste inopérante.

Une montée depuis A1 est un seul cran, et elle n'est pas écrite.

## A3

A3 est le plus haut. Aucune clé d'action n'est A3. `issue`, `code`, `approve` et `merge` n'acceptent pas A3. Sans incident, le plafond incident est A3 et n'abaisse rien. Interrupteur au repos : plafond A3. Une montée depuis A2 est un seul cran, et elle n'est pas écrite.

## Montée

La montée est déjà écrite dans `docs/autonomie.md`. Un seul cran. Une `GovernancePullRequest` séparée est exigée, avec `owner_approved` vrai. Sa référence est distincte des fusions observées.

Les seuils déjà en vigueur sont ceux de `docs/seuils-paliers-l4.yml` : 15 missions, médiane au plus 3600 secondes, au plus 2 retours arrière. 15 demandes de fusion égalent 15 missions. Une mission comptée est une demande de fusion. Les trois conditions sont ensemble. Pas de délai en jours. Pas de suite consécutive. Ce document ne les refait pas.

## Décisions ouvertes

Aucune n'est appliquée.

1. A3 n'ajoute aucune action. C'est un plafond.
2. code s'arrête à A1. A2 reste la fusion, pour Agent Git CI seulement, et le module ne fusionne pas.
3. A1 lance le harnais. C'est déjà le cas parce que code est A1. mission_launch reste A0. L'auteur d'une mission reste le propriétaire.
4. approve reste A0. add_comment n'est pas appelé.
5. Le plafond de deux corrections, motif plafond_corrections, reste hors palier.
6. deploy, policy_change, scope_change et mission_launch restent A0. deploys reste faux. La montée du palier effectif vers A2 ou A3 est dite par Axel, ou Axel dit à Grok Bot de la transmettre à Brainiac. Le document ne donne pas ce mot à Brainiac ni à un agent.
