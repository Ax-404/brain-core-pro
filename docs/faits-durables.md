# Faits durables

Ce document consigne les faits durables du dépôt. Il doit être complété sans effacer les entrées existantes.

- Dépôt public. Aucun secret, jeton, IP, nom d'hôte, nom de machine, chemin privé, nom de client ou de projet extérieur, y compris dans les docs, exemples et tests.
- Les missions écrites dans les issues sont publiques.
- Une seule forge active à la fois. GitHub est la forge principale. L'autre forge est le secours. La bascule est manuelle et seulement après un oui écrit du propriétaire. Le programme ne bascule pas tout seul.
- Le filtre d'auteur s'applique aux deux forges. Le login autorisé par défaut est `Ax-404`. Tout autre auteur ne part pas vers un agent.
- Étiquettes : `brain/mission-go` autorise le travail ; `brain/proposition` est une proposition qui attend le propriétaire.
- Correspondance d'issues uniquement par la clé dans le texte. Les numéros des deux forges diffèrent.
- Retour depuis le secours : recréer les issues et reproposer les commits en pull request. Jamais d'écriture directe sur la branche par défaut.
- La copie continue à sens unique vers le secours n'est pas dans ce dépôt.
- Fichiers de gouvernance, fusionnés seulement par le propriétaire : `docs/faits-durables.md`, `docs/politique-autonomie.yml`, `docs/routage-runtime.yml`, `docs/regles-anti-slop.yml`, `pyproject.toml`, `scripts/ci/`, `.github/workflows/`.
- Identité de commit de ce dépôt : `brain-pro-dev-bot[bot] <362340953+brain-pro-dev-bot[bot]@users.noreply.github.com>`. Travail par branche et pull request seulement.
- Harnais par défaut : Cursor, remplaçable sur l'issue. Pas de code de harnais dans cette PR.
- Contrats de la boucle (`brain_core.contracts`) : coupe-circuit `brain/stop`, contrôle de fusion exigé `brain-pro-ci/verification` avec approbation explicite du propriétaire, garde-fou de déploiement refusant par défaut sans staging validé et oui explicite du propriétaire, preuve de clôture sans fermeture automatique, et adaptateur d'exécution neutre avec implémentation nulle.
- Persistance PostgreSQL (`brain_core.persistence`) : base dédiée sans donnée importée ni base partagée décrite, migrations SQL réversibles numérotées à partir de `0001`, connexion configurée par `BRAIN_CORE_DATABASE_URL` sans appel réseau à l'importation, et dépôt paramétré sans fermeture automatique d'issue.
- Autonomie (`brain_core.autonomy`) : paliers `A0`, `A1`, `A2` et `A3`, départ en `A0`, palier effectif égal au plus bas entre la politique, l'incident et le coupe-circuit, aucune fusion automatique, aucun agent ne fusionne, preuves obligatoirement référencées, montée non automatique possible seulement après 10 fusions et 3 jours d'observation réunis et seulement par une pull request de gouvernance séparée, baisse automatique tant qu'un incident est actif, lancement de mission maintenu en `A0`, preuve « staging validé » exigée avant une mise en production sans remplacer le oui écrit du propriétaire, et aucun webhook.
- Lecture périodique (`brain_core.lecture`) : les issues ouvertes sont lues toutes les 5 minutes, durée injectée, uniquement par `list_issues` et `get_issue` du port de forge déjà présent, sans nouveau client, sans webhook, sans serveur HTTP et sans écoute entrante. Une issue ouverte `brain/stop`, ou une erreur de lecture, arrête la boucle. Le texte d'une issue est une donnée et non un ordre. Sans `brain/mission-go`, la lecture refuse. `brain/proposition` attend et n'est pas une mission. La qualification réutilise `evaluate_mission`.
