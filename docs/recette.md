# Recette

Ce document fige la commande `recette`. Il ne l'ajoute pas. Il ne déploie rien et ne fusionne rien.

## 1. Objectifs

Une passe exécute un nombre fixé de cycles sur un SHA lu au départ. (obsolète 2026-12-07 : ce SHA de tête est celui du dépôt de test ; le verdict porte `BRAIN_RECETTE_SHA`.) Elle compare les observations à un scénario, écrit un verdict, puis remet le dépôt à l'état initial.

La remise n'a lieu que si le dépôt est accepté par `BRAIN_ALLOWED_REPOSITORIES`. Elle exige aussi `BRAIN_RECETTE_REPOSITORY`, égal à la cible et présent dans cette liste. (obsolète 2026-12-07 : `BRAIN_RECETTE_REPOSITORY` nomme le dépôt de test, pas le dépôt `BRAIN_GITHUB_OWNER`/`BRAIN_GITHUB_REPOSITORY`.) En prod, elle est refusée avant toute lecture : l'écart est `verrou`. La tête d'une demande n'est pas remise : une différence est l'écart `tete`.

## 2. Non-objectifs

La commande n'est pas livrée par ce document. La passe ne déploie pas, ne fusionne pas, et ne réécrit pas la promotion. Elle ne choisit aucun hôte. Le vrai lancement reste désactivé tant que l'option prévue pour l'activer est absente.

## 3. Format du scénario

Le scénario est un fichier JSON, en UTF-8. Il porte `nom` et `cas`. `nom` est une étiquette courte. `cas` est une liste d'objets. Chaque objet porte `id` et `attendu`. `attendu` est un code.

Trois cas sont obligatoires :

- `id` `refus`, `attendu` `refus`. Le dépôt non autorisé, ou un refus de mission, produit ce code. Une acceptation à la place est un écart.
- `id` `plafonds`, `attendu` `plafond`. Le plafond observé est ce code. Un lancement réel, alors que l'option de vrai lancement est absente, est un écart.
- `id` `issue-illisible`, `attendu` `illisible`. Une issue illisible produit ce code. (obsolète 2026-12-07 : le critère est précisé ci-dessous.) Le titre, le corps et le message de la forge ne sont pas repris. Une issue traitée comme lisible est un écart. L'étiquette exacte est `illisible`, sur le même modèle que `refus`. Le corps n'est pas un brief : les trois lignes `### OBJECTIF`, `### FINI QUAND` et `### JAMAIS` manquent, sont vides, ou ne sont pas dans cet ordre. L'observation est alors `illisible`, et la sortie n'est pas 2. Une autre étiquette, ou un brief valide, reste lisible. Une erreur de forge reste une sortie 2.

Un cas obligatoire manquant, ou un fichier qui n'a pas cette forme, est l'écart `scenario`. Le fichier ne contient ni titre, ni corps, ni jeton, ni adresse.

```json
{
  "nom": "passage",
  "cas": [
    {"id": "refus", "attendu": "refus"},
    {"id": "plafonds", "attendu": "plafond"},
    {"id": "issue-illisible", "attendu": "illisible"}
  ]
}
```

## 4. Interface

```text
recette --scenario CHEMIN --cycles N [--verdict CHEMIN] [--lancer]
```

`--scenario` est le chemin du scénario. `--cycles` est le nombre de cycles, un entier strictement positif. La passe s'arrête à ce nombre.

`--verdict` est le chemin du verdict. Le défaut est `recette-verdict.json`, dans le répertoire de travail. Le chemin est relatif à ce répertoire. Un chemin absolu n'est pas ouvert, ni un chemin qui sort du répertoire. La commande écrit alors le fichier par défaut, ajoute l'écart `chemin_verdict`, et ne recopie pas le chemin refusé.

`--lancer` demande un vrai lancement. L'option est absente par défaut. Sans elle, le plafond vaut 0, ou l'exécutant est factice.

La sortie est 0 si la liste d'écarts est vide. Elle est 1 si cette liste contient au moins un écart. Elle est 2 si le résultat est indéterminé : instabilité GitHub, ou délai dépassé après trois essais. Il n'y a pas d'autre code.

La remise à l'état initial n'agit que sur un dépôt qui passe `BRAIN_ALLOWED_REPOSITORIES`. Si la liste est absente, vide, mal formée, ou si le dépôt n'y figure pas, la remise n'appelle pas la forge et ne modifie rien. `BRAIN_RECETTE_REPOSITORY` doit nommer cette même cible. (obsolète 2026-12-07 : cette cible est le dépôt de test. Si la variable nomme le dépôt réel, l'écart est `verrou`.) En prod, la commande s'arrête avec l'écart `verrou`, sans recopier les valeurs. La tête d'une demande n'est pas réécrite : si elle diffère, l'écart est `tete`. Le jeton de la passe est `BRAIN_RECETTE_TOKEN`. Les identifiants qui posent les statuts ne sont pas lus.

## 5. Verdicts

Le verdict est un JSON à trois champs.

- `sha` est le SHA testé, quarante hexadécimaux minuscules, lu au début de la passe. (obsolète 2026-12-07 : `sha` est `BRAIN_RECETTE_SHA`. Absent ou mal formé, l'écart est `sha`. Ce n'est pas une tête du dépôt de test.)
- `scenario` est le `nom` du scénario.
- `ecarts` est la liste des codes d'écart.

Le fichier ne porte ni secret, ni titre, ni corps, ni jeton, ni adresse. Si le SHA change pendant la passe, la sortie est 2 et `sha` reste celui du début.

## 6. Limites

Une lecture instable est retentée au plus trois fois. Au-delà, la sortie est 2 et le texte d'erreur n'est pas écrit. La passe ne déploie pas et ne fusionne pas. Elle ne crée pas de quatrième code de sortie. L'échec de la pose du statut laisse le code déjà décidé. (obsolète 2026-12-07 : la passe n'écrit plus le statut. Un résultat indéterminé écrit l'écart `indetermine`, donc la publication ne le prend pas pour une passe sans écart.)

## 7. Statut

(obsolète 2026-12-07 : la passe n'écrit plus le statut. La section 8 décrit la publication séparée.)

Après l'écriture du verdict, la commande pose un statut de commit sur le SHA testé. Le contexte est `brain-pro-ci/recette`. Ce statut est distinct de `brain-pro-ci/verification`.

Le SHA est celui du verdict. La commande relit la tête de `main` avant la pose. Si cette tête diffère du SHA testé, la sortie devient 2, le verdict garde le SHA du début, et aucun statut n'est posé. Le journal porte `statut_avance`. Si la relecture échoue, la sortie est 2 et aucun statut n'est posé. L'ancien SHA ne reçoit pas un statut au titre de tête courante.

L'état `success`, description `sans_ecart`, est posé quand la sortie est 0 et que `ecarts` est vide. L'état `failure`, description `avec_ecarts`, est posé quand `ecarts` n'est pas vide et que la sortie n'est pas 2. La sortie 2 pose l'état `error`, description `indetermine`.

Si le dernier état de ce contexte sur ce SHA est déjà l'état voulu, la commande ne l'envoie pas une seconde fois. Le journal porte alors `statut_idempotent`. Une pose tenue porte `statut_success`, `statut_failure` ou `statut_error`.

Un verdict absent, illisible, ou sans la forme `sha` et `ecarts`, ne pose pas `success`. Le journal porte `statut_illisible`.

En prod, la commande refuse avant la passe. L'écart est `verrou`, le journal porte `verrou`, et aucun statut n'est posé. Si la pose est appelée en prod, elle refuse aussi : journal `statut_refus`, aucun appel de forge.

Une pose refusée par la forge journalise `statut_permission` et s'arrête. Une pose indisponible est retentée au plus trois fois, puis le journal porte `statut_retry`. Le code de sortie ne change pas. Le journal ne reprend ni jeton, ni adresse, ni message de la forge.

La pose ne déploie pas et ne fusionne pas. Elle n'ajoute pas de variable d'environnement. `--lancer` reste absent par défaut.

## 8. Publication

`recette-publier` lit le verdict déjà écrit. Elle ne relit pas le scénario. Le dépôt visé est `BRAIN_GITHUB_OWNER` et `BRAIN_GITHUB_REPOSITORY`. Les identifiants sont ceux qui posent déjà les statuts d'intégration continue. `BRAIN_RECETTE_TOKEN` n'est pas lu. Si cette valeur est la même que le jeton de statut, la publication refuse avant tout appel. Le journal porte `statut_melange`.

```text
recette-publier [--verdict CHEMIN]
```

`--verdict` reprend la règle de la passe. Sans argument, le fichier est `recette-verdict.json` dans le répertoire de travail.

Le verdict publié a exactement les trois champs, dans la forme écrite par la passe. Un champ en plus, un texte illisible, ou une mise en forme différente, est refusé. Le journal porte `statut_illisible`.

Si `ecarts` n'est pas vide, la publication refuse. Le journal porte `statut_ecart`. Aucun statut n'est posé, ni `failure`, ni `error`.

Si le SHA n'est pas la tête de `main` du vrai dépôt, la publication refuse. Ce SHA est celui du verdict, relu à ce moment. `BRAIN_RECETTE_SHA` n'est pas relue. Le journal porte `statut_avance`. Si `BRAIN_PROJECT_ENV` vaut `prod`, elle refuse avant tout appel. Le journal porte `statut_refus`. Si `BRAIN_RECETTE_REPOSITORY` nomme le vrai dépôt, elle refuse avant tout appel. Le journal porte `statut_depot`.

Sans ces refus, elle pose `brain-pro-ci/recette` à `success`, description `sans_ecart`, sur ce SHA. Le même état déjà posé n'est pas renvoyé. Le journal ne porte ni jeton, ni adresse, ni hôte. La publication ne déploie pas et ne fusionne pas.
