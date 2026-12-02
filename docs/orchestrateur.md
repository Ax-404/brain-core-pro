# Orchestrateur (`brain_core.orchestrateur`)

Un tick consomme la lecture déjà faite. Il ne relance pas la boucle de cinq minutes et n'attend pas entre deux lectures.

## 1. Origine du cycle

`Orchestrateur.tick(cycle)` consomme un `CycleReading` déjà produit. Sans cycle, `tick()` appelle `read_once` une seule fois, avec la forge et l'horloge injectées. `run_periodic_reading` n'est pas appelé.

## 2. Arrêt

Un cycle arrêté, une issue qui porte `brain/stop`, ou une erreur de lecture produit un tick `halted`. L'adaptateur n'est pas appelé. Aucune mission n'est choisie pendant ce tick. Une mission déjà active reste en mémoire, sans être relancée.

## 3. Une seule boucle

Le tick avance une seule boucle non terminée. Les quatre étapes sont l'autorisation, l'exécution, la vérification et la clôture.

Sans mission éligible et sans boucle ouverte, le tick est `inactive`.

S'il n'y a pas de boucle ouverte, la mission éligible au plus petit numéro d'issue ouvre la boucle. `begin` pose l'autorisation et n'appelle pas l'adaptateur. Les autres missions éligibles attendent, dans l'ordre croissant des numéros. Une proposition et un refus ne sont pas des missions actives. Ce tick est `held`.

Au tick suivant, si la mission est encore éligible, `advance` avance d'une étape. L'adaptateur n'est appelé qu'à l'exécution. Les ticks suivants passent à la vérification, puis à la clôture. Une mission au numéro plus petit apparue entre-temps attend.

Si la boucle est ouverte et que la mission n'est plus éligible, le tick la garde (`held`). Une mission au numéro plus petit ne la remplace pas. L'adaptateur n'est pas appelé.

La clôture est refusée sans vérification. Elle ne ferme pas l'issue et la vérification n'est pas marquée passée. La boucle se termine : la mission est libérée, et le tick suivant peut ouvrir l'issue éligible suivante. Une clôture qui a une vérification termine aussi la boucle, et elle ne ferme pas l'issue non plus.

## 4. Adaptateur

L'exécution passe par l'adaptateur des contrats, injecté au constructeur. Sans adaptateur, `NullExecutionAdapter` est utilisé. Il n'est appelé qu'à l'exécution. La demande porte la mission telle qu'elle a été lue, une branche `mission/{numéro}` et la branche de base fournie (`main` par défaut). Le titre et le corps ne sont pas lus comme des ordres et ne deviennent pas le nom de la branche.

## 5. Ce que le tick ne fait pas

Le tick ne fusionne pas, ne déploie pas, n'ajoute pas de commentaire et ne ferme pas d'issue. La clôture est refusée sans vérification et ne ferme pas l'issue. Il n'ouvre aucun serveur et n'écrit rien sur la forge.
