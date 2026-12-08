# Glossaire

Vocabulaire d'arrêt. Les trois notions sont distinctes.

## Arrêt manuel

`brain/stop` est l'étiquette d'arrêt manuel. Une issue ouverte qui la porte arrête la boucle de lecture. Ce n'est ni l'interrupteur ni le disjoncteur.

## Interrupteur

Classe `Interrupteur` dans `src/brain_core/autonomy/circuit.py`. Enclenché, il impose le palier `A0` et exige une référence opaque. Au repos, il n'ajoute pas de contrainte. Ancien nom de classe : `CircuitBreaker`. Renommage de vocabulaire seulement : le comportement ne change pas.

## Disjoncteur

Module `src/brain_core/disjoncteur.py`. Arrêt automatique après des échecs consécutifs d'exécution. Il enclenche l'interrupteur, refuse les nouveaux lancements, et laisse la lecture et le tick continuer. Introduit avec la demande #65.
