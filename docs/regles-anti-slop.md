# Règles anti-slop

Ce document développe `docs/regles-anti-slop.yml`. Les deux drapeaux restent vrais. Le même fichier enregistre les contrôles. Les règles déjà pratiquées par le dépôt ne deviennent pas un autre sujet.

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

Les deux drapeaux ci-dessus restent vrais. Les listes et les seuils sont dans le même fichier. Les deux scripts lisent ce fichier : un seuil changé change le contrôle.

Le script d'écriture lit le diff depuis la base : documents et readme modifiés, description de la demande, messages de commit. La base vient de la demande, sinon du parent. Une référence qui commence par un tiret est refusée, sans créer de fichier. Le fichier de règles et le code clôturé ne se signalent pas eux-mêmes. Un terme sur plusieurs mots coupé par un saut de ligne reste un terme.

Le mode a bloque. Un signal seul ne bloque pas. Le mode b ne fait pas échouer le passage à lui seul. Le design est enregistré, `applies_to` limité à l'interface, `execute` faux. Il ne tourne pas, même demandé : ce dépôt n'a pas d'interface.

L'écriture refuse les termes enregistrés, les affirmations sans preuve, un sujet générique ou de moins de 10 caractères, et les emoji. Les commits de fusion sont ignorés. Le gras est au plus un par paragraphe, hors code, signal. Les tirets cadratins sont au plus deux par paragraphe, signal. Le ratio titres sur lignes de texte est 0,25, hors code clôturé, signal.

Le code refuse une duplication de 10 lignes qui atteint 3 % du diff. La taille du diff compte les ajouts et les suppressions, seuil 1300. ruff déjà présent lance les codes absents du select global : S110, TRY400, ANN401, T20, BLE001, ERA001, C901, PLR0915, PLR0912, PLR0913. Les seuils sont 10, 50, 12 et 6. E couvre E722, F couvre F401 et F841 : ils ne sont pas relancés. Aucun outil nouveau. Un commentaire narratif enregistré, un nom utils, helpers ou manager, ou un fichier au-delà de 500 lignes, sont des signaux. Une note ou un essai `skip`, `skipIf`, `skipUnless`, `xfail` sans référence d'issue bloque. Un type explicite trop large, ou une directive de type sans code, bloque. Une directive de type avec un code passe.

Les fichiers de gouvernance, dont ce document, `docs/regles-anti-slop.yml`, `scripts/ci/` et `.github/workflows/`, restent fusionnés seulement par le propriétaire. Aucun palier ne monte.
