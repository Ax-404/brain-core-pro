# Orchestrateur (`brain_core.orchestrateur`)

Un tick consomme la lecture déjà faite. Il ne relance pas la boucle de cinq minutes et n'attend pas entre deux lectures.

## 1. Origine du cycle

`Orchestrateur.tick(cycle)` consomme un `CycleReading` déjà produit. Sans cycle, `tick()` appelle `read_once` une seule fois, avec la forge et l'horloge injectées. `run_periodic_reading` n'est pas appelé.

## 2. Arrêt

Un cycle arrêté, une issue qui porte `brain/stop`, ou une erreur de lecture produit un tick `halted`. L'adaptateur n'est pas appelé. Aucune mission n'est choisie pendant ce tick. Une mission déjà active reste en mémoire, sans être relancée.

## 3. Une seule boucle

Le tick avance une seule boucle non terminée. Les quatre étapes sont l'autorisation, l'exécution, la vérification et la clôture.

Sans mission éligible et sans boucle ouverte, le tick est `inactive`.

S'il n'y a pas de boucle ouverte, la mission éligible au plus petit numéro que le garde-fou de relance autorise ouvre la boucle. Un refus passe au numéro suivant. Un plafond atteint n'ouvre rien. `begin` pose l'autorisation et n'appelle pas l'adaptateur. Les autres missions éligibles attendent, dans l'ordre croissant des numéros. Une proposition et un refus ne sont pas des missions actives. Ce tick est `held`.

Au tick suivant, si la mission est encore éligible, `advance` avance d'une étape. L'adaptateur n'est appelé qu'à l'exécution. Les ticks suivants passent à la vérification, puis à la clôture. Une mission au numéro plus petit apparue entre-temps attend.

Si la boucle est ouverte et que la mission n'est plus éligible, le tick la garde (`held`). Une mission au numéro plus petit ne la remplace pas. L'adaptateur n'est pas appelé.

La clôture est refusée sans vérification. Elle ne ferme pas l'issue et la vérification n'est pas marquée passée. La boucle se termine : la mission est libérée, et le tick suivant peut ouvrir l'issue éligible suivante. Une clôture qui a une vérification termine aussi la boucle, et elle ne ferme pas l'issue non plus.

## 4. Adaptateur

L'exécution passe par l'adaptateur des contrats, injecté au constructeur. Sans adaptateur, `NullExecutionAdapter` est utilisé. Il n'est appelé qu'à l'exécution. La demande porte la mission telle qu'elle a été lue, une branche `mission/{numéro}` et la branche de base fournie (`main` par défaut). Le titre et le corps ne sont pas lus comme des ordres et ne deviennent pas le nom de la branche.

## 5. Garde-fou de relance

Au plus un lancement par issue tant qu'aucun événement humain n'est survenu depuis le dernier lancement enregistré pour cette issue. Un événement humain est un acteur déjà nommé dans la charge lue par `get_issue` : auteur de l'issue (`created_at`), auteur d'un commentaire (`created_at` du commentaire) ou auteur d'un changement (`closed_by` avec `closed_at`, ou `actor` sur un événement). Il compte seulement si ce login n'est pas le service `brain-pro-dev-bot[bot]` et si son horodatage est strictement postérieur au dernier lancement. `updated_at` seul ne suffit pas. Un changement de titre, de corps, d'étiquette ou d'état sans cet horodatage ne rouvre pas. Une issue qui reste simplement ouverte n'est pas un événement humain.

Deux lancements de la même issue sont aussi séparés par un délai minimal. `BRAIN_RELAUNCH_MIN_SECONDS` vaut 21600 secondes lorsque la variable est absente ou vide. Le plafond `BRAIN_RELAUNCH_DAILY_CAP` vaut 3 lancements par jour UTC, toutes issues confondues, lorsque la variable est absente ou vide. Le jour est le jour UTC. Zéro, une valeur négative ou le mot « illimité » est refusé : la commande s'arrête avant de lancer. Aucun drapeau ne désactive le plafond. Le relever exige une valeur explicite.

Chaque lancement, chaque refus et chaque arrêt est tracé : raison, issue, horodatage, et l'instantané qui sert à reconnaître l'événement humain. La trace est en base lorsque la connexion est ouverte, et elle survit au redémarrage du processus. Le dernier lancement est la première ligne `recorded_at` décroissante. Le même essai ne lance pas deux fois et n'augmente pas le compteur. Deux passages simultanés prennent le verrou de la transaction : un seul lancement est enregistré.

Le journal applicatif dit le démarrage (délai, plafond, fuseau UTC), la décision (lancer, refuser ou arrêter, avec la raison et le numéro d'issue) et l'erreur de trace. Sans base, la commande refuse le lancement (`sans_base`) et la lecture continue. Il ne contient ni secret, ni jeton, ni adresse, ni chemin, ni nom de machine, ni corps d'issue.

Note d'étude, sans mise en œuvre (obsolète 2026-12-03) : un retour d'événements par poll du miroir Gitea pro, avec un adaptateur Forge Gitea et sans écoute entrante, permettrait de nommer l'auteur d'un commentaire et d'écarter explicitement celui du service. À étudier ensuite (obsolète 2026-12-03).

## 6. Journal de cycle

Chaque cycle de `brain-lecture` écrit, sur le logger `brain_core.cycle_journal`, une ligne JSON par issue évaluée puis une ligne `kind` `summary`. Une demande vérifiée ou fusionnée n'est plus relancée. Les autres décisions de lancement restent celles du garde-fou. Les refus se lisent dans ces lignes.

Une ligne `kind` `issue` porte `ts` en UTC, `cycle`, `repository`, `issue`, `decision` (`launch`, `refuse` ou `wait`), `reason`, `launches_today` et `next_launch_at`. Les motifs stables sont `min_interval` (`delai_non_ecoule`), `daily_cap` (`plafond_journalier`), `no_database` (`sans_base`), `no_human_event` (`sans_evenement_humain`), `first_launch` (`premier`), `human_event` (`evenement_humain`), `already_running`, `policy`, `verified`, `merged` et `brief_incomplet`. Le motif `plafond_corrections` refuse une relance de correction au-delà du compteur de la section 9. La synthèse porte `seen`, `launched`, `refused` et `waiting`. Une ligne `kind` `status` porte `pull`, `sha`, `decision` (`pose`, `refus`, `attente` ou `echec`), `reason` et `context` `brain-pro-ci/verification`. Les lignes ne contiennent ni titre, ni corps, ni jeton, ni adresse, ni hôte.

Le corps n'est un brief que s'il porte, dans cet ordre, les trois lignes exactes `### OBJECTIF`, `### FINI QUAND` et `### JAMAIS`, sans espace avant ni après. Le texte d'une section va de la ligne suivante jusqu'au titre suivant, ou jusqu'à la fin. Les blancs de tête et de fin sont ignorés. Les trois textes sont obligatoires et non vides. Un titre manquant, répété, placé dans un autre ordre ou écrit dans une autre casse, un texte vide, ou une issue sans corps, refusent le lancement avant tout démarrage. Le motif `brief_incomplet` est écrit dans le journal de cycle et dans la trace du garde-fou. Aucune étiquette ni commentaire n'est posé. Le brief envoyé à l'agent commence par « Oui chef » et lui demande de reformuler l'objectif, le critère de fin et les interdits avant de coder. Le Brain n'écrit pas ce texte sur la forge.

## 7. Sondage des événements

Si un adaptateur est fourni, un appel sortant lit les événements avant le tick, puis pendant l'attente à chaque échéance de `BRAIN_POLL_INTERVAL_SECONDS`. Il n'y a pas d'écoute entrante. Le curseur (`since` ou ETag) et les identifiants acceptés sont en base quand la connexion est ouverte. Sans connexion, rien n'est demandé et la ligne dit `no_database`.

`BRAIN_POLL_INTERVAL_SECONDS` vaut 60 si la variable est absente, au plus 86400. `BRAIN_POLL_BACKOFF_SECONDS` vaut 30, doublé jusqu'à 900 sur 429, 5xx, 401 et 403. Le curseur n'avance pas alors. Zéro, une valeur négative ou « illimité » arrête la commande. Les événements sont un push, une demande fusionnée ou fermée, un commentaire et un statut CI. Le lien d'issue est `mission/{numéro}`. Le texte n'est pas une instruction. Un identifiant déjà vu ne change rien. Un push plus récent retire une vérification. Une fusion reste. L'issue n'est pas fermée.

GitHub réutilise le transport injecté. Les demandes sont triées par mise à jour décroissante et par numéro de page. Le curseur écarte les plus anciennes : un push récent est lu même s'il est hors des plus vieilles demandes. Le paramètre `since` n'est pas envoyé sur cette liste. Gitea n'est construit que si `FORGE_ACTIVE` vaut `gitea` et que `BRAIN_FORGE_URL` et `BRAIN_FORGE_TOKEN` sont présents. L'adresse est `https`, sans jeton. Une page compte au plus 160 objets et un passage au plus 5 pages. Le journal `kind` `event` ne porte que des identifiants et des codes. Le processus se réveille pour sonder sans attendre la fin du cycle de lecture. Le lancement reste sur ce cycle.

## 8. Ce que le tick ne fait pas

Le tick ne fusionne pas, ne déploie pas, n'ajoute pas de commentaire et ne ferme pas d'issue. La clôture est refusée sans vérification et ne ferme pas l'issue. Il n'ouvre aucun serveur et n'écrit rien sur la forge. Le passage de staging à la production, l'environnement courant `staging` ou `prod`, et les codes déjà constatés sont décrits dans `docs/promotion.md`. Le tick n'en exécute aucune étape. `deploys` reste faux.

## 9. Plafond des corrections automatiques

Un échec de tests (`decision` `echec`, `reason` `failure`) ou un échec de recette compte une tentative de correction automatique. Le compteur est distinct pour une issue et pour une demande. Il est en base, migration `0010_correction_ceiling`. La montée crée `correction_counter` et `correction_attempt`. Elle ne modifie pas les tables déjà présentes. Le retour arrière est le script de descente de cette migration : il retire seulement ces deux tables.

Deux tentatives laissent encore une relance possible. Au-delà, la relance est refusée. Le motif stable est `plafond_corrections`. Le journal `brain_core.corrections` écrit une ligne `event=alerte reason=plafond_corrections`. Cette ligne ne porte ni secret, ni titre, ni corps. Le port d'alerte est neutre : l'implémentation fournie écrit cette ligne et n'ouvre aucun envoi réseau. Un autre programme peut remplacer le port.

Seul un événement humain au sens de la section 5 remet le compteur à zéro. L'acteur est nommé par la forge. Il est différent de `brain-pro-dev-bot[bot]` et de toute identité d'agent : un login qui se termine par `[bot]`, ou `cursor-agent`. L'horodatage est strictement postérieur à la dernière tentative. Un commentaire ou un changement fait par un humain compte. Aucun commit ne remet le compteur à zéro.

`BRAIN_RELAUNCH_MIN_SECONDS` reste 21600 secondes lorsque la variable est absente ou vide. `BRAIN_RELAUNCH_DAILY_CAP` reste 3. Ces deux limites ne sont pas relâchées. Aucune variable nouvelle n'est lue pour ce compteur. Le vrai lancement d'agent reste désactivé sans `--lancer`.

## 10. Disjoncteur

`brain-lecture` appelle le coupe-circuit déjà présent. Trois échecs consécutifs d'exécution, y compris un refus du harnais, l'ouvrent. Ouvert, le tick continue et la lecture continue, mais aucun nouveau lancement n'est autorisé. Une boucle déjà ouverte va jusqu'au bout. `brain/stop` arrête toujours le tick. Le délai minimal et le plafond journalier sont encore évalués lorsqu'un lancement est admis.

L'intervalle de lecture déjà injecté écoulé, l'état devient demi-ouvert. Un seul essai est alors possible, et seulement si le garde-fou l'autorise. Un succès referme. Un échec rouvre. Le journal `brain_core.disjoncteur` écrit `event=disjoncteur` à chaque transition, avec `etat=ouvert`, `etat=fermé` ou `etat=demi-ouvert`. Cette ligne ne porte ni secret, ni jeton, ni adresse. L'état reste dans le processus et repart fermé au redémarrage. Aucune variable nouvelle.
