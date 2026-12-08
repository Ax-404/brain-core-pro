# Plan de sécurité par les machines

Principe : Axel valide l'intention (brief et critères d'acceptation) avant, et le résultat (recette ou démonstration) après. La sécurité vient des machines, pas d'une revue humaine systématique du diff.

## L0 — en vigueur

Axel valide l'intention avant le travail (brief + critères d'acceptation) et le résultat après (recette ou démonstration).

## L1 — en vigueur

Les tests d'acceptation d'une mission viennent du brief. Ils sont écrits avant le code, par un agent distinct du codeur. Le contrat de mission déclare le chemin `tests/acceptance/<mission>/`. Une pull request de codeur qui modifie, supprime ou affaiblit ces tests fait échouer le contrôle : tout diff sur ce chemin, qu'un fichier soit ajouté, modifié ou supprimé. La seule exception explicite est un chemin de gouvernance, listé dans `docs/gouvernance.yml`.

## L2 — en vigueur

Une étape d'intégration classe les fichiers et les hunks changés en six zones : argent, données perso, sécu/auth, migrations, publication externe, gouvernance. Le mapping zone vers motif est `docs/zones-diff.yml`, à côté de `docs/gouvernance.yml`. La zone gouvernance reprend cette liste unique et ne la duplique pas. Si une zone est touchée, le résultat du contrôle est `revue d'Axel requise`, avec le résumé des zones et des fichiers. Sinon, rien n'est demandé.

## L3 à L4 — PRs à venir

L0, L1 et L2 sont en vigueur. Les couches suivantes sont planifiées comme pull requests de gouvernance distinctes, non livrées ici.

### L3 — revue par un modèle distinct

Une revue est faite par un modèle différent de l'auteur, et cette séparation est vérifiée en intégration continue.

### L4 — mesures et paliers

Le temps Axel par mission et les retours arrière sont mesurés dans `cycle_journal` pour décider des paliers `A0` à `A3`.
