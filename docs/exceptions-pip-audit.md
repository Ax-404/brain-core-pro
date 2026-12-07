# Exceptions pip-audit

L'audit examine l'environnement installé par `pip install -e ".[dev]"`.
Chaque identifiant du tableau est transmis à `pip-audit` par `--ignore-vuln`.
Une vulnérabilité absente de ce tableau n'est pas ignorée. Sans ligne de donnée, aucune option `--ignore-vuln` n'est ajoutée.

Le projet installé en édition n'est pas un paquet publié. Il est retiré de l'inventaire avant l'audit. Ce retrait n'est pas une vulnérabilité ignorée. Tout autre paquet non épinglé arrête l'audit. L'option `--strict` refuse un paquet qui ne peut pas être audité. L'option `--no-deps` garde les versions installées et ne recalcule pas un autre arbre.

| ID | Paquet | Raison | Réexamen |
| --- | --- | --- | --- |
