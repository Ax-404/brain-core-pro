# Contrat de la couche forge

Ce document décrit le contrat de `brain_core.forge`. Cette couche encapsule les interactions avec la forge principale (GitHub) et la forge de secours (Gitea), sans aucun appel réseau par défaut et sans bascule automatique.

## 1. Interface (`brain_core.forge.ports`)

Le protocole `Forge` expose exactement cinq opérations :

- `list_issues(state="open", labels=None)`
- `get_issue(number)`
- `create_issue(title, body, labels=())`
- `add_comment(issue_number, body)`
- `open_pull_request(title, body, head, base)`

Règles de sécurité du port :

- `open_pull_request` refuse toute demande dont la branche de tête (`head`) est égale à la branche de base (`base`), ou dont l'une des branches est vide.
- Il n'existe aucune méthode pour écrire un fichier ou modifier une référence directement sur la branche par défaut.

## 2. Forge active (`brain_core.forge.active`)

La fonction `get_active_forge` lit la variable d'environnement `FORGE_ACTIVE`.

- Valeurs acceptées : `github` (valeur par défaut si la variable est absente) ou `gitea`.
- Toute autre valeur est rejetée par une erreur.
- Aucune fonction de bascule automatique n'existe dans le code. Le passage sur le secours est manuel et exige un accord écrit du propriétaire.

## 3. Les deux adaptateurs

### GitHub (`brain_core.forge.github`)

`GitHubForge` implémente le protocole `Forge` en déléguant chaque requête à un transport callable injecté.

- Aucun appel réseau n'est effectué par défaut.
- Le jeton d'installation est utilisé lorsque `GITHUB_APP_ID`, `GITHUB_APP_INSTALLATION_ID` et `GITHUB_APP_PRIVATE_KEY_PATH` sont tous présents (obsolète 2026-12-07 : le démarrage de `brain-lecture` ignorait ces variables et exigeait un jeton). Les lectures et le statut passent par ce jeton. Le fichier de clé doit être un fichier régulier dont les permissions ne dépassent pas `0600`. Une clé illisible ou trop exposée arrête l'appel, sans repli. (obsolète 2026-12-07 : sans jeton, le démarrage refuse, sortie 2, sans réseau ; avec un jeton, la clé n'est pas utilisée et le jeton sert.)
- Si l'une de ces variables manque, l'appel reprend le jeton actuel : l'argument de l'adaptateur, sinon `GITHUB_TOKEN`, lu au moment de l'appel. Un avertissement est journalisé, sans valeur.
- Sans jeton, une clé absente, illisible ou trop exposée refuse le démarrage, sortie 2, sans réseau. Avec un jeton, cette clé n'est pas lue et le jeton sert. Aucun échange d'installation n'a lieu.
- Aucune de ces variables n'a de valeur dans le dépôt. Le jeton, le JWT et la clé ne sont ni journalisés ni affichés dans la représentation des objets ou des requêtes.

### Gitea (`brain_core.forge.gitea`)

`GiteaBackupForge` et les fonctions `interpret_gitea_issue` / `interpret_gitea_comment` constituent un adaptateur pur sans appel réseau : ils interprètent uniquement des objets déjà lus.

- Une pull request côté secours est représentée par une issue portant l'étiquette `github/pull-request` accompagnée d'une ligne de métadonnées PR valide.
- `open_pull_request` signale explicitement qu'une vraie pull request ne peut pas être créée sur un miroir de secours.

## 4. Clé de synchronisation et métadonnées (`brain_core.forge.sync_key`)

L'analyse est stricte. Une clé n'est considérée comme fiable que si deux conditions cumulatives sont réunies :

1. L'auteur côté forge de secours est exactement `github-sync`.
2. La clé occupe exactement la première ligne du texte.

Dans tout autre cas, la clé est ignorée.

Formats acceptés :

- Issue (première ligne uniquement) :
  ```text
  <!-- github-sync:issue=42;type=issue;author=Ax-404 -->
  <!-- github-sync:issue=43;type=pull-request;author=alice-test -->
  ```
  Types autorisés : `issue` ou `pull-request`.

- Commentaire (première ligne uniquement) :
  ```text
  <!-- github-sync:comment=9001;kind=comment;issue=42;author=Ax-404 -->
  <!-- github-sync:comment=9002;kind=review-comment;issue=43;author=bob-test -->
  ```
  Types (`kind`) autorisés : `comment` ou `review-comment`.

- Métadonnées de pull request (ligne séparée, auteur côté secours `github-sync`) :
  ```text
  <!-- github-sync:pr;base=main;head=feat/exemple;state=open;sha=0123456789abcdef0123456789abcdef01234567 -->
  ```
  États autorisés : `open`, `closed`, `merged`. Le champ `sha` comporte exactement 40 caractères hexadécimaux.

**Note sur la convention locale** : la ponctuation exacte de cette ligne de métadonnées de PR (`;`, `=`, préfixe `github-sync:pr`) est une convention propre à ce dépôt. Les quatre champs (`base`, branche source `head`, état `state`, commit de tête `sha`) proviennent de l'exploitant, mais la ponctuation exacte n'a pas été relue sur un exemple réel.

## 5. Filtre d'auteur (`brain_core.forge.author`)

Le filtre s'applique aux deux forges avec un login autorisé configurable (par défaut `Ax-404`) :

- Sur `github` : l'auteur comparé est directement l'auteur de l'issue ou du commentaire.
- Sur `gitea` (secours) : si une clé de synchronisation fiable est présente, le login comparé est le champ `author=` de la clé ; sinon, c'est l'auteur de la forge de secours.

Tout autre auteur est refusé et ne part pas vers un agent.

Le filtre codé dans cette couche est le login d'auteur ; l'étiquette `brain/mission-go` est consignée, mais le compte qui l'a posée n'est pas dans la charge copiée, donc elle n'ouvre pas le passage à elle seule.

## 6. Correspondance d'issues (`brain_core.forge.mapping`)

Les numéros d'issues ne sont jamais recopiés d'une forge à l'autre, car les séquences numériques des deux forges divergent.

La correspondance retourne uniquement le numéro GitHub lu dans la clé de synchronisation fiable, ou `None` si aucune clé fiable n'est présente.

## 7. Dépôt autorisé au démarrage

`BRAIN_PROJECT_ENV` vaut `staging` si elle est absente ou vide, et `prod` si elle vaut `prod`.

En `staging`, la commande lit `BRAIN_ALLOWED_REPOSITORIES` avant tout appel de forge. La valeur est une liste de dépôts `owner/name`, séparés par des virgules. Le dépôt visé est celui de la commande : arguments, puis `BRAIN_GITHUB_OWNER` et `BRAIN_GITHUB_REPOSITORY`. Il doit figurer dans la liste. Une liste absente, vide ou mal formée arrête le démarrage, code de sortie 2. Le journal porte un seul code : `absent`, `empty`, `malformed` ou `refused`. Il ne recopie ni la liste, ni le propriétaire, ni le dépôt.

En `prod`, cette liste n'est pas lue. Le démarrage n'en a pas besoin.

`brain-lecture` accepte au démarrage un jeton, argument ou `GITHUB_TOKEN` non vide, ou une configuration d'application complète. Les trois variables `GITHUB_APP_ID`, `GITHUB_APP_INSTALLATION_ID` et `GITHUB_APP_PRIVATE_KEY_PATH` sont non vides, et le fichier de clé est un fichier régulier lisible dont les permissions sont au plus `0600`. `0400` passe. `0644` refuse. Une variable manquante ou vide, une clé absente, illisible ou trop ouverte, sans jeton, arrête le démarrage, code 2, sans appel réseau. Si cette configuration est incomplète et qu'un jeton est fourni, le jeton reste le repli et le démarrage n'est pas refusé. L'appel garde l'ordre déjà écrit : jeton d'installation, puis jeton.

La commande `recette` lit aussi `BRAIN_RECETTE_REPOSITORY`. Cette variable doit être égale au dépôt cible, et ce dépôt doit figurer dans `BRAIN_ALLOWED_REPOSITORIES`. (obsolète 2026-12-07 : elle nomme le dépôt de test, jamais le dépôt réel.) En `prod`, la commande refuse avant toute lecture ou écriture. Le verdict porte `verrou`. Aucune valeur n'est recopiée. La tête d'une demande n'est pas réécrite par la remise : le correctif d'état ne change pas le SHA, et une différence reste l'écart `tete`.

`BRAIN_RECETTE_TOKEN` est le seul jeton de la passe. `BRAIN_RECETTE_SHA` est le SHA du code testé, écrit dans le verdict. `recette-publier` lit ce verdict et pose `brain-pro-ci/recette` sur `BRAIN_GITHUB_OWNER`/`BRAIN_GITHUB_REPOSITORY`, avec les identifiants qui posent déjà les statuts. Ceux de la passe ne sont pas repris. `BRAIN_RECETTE_REPOSITORY` ne nomme pas ce dépôt. `prod`, un écart, un verdict illisible ou falsifiable, ou un SHA qui n'est pas la tête de `main`, refuse la pose. Aucun jeton n'est journalisé.

`GITHUB_APP_ID`, `GITHUB_APP_INSTALLATION_ID` et `GITHUB_APP_PRIVATE_KEY_PATH` restent les trois noms du jeton d'installation. Aucune valeur de ces variables n'est écrite dans le dépôt.

## 8. Retour depuis le secours (`brain_core.forge.return_copy`)

À partir d'issues du secours déjà interprétées (et d'éventuelles propositions de commits réalisés pendant l'usage du secours), `build_return_plan` produit un plan purement descriptif (`ReturnPlan`) contenant :

- Des actions `RecreateIssueAction` pour recréer les issues sur GitHub en conservant leur clé de synchronisation dans le texte afin de préserver la correspondance.
- Des actions `OpenPullRequestAction` pour proposer les commits et pull requests via une branche de tête strictement différente de la branche de base.

Aucune action d'écriture directe sur la branche par défaut n'existe dans le plan. La fonction `apply_return_plan` exécute ce plan en n'appelant que `create_issue` et `open_pull_request` du port `Forge`.
