# Harnais (`brain_core.harnais`)

Le harnais exécute une mission déjà qualifiée. Il s'injecte dans l'orchestrateur à la place de l'adaptateur nul, sans changer les règles du tick.

## 1. Port

Le port expose trois opérations : démarrer, interroger, annuler. Le domaine porte un runtime, une tâche, une autorisation et un résultat. Il ne nomme pas d'outil, de machine ni d'hôte. L'identifiant de runtime est opaque. L'autorisation est injectée et sa représentation ne montre pas le jeton.

## 2. Choix du harnais

Sans étiquette, l'identifiant est `cursor`, la valeur de `harnais_par_defaut`. Une étiquette `brain/harness-<identifiant>` remplace ce défaut lorsqu'elle désigne un identifiant connu. Un identifiant inconnu, une étiquette vide ou deux étiquettes de harnais refusent la demande avant tout démarrage. Le titre et le corps ne sont pas lus pour ce choix. Le registre et le quota sont lus avant start.

## 3. Adaptateur d'exécution

`HarnessExecutionAdapter` implémente le port d'exécution des contrats. `execute` construit la tâche, appelle `start`, puis `query`. Tant que le passage est en création ou en cours, la boucle reste ouverte : la lecture suivante interroge le même identifiant, sans créer une deuxième tâche ni envoyer de suivi. Le tick n'attend pas. Un arrêt réel n'est pas une tâche encore en cours. `cancel` reste disponible sur le port et n'est pas appelé par `execute`. Le transport est injecté. Les tests ne passent pas par le réseau.

## 4. Modèle

Tant que le crédit est limité, une issue qui porte la marque `brain/difficile` demande pour l'auteur le profil `grok-4.7`, le contexte `256k`, l'effort `high` et le mode rapide désactivé. Sans cette marque, l'auteur demande le profil `default`. Le titre et le corps ne choisissent pas le modèle. Si le crédit n'est pas limité, la demande de l'auteur reste `default`.

Le relecteur est une tâche distincte, sans profil et sans modèle. Le résultat d'exécution rendu à l'orchestrateur ne reprend ni le profil, ni le contexte, ni l'effort.

## 5. Ce que le harnais ne fait pas

Il ne fusionne pas, ne déploie pas, n'ajoute pas de commentaire et ne ferme pas d'issue. Il ne fabrique pas de vérification de clôture. Il n'ouvre pas de serveur et n'ajoute pas de client de forge.
