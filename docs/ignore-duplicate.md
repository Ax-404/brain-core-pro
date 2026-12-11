# Note sur ignore duplicate

L'expression « ignore duplicate » n'est pas un symbole du code. Elle est seulement dans `docs/plan-securite-machine.md` et dans deux puces obsolètes de `docs/faits-durables.md`. Aucun incident daté, aucun journal d'exploitation, aucun hôte n'est dans le dépôt.

Les lectures suivantes sont des hypothèses sur des oublis déjà écrits. Chaque oracle rejoue le code sur un jeu fabriqué du dépôt `exemple/depot` : la même clé deux fois, le second exemplaire avec un contenu différent, puis une clé différente. Le classement est proposé. Axel décide. Aucun correctif n'est appliqué.

## Insertion poll_event

Hypothèse. `PostgresPollStore.save` insère chaque événement avec `ON CONFLICT (repository, forge, event_id) DO NOTHING`. Le code ne lit pas le résultat de l'insertion.

Jeu. Forge `github`. L'empreinte est une lettre fabriquée, répétée quarante fois, forme exigée par la colonne.

1. Clé `cle-a`, kind `push`, code `ok`, lettre `a`.
2. Clé `cle-a`, kind `comment`, code `ko`, lettre `b`.
3. Clé `cle-b`, kind `push`, code `ok`, lettre `c`.

Oracle. `save` renvoie `None`. La relecture garde `cle-a` en `push`, code `ok`, lettre `a`, et `cle-b` en `push`, code `ok`, lettre `c`. Le second `cle-a` est absent. Le compteur de lecture du résultat d'insertion reste à zéro. Aucun journal et aucune exception ne nomment ce second exemplaire.

Classement. Trou proposé : un événement distinct est avalé sans signal.

## Retour des issues et des pull requests

Hypothèse. Une issue ou une pull request déjà présente, reconnue par une clé `github-sync` fiable, est ignorée et comptée dans `skipped_existing_issues`.

Jeu. Auteur de forge `github-sync`. Auteur écrit dans la clé : `redacteur-exemple`. La clé est le numéro fabriqué de la première ligne.

1. Clé 2, titre `titre-un`, reste `contenu-un`.
2. Clé 2, titre `titre-deux`, reste `contenu-deux`.
3. Sans cette clé, titre `titre-autre`, reste `contenu-autre`.

Oracle. `skipped_existing_issues` contient `titre-un` et `titre-deux`, tous deux sur la clé 2. `titre-autre` est une recréation à part. Ce jeu n'ouvre aucune pull request.

Le même enchaînement avec le type `pull-request`, clé fabriquée 4, titres `pr-un` puis `pr-deux`, puis `pr-autre` sans clé, laisse les deux premiers dans `skipped_existing_issues` et recrée `pr-autre` à part.

Classement. L'hypothèse est l'idempotence voulue : le second exemplaire reste dans la liste des ignorés, et une clé différente est traitée à part.

## Statut de recette

Hypothèse. Quand le statut lu est déjà celui demandé, le journal porte `statut_idempotent`.

Jeu. La clé est l'empreinte. La lettre `a` répétée quarante fois est déjà `success`. La lettre `b` répétée quarante fois est absente.

1. Clé `a`, état demandé `success`.
2. Clé `a`, état demandé `success`.
3. Clé `b`, état demandé `success`.

Oracle. Les deux premiers retours sont `statut_idempotent`. Le journal porte deux fois `event=recette reason=statut_idempotent`. Aucune écriture n'est faite pour la clé `a`. Le troisième retour est `statut_success`, le journal porte `statut_success`, et l'écriture porte sur la clé `b`.

Un état demandé `failure` sur la clé `a` déjà `success` retourne `statut_failure`. Le journal porte cette raison, et l'écriture a lieu. Le contenu distinct reste visible.

Classement. L'hypothèse est l'idempotence voulue.

## Note de tête déjà posée

Hypothèse. Si la tête est déjà notée, le retour est `unchanged` avec la raison `idempotent`.

Jeu. Dépôt `exemple/depot`, numéro de demande fabriqué 1. La politique passe. `merges` reste faux.

1. Tête lettre `a` répétée quarante fois, chemins vides.
2. Même tête, chemin `docs/liste-exemple.md`.
3. Tête lettre `b` répétée quarante fois, chemins vides. La forge relit cette tête.

Oracle. Le premier retour est `accept` avec la raison `ready`, et une note est posée. Le second retour est `unchanged` avec la raison `idempotent`. Le journal porte cette raison. La note n'est pas doublée. Le troisième retour est `accept` avec la raison `ready`, et une seconde note est posée. Une demande qui touche `docs/gouvernance.yml` sur la tête déjà notée reste un refus `governance_touched`.

Classement. L'hypothèse est l'idempotence voulue : le second exemplaire reste visible par la raison `idempotent`, et une clé différente est traitée à part.

## Déduplication des mesures

Hypothèse. `_collect` déduplique par `event`. Le second `event` déjà vu fait `continue`, sans augmenter `ignored`.

Jeu. Mission `mission-exemple`, kind `axel`. Le champ `ordre` distingue les exemplaires. Le jeu de test le transforme en marqueur temporel fabriqué, forme exigée par le parseur pour atteindre la déduplication. Ce marqueur n'est pas une heure d'exploitation.

1. Clé `cle-a`, decision `start`, ordre 1.
2. Clé `cle-a`, decision `end`, ordre 2.
3. Clé `cle-b`, decision `end`, ordre 2.

Oracle. `ignored` vaut 0 et `bad_clock` vaut 0. Les départs ne gardent que `cle-a`. Les fins ne gardent que `cle-b`. La fin de `cle-a` est absente. `propose_palier`, seuils non approuvés, ne porte pas le motif `payload_ignore`. Les données lues sont `complete`. Le motif lu est `seuils_non_approuves`.

Classement. Trou proposé : un événement distinct est avalé sans signal.

## Jeux

Le dossier `tests/acceptance/ignore_duplicate/` est créé parce que les lectures de `poll_event` et de `_collect` montrent un trou. Il contient les jeux fabriqués. Il ne corrige pas le code. Les trois autres hypothèses restent des oracles dans cette note : leur second exemplaire reste visible, donc ce dossier ne les ajoute pas.

## Conclusion proposée

La conclusion proposée est qu'il y a un trou là où un second exemplaire de même clé et de contenu différent disparaît sans signal, et que l'oubli est l'idempotence voulue là où ce second exemplaire reste visible ; Axel décide, sans correctif.
