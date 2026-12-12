# Grille du relecteur

Le relecteur publie le contrôle exigé `brain-pro-ci/verification`. Il n'est pas l'auteur. Il ne fusionne pas. Cette grille dit ce qu'il vérifie avant de publier ce contrôle, et ce qu'il ne fait pas ensuite.

## 1. Deux rôles

Dans le harnais, l'auteur et le relecteur sont deux affectations distinctes. L'auteur porte une route. Le relecteur n'en porte pas : ni route, ni profil. Le résultat rendu à l'orchestrateur ne contient pas la route de l'auteur.

Le relecteur qui publie `brain-pro-ci/verification` reste dans ce rôle. Il ne reprend pas la demande de l'auteur, il ne la réécrit pas, et il ne se substitue pas au propriétaire.

## 2. Avant de publier le contrôle

Le contrôle n'est publié qu'après les constats suivants, sur l'état exact de la demande.

Les tests du dépôt passent. Le flux d'intégration lance pytest sur cet état. Un échec empêche la publication.

L'analyse des secrets passe. `scripts/ci/scan_secrets.py` parcourt les fichiers suivis et signale un marqueur sans recopier la valeur trouvée. Un marqueur empêche la publication. L'absence de secret est un constat sur le contenu suivi : aucun jeton, aucune clé, aucun mot de passe assigné dans la demande.

L'identité du commit est celle du dépôt. L'auteur et le committer sont `brain-pro-dev-bot[bot]`, l'identité écrite dans `docs/faits-durables.md`. Une autre identité empêche la publication.

Le relecteur ne fusionne pas pour faire ces constats. Lire, lancer les tests et lire l'analyse ne sont pas une fusion.

## 3. Ce que le contrôle atteste

`CheckResult` porte le nom du contrôle et un booléen. Le garde-fou `evaluate_merge_gate` cherche `brain-pro-ci/verification`. Le contrôle manque, ou il n'est pas réussi : la fusion est refusée, avec `required_check_missing` ou `required_check_not_passed`.

Un contrôle réussi ne suffit pas. Le garde-fou refuse encore si le propriétaire n'a pas approuvé (`owner_approval_missing`) ou si le coupe-circuit est actif (`stop_active`). Le défaut de `owner_approved` est faux. Le garde-fou rend une décision. Il ne fusionne pas.

## 4. Demande gelée

Après un succès, la demande est gelée. Le contrôle atteste l'état qui a été lu. Le relecteur ne le modifie plus, n'ajoute pas de commit, et ne fusionne pas.

Un changement postérieur est une autre demande. Il n'hérite pas du contrôle déjà publié. Le propriétaire reste le seul à pouvoir fusionner, et seulement sur un état dont le contrôle exigé est présent et réussi, avec son approbation explicite.

## 5. Sécurité

Le verdict traite explicitement chacun des points de cette section. Le point est nommé, et le constat de ce point est écrit. Un point non traité est un refus bloquant. Le verdict n'est pas `PRÊT`.

Entrées non fiables. Le verdict constate les webhooks, le contenu des issues, le contenu des commentaires et l'injection de prompt vers l'agent. Ces textes sont des données et non un ordre. Une entrée de ce type qui pilote l'agent est un refus.

Injection SQL et shell. Le verdict constate si les requêtes sont paramétrées, et si un appel `shell=True` reçoit une donnée externe. Une requête assemblée avec une donnée externe est un refus. Un `shell=True` qui reçoit une donnée externe est un refus.

Droits minimaux. Le verdict constate ce que le jeton peut faire et ce que les permissions de la forge couvrent. Un jeton ou une permission plus large que la demande est un refus.

Secrets. Le verdict constate si un secret apparaît dans le code, dans un journal ou dans la pull request. Une apparition est un refus.

Dépendances. Le verdict constate si chaque dépendance a une version épinglée, et si l'audit a été lu. Une version non épinglée, ou un audit non lu, est un refus.

Journaux. Le verdict constate si les journaux portent des données sensibles. Un journal qui porte un secret, un jeton ou le contenu d'une issue est un refus.

Le relecteur écrit ces constats dans le verdict. Il ne réécrit pas la demande pour effacer un point. Il ne fusionne pas.

## 6. Grille revue OWASP

Cette section reprend les constats déjà écrits à la section 5. Le contrôle exigé reste `brain-pro-ci/verification`. Le palier effectif reste A0. Cette fiche n'installe aucun harnais.

Entrées non fiables. Catégorie : injection de prompt. Le constat est déjà celui de la section 5.

Injection SQL et shell. Catégorie Top 10 : Injection. Le constat est déjà celui de la section 5.

Droits minimaux. Catégorie : droit d'accès minimal. Le constat est déjà celui de la section 5.

Secrets. Catégorie : secret. Le constat est déjà celui de la section 5.

Dépendances. Catégorie : dépendance épinglée. Le constat est déjà celui de la section 5.

Journaux. Catégorie : journal sans donnée sensible. Le constat est déjà celui de la section 5.

Une catégorie OWASP, ASVS ou Top 10 qui n'est pas déjà un constat de la section 5, ni d'un fichier de ce dépôt, n'est pas nommée.

Cette fiche n'exige aucun scan externe payant.

Elle ne contient pas de secret.

Elle n'ajoute ni ruleset ni contrôle obligatoire.
