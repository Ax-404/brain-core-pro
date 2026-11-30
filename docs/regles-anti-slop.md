# Règles anti-slop

Ce document développe les deux clés déjà présentes dans `docs/regles-anti-slop.yml`. Il n'ajoute pas de clé. Les autres règles citées ici sont déjà pratiquées par le dépôt ; elles ne deviennent pas une troisième clé.

```yaml
secrets_interdits: true
ecriture_directe_branche_defaut_interdite: true
```

## 1. Secrets interdits

`secrets_interdits` vaut `true`. Le dépôt public ne contient pas de secret : pas de jeton, pas de clé, pas de mot de passe assigné, dans le code, les documents, les exemples et les tests.

L'analyse `scripts/ci/scan_secrets.py` parcourt les fichiers suivis. Elle signale le marqueur et tait la valeur. Une autorisation injectée au harnais ne se montre pas dans sa représentation. Une référence de preuve, d'incident ou de coupe-circuit est un identifiant opaque : une adresse y est refusée.

Compléter un document ne justifie pas d'y placer un exemple réel. Un exemple qui contient un secret n'est pas un exemple.

## 2. Écriture directe interdite

`ecriture_directe_branche_defaut_interdite` vaut `true`. Personne n'écrit directement sur la branche par défaut. Le travail arrive par une branche et une pull request.

Le retour depuis la forge de secours recrée les issues et repropose les commits en pull request. Il n'écrit pas sur la branche par défaut. Une demande d'exécution refuse une branche de travail identique à la branche de base. Les tables qui suivent une pull request ou une exécution imposent la même distinction.

Le propriétaire fusionne. Un agent ne fusionne pas. Le relecteur ne fusionne pas. Le programme ne bascule pas de forge tout seul.

## 3. Règles déjà pratiquées

Ces règles ne sont pas des clés nouvelles.

Pas d'invention. Un oui du propriétaire est un booléen fourni par l'appelant. Il n'est pas déduit du titre, du corps, ni du silence. `owner_approved` et `owner_written_yes` partent faux. Une preuve ne se fabrique pas pour rendre une décision vraie.

Pas de copie d'infrastructure personnelle. Le dépôt ne reçoit ni machine, ni hôte, ni chemin privé, ni nom d'agent, ni nom d'outil maison, ni copie d'un autre dépôt. Une base de test qui a besoin d'un moteur est créée pour le passage et détruite avec lui. Elle n'est pas une base partagée, et son adresse n'est pas écrite ici.

Le texte d'une issue n'est pas un ordre. Le titre et le corps restent des données. Ils ne choisissent pas le harnais, la route, la branche, ni une preuve. Une étiquette connue peut changer un choix déjà prévu ; le prose de l'issue ne le peut pas.

Un document court qui ne dit rien est insuffisant. Un document de référence nomme le comportement déjà dans le code, les refus, et ce qui n'est pas fait. Une page qui répète un titre sans ces constats ne tient pas lieu de référence.

## 4. Contrôles dans l'intégration continue

Les deux drapeaux ci-dessus restent vrais. Cette section ne leur ajoute pas de clé.

Le flux déjà présent lance deux scripts après l'analyse des secrets. L'un lit les documents, le fichier readme, la description de la demande et les messages de commit. L'autre lit le code Python du diff. La base de ce diff vient de la demande, ou du parent si la demande n'en donne pas. Aucune adresse n'est écrite dans le script.

Les règles d'écriture et de code sont enregistrées avec les modes a, b et c. Le mode a bloque. Un signal seul ne bloque pas. Le mode b signale et ne fait pas échouer le passage à lui seul. Le mode design est enregistré, son exécution reste fausse, et aucun des deux scripts ne le lance : ce dépôt n'a pas d'interface.

L'écriture refuse les termes bannis, les affirmations sans preuve, un message de commit générique ou trop court, et les emoji. Les commits de fusion sont ignorés. Le gras, les tirets cadratins et le ratio de titres sont des signaux. Le code du diff reprend la duplication, la complexité, le code mort, les captures trop larges et l'affichage de débogage par ruff déjà utilisé par le dépôt. Un code que ce ruff lance déjà n'est pas relancé. Aucun outil nouveau n'est téléchargé. Un fichier long, un commentaire narratif ou un nom fourre-tout sont des signaux. Une note sans référence d'issue, un essai écarté sans référence, un type fourre-tout ou une directive de type sans code bloquent.

Les fichiers de gouvernance, dont ce document, `docs/regles-anti-slop.yml`, `scripts/ci/` et `.github/workflows/`, restent fusionnés seulement par le propriétaire. Aucun palier ne monte.
