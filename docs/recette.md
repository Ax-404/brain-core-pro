# Recette

Ce document fige la commande `recette`. Il ne l'ajoute pas. Il ne déploie rien et ne fusionne rien.

## 1. Objectifs

Une passe exécute un nombre fixé de cycles sur un SHA lu au départ. Elle compare les observations à un scénario, écrit un verdict, puis remet le dépôt à l'état initial.

La remise n'a lieu que si le dépôt est accepté par `BRAIN_ALLOWED_REPOSITORIES`. Elle exige aussi `BRAIN_RECETTE_REPOSITORY`, égal à la cible et présent dans cette liste. En prod, elle est refusée avant toute lecture : l'écart est `verrou`. La tête d'une demande n'est pas remise : une différence est l'écart `tete`.

## 2. Non-objectifs

La commande n'est pas livrée par ce document. La passe ne déploie pas, ne fusionne pas, et ne réécrit pas la promotion. Elle ne choisit aucun hôte. Le vrai lancement reste désactivé tant que l'option prévue pour l'activer est absente.

## 3. Format du scénario

Le scénario est un fichier JSON, en UTF-8. Il porte `nom` et `cas`. `nom` est une étiquette courte. `cas` est une liste d'objets. Chaque objet porte `id` et `attendu`. `attendu` est un code.

Trois cas sont obligatoires :

- `id` `refus`, `attendu` `refus`. Le dépôt non autorisé, ou un refus de mission, produit ce code. Une acceptation à la place est un écart.
- `id` `plafonds`, `attendu` `plafond`. Le plafond observé est ce code. Un lancement réel, alors que l'option de vrai lancement est absente, est un écart.
- `id` `issue-illisible`, `attendu` `illisible`. Une issue illisible produit ce code. Le titre, le corps et le message de la forge ne sont pas repris. Une issue traitée comme lisible est un écart.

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

La remise à l'état initial n'agit que sur un dépôt qui passe `BRAIN_ALLOWED_REPOSITORIES`. Si la liste est absente, vide, mal formée, ou si le dépôt n'y figure pas, la remise n'appelle pas la forge et ne modifie rien. `BRAIN_RECETTE_REPOSITORY` doit nommer cette même cible. En prod, la commande s'arrête avec l'écart `verrou`, sans recopier les valeurs. La tête d'une demande n'est pas réécrite : si elle diffère, l'écart est `tete`.

## 5. Verdicts

Le verdict est un JSON à trois champs.

- `sha` est le SHA testé, quarante hexadécimaux minuscules, lu au début de la passe.
- `scenario` est le `nom` du scénario.
- `ecarts` est la liste des codes d'écart.

Le fichier ne porte ni secret, ni titre, ni corps, ni jeton, ni adresse. Si le SHA change pendant la passe, la sortie est 2 et `sha` reste celui du début.

## 6. Limites

Une lecture instable est retentée au plus trois fois. Au-delà, la sortie est 2 et le texte d'erreur n'est pas écrit. La passe ne déploie pas et ne fusionne pas. Elle ne crée pas de quatrième code de sortie. L'échec de la pose du statut laisse le code déjà décidé.

## 7. Statut

Après l'écriture du verdict, la commande pose un statut de commit sur le SHA testé. Le contexte est `brain-pro-ci/recette`. Ce statut est distinct de `brain-pro-ci/verification`.

Le SHA est celui du verdict. La commande relit la tête de `main` avant la pose. Si cette tête diffère du SHA testé, la sortie devient 2, le verdict garde le SHA du début, et aucun statut n'est posé. Le journal porte `statut_avance`. Si la relecture échoue, la sortie est 2 et aucun statut n'est posé. L'ancien SHA ne reçoit pas un statut au titre de tête courante.

L'état `success`, description `sans_ecart`, est posé quand la sortie est 0 et que `ecarts` est vide. L'état `failure`, description `avec_ecarts`, est posé quand `ecarts` n'est pas vide et que la sortie n'est pas 2. La sortie 2 pose l'état `error`, description `indetermine`.

Si le dernier état de ce contexte sur ce SHA est déjà l'état voulu, la commande ne l'envoie pas une seconde fois. Le journal porte alors `statut_idempotent`. Une pose tenue porte `statut_success`, `statut_failure` ou `statut_error`.

Un verdict absent, illisible, ou sans la forme `sha` et `ecarts`, ne pose pas `success`. Le journal porte `statut_illisible`.

En prod, la commande refuse avant la passe. L'écart est `verrou`, le journal porte `verrou`, et aucun statut n'est posé. Si la pose est appelée en prod, elle refuse aussi : journal `statut_refus`, aucun appel de forge.

Une pose refusée par la forge journalise `statut_permission` et s'arrête. Une pose indisponible est retentée au plus trois fois, puis le journal porte `statut_retry`. Le code de sortie ne change pas. Le journal ne reprend ni jeton, ni adresse, ni message de la forge.

La pose ne déploie pas et ne fusionne pas. Elle n'ajoute pas de variable d'environnement. `--lancer` reste absent par défaut.
