# Orchestrateur (`brain_core.orchestrateur`)

Un tick consomme la lecture déjà faite. Il ne relance pas la boucle de cinq minutes et n'attend pas entre deux lectures.

## 1. Origine du cycle

`Orchestrateur.tick(cycle)` consomme un `CycleReading` déjà produit. Sans cycle, `tick()` appelle `read_once` une seule fois, avec la forge et l'horloge injectées. `run_periodic_reading` n'est pas appelé.

## 2. Arrêt

Un cycle arrêté, une issue qui porte `brain/stop`, ou une erreur de lecture produit un tick `halted`. L'adaptateur n'est pas appelé. Aucune mission n'est choisie pendant ce tick. Une mission déjà active reste en mémoire, sans être relancée.

## 3. Une seule mission active

Sans mission éligible, le tick est `inactive`.

S'il n'y a pas de mission active, la mission éligible au plus petit numéro d'issue devient active pour ce tick. Les autres missions éligibles attendent, dans l'ordre croissant des numéros. Une proposition et un refus ne sont pas des missions actives.

Au tick suivant, la même mission, si elle est encore éligible, reste active et n'est pas renvoyée à l'adaptateur. Une mission au numéro plus petit apparue entre-temps attend. Si la mission active n'est plus éligible, la plus petite mission encore éligible prend sa place.

## 4. Adaptateur

L'exécution passe par l'adaptateur des contrats, injecté au constructeur. Sans adaptateur, `NullExecutionAdapter` est utilisé. La demande porte la mission telle qu'elle a été lue, une branche `mission/{numéro}` et la branche de base fournie (`main` par défaut). Le titre et le corps ne sont pas lus comme des ordres et ne deviennent pas le nom de la branche.

## 5. Ce que le tick ne fait pas

Le tick ne fusionne pas, ne déploie pas, n'ajoute pas de commentaire et ne ferme pas d'issue. Il ne fabrique pas de preuve de clôture : la clôture reste dans les contrats et exige une vérification. Il n'ouvre aucun serveur et n'écrit rien sur la forge.
