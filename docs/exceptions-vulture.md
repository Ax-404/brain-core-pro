# Exceptions vulture

Le contrôle `scripts/ci/vulture_check.py` exécute vulture sur `src` et `scripts`
avec un seuil de confiance de 80. Chaque ligne du tableau est une entrée
volontairement conservée malgré un signal vulture. Une absence de ligne de
donnée n'ignore aucun signal. Chaque entrée porte une raison et une date de
réexamen.

| Symbole | Fichier | Raison | Réexamen |
| --- | --- | --- | --- |
