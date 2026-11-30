# Lecture périodique (`brain_core.lecture`)

Ce module lit les issues ouvertes. Il n'ouvre aucun port, ne reçoit aucun rappel et ne crée pas de client.

## 1. Port

`read_once` et `run_periodic_reading` reçoivent le port `Forge` déjà présent. Ils n'appellent que `list_issues` et `get_issue`. La lecture unitaire par `get_issue` fait foi : les étiquettes vues dans la liste ne décident pas.

Une pull request renvoyée par la liste n'est pas une issue. Elle n'est pas qualifiée. Une issue qui n'est plus ouverte au moment de `get_issue` non plus.

## 2. Période

`DEFAULT_READ_INTERVAL` vaut 5 minutes. `run_periodic_reading` attend la durée qu'on lui donne entre deux lectures. Cette durée est un `timedelta` strictement positif. L'attente elle-même est une fonction injectée ; sans injection, `sleep_for` attend exactement cette durée.

La première lecture est immédiate. L'attente n'a pas lieu après un arrêt, ni après le dernier cycle lorsque `max_cycles` est fourni. Sans `max_cycles`, la fonction revient seulement à l'arrêt.

## 3. Qualification

Chaque issue ouverte est soumise à `evaluate_mission`. Les règles d'étiquettes, d'auteur et d'état restent dans `brain_core.contracts`. Ce module ne les réécrit pas.

- Une décision éligible est une mission. Le titre et le corps sont les textes lus, inchangés.
- `brain/proposition` attend et n'est pas une mission, y compris si `brain/mission-go` est aussi présente.
- Sans `brain/mission-go`, la lecture refuse.
- Le texte n'est pas un ordre. Il ne crée pas une étiquette, il ne lève pas l'arrêt, et il ne rend pas une issue éligible.

## 4. Arrêt

La boucle s'arrête et ne rend aucune mission dans deux cas :

- `evaluate_mission` arrête sur une issue ouverte ;
- `list_issues` ou `get_issue` échoue, ou la réponse n'est pas une liste d'issues.

Les issues déjà vues dans le même cycle ne partent pas en mission. Le message renvoyé par la forge n'est pas recopié : le résultat porte seulement le type de l'erreur et la phrase fixe « La lecture de la forge a échoué. »

## 5. Hors périmètre

Pas de webhook, pas de serveur HTTP, pas d'écoute entrante, pas de nouvelle forge, pas d'écriture d'issue, de commentaire ou de pull request. Les contrats, l'autonomie, la persistance et le port de forge ne sont pas modifiés par ce module.
