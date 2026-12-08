# Plan de sécurité par les machines

Principe : Axel valide l'intention (brief et critères d'acceptation) avant, et le résultat (recette ou démonstration) après. La sécurité vient des machines, pas d'une revue humaine systématique du diff.

## L0 — en vigueur

Axel valide l'intention avant le travail (brief + critères d'acceptation) et le résultat après (recette ou démonstration). Aucune autre couche L1–L4 n'est encore exigée pour fusionner.

## L1 à L4 — PRs à venir

Seule la règle L0 est en vigueur. Les couches suivantes sont planifiées comme pull requests de gouvernance distinctes, non livrées ici.

### L1 — tests d'acceptation

Des tests d'acceptation sont écrits depuis le brief par un agent distinct du codeur, avant le code. Le codeur ne peut pas les modifier.

### L2 — garde-fous sur le diff

Des garde-fous se déclenchent selon le contenu du diff. Une pull request n'est adressée à Axel que si elle touche l'argent, des données personnelles, la sécurité ou l'authentification, des migrations, une publication externe, ou la gouvernance.

### L3 — revue par un modèle distinct

Une revue est faite par un modèle différent de l'auteur, et cette séparation est vérifiée en intégration continue.

### L4 — mesures et paliers

Le temps Axel par mission et les retours arrière sont mesurés dans `cycle_journal` pour décider des paliers `A0` à `A3`.
