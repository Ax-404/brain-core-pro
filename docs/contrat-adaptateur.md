# Contrat de l'adaptateur d'exécution

Ce document fixe le contrat entre `brain_core.contracts` et `brain_core.harnais`. Il décrit le port, les deux implémentations déjà présentes, et la frontière de ce que le domaine a le droit de connaître. Le choix de modèle et le déroulement d'une mission restent dans `docs/harnais.md`.

## 1. Port d'exécution

`ExecutionAdapter` est un protocole. Toute implémentation expose :

- `name`, un identifiant public et neutre ;
- `execute(request)`, qui reçoit une `ExecutionRequest` et rend une `ExecutionResult`.

La demande porte une `Mission` déjà qualifiée, une branche de travail et une branche de base. Les deux branches sont des chaînes non vides, et elles doivent différer une fois les espaces de bord retirés. `reference_url`, s'il est présent, est une chaîne non vide. Le contrat ne l'interprète pas comme un ordre.

Le résultat porte l'`IssueRef` de la mission, un `ExecutionStatus`, un booléen `executed`, un résumé non vide, une pull request facultative et un tuple de `VerificationEvidence`. Les seuls états sont `noop`, `succeeded`, `failed` et `skipped`.

## 2. Adaptateur nul

`NullExecutionAdapter` est l'implémentation de départ. Son nom est `null`. `execute` n'appelle aucun transport et n'ouvre aucun réseau. Il rend la demande avec l'état `noop`, `executed` faux, un résumé qui constate l'absence d'exécution, aucune pull request et aucune vérification. Une demande qui n'est pas une `ExecutionRequest` est refusée.

L'orchestrateur utilise cet adaptateur lorsqu'aucun autre ne lui est injecté. Le contrat nul ne fusionne pas, ne déploie pas et ne ferme pas d'issue.

## 3. Démarrer, interroger, annuler

`HarnessPort` est le port du harnais. Il exige un transport qui possède trois opérations appelables : `start`, `query` et `cancel`. À défaut, le port refuse.

- `start` reçoit une `Task` et une `Authorization`, et rend un `Runtime`.
- `query` reçoit ce runtime et rend un `HarnessResult`.
- `cancel` reçoit ce runtime et rend un `HarnessResult`.

Le résultat doit être un `HarnessResult` du même `runtime_id`. Tout autre objet, ou toute exception autre que le refus déjà connu, devient un refus. Les états de runtime sont `succeeded`, `failed`, `running` et `cancelled`.

`HarnessExecutionAdapter` implémente `ExecutionAdapter`. Son nom est `harnais`. `execute` résout l'identifiant de harnais, construit la tâche, appelle `start`, puis `query`. Tant que la tâche est en création ou en cours, le résultat reste ouvert et la lecture suivante interroge seulement cet identifiant. Il n'appelle pas `cancel` et il n'attend pas dans le tick. `cancel` reste disponible pour un appelant qui décide d'annuler ; l'exécution ordinaire ne s'en sert pas.

La correspondance vers le contrat est fixe : `succeeded` devient `succeeded` avec `executed` vrai ; `failed` devient `failed` avec `executed` faux ; `running` garde la boucle ouverte ; `cancelled` devient `skipped` avec `executed` faux et le résumé d'un arrêt réel. Le résultat d'exécution ne porte ni pull request ni vérification.

## 4. Harnais remplaçable

L'identifiant par défaut est celui de la clé `harnais_par_defaut`. Une étiquette `brain/harness-<identifiant>` le remplace si l'identifiant figure dans le registre connu. Zéro étiquette de ce préfixe conserve le défaut. Deux étiquettes, un identifiant inconnu, un jeton vide ou un jeton qui contient une adresse, un séparateur de chemin ou un blanc, refusent avant le démarrage. Le titre et le corps ne participent pas à ce choix.

Le registre de départ contient l'identifiant par défaut. Un registre injecté doit être un ensemble non vide d'identifiants opaques, et le défaut doit en faire partie.

## 5. Ce que le domaine connaît

Le domaine connaît une tâche, une autorisation, un runtime et un résultat.

La tâche porte l'identifiant de harnais, le numéro d'issue, les deux branches, le titre, le corps, une affectation d'auteur et une affectation de relecteur. Le titre et le corps restent des données. Le relecteur n'a ni route ni profil : une affectation qui en porterait une est refusée. L'auteur et le relecteur sont deux rôles distincts.

L'autorisation est injectée. Sa représentation textuelle ne montre pas le jeton. Le runtime et le résultat ne portent que des identifiants opaques et un état. Un identifiant qui commence par une barre, ou qui contient une adresse, est refusé.

## 6. Ce que le domaine ne connaît pas

Le domaine ne nomme ni outil, ni machine, ni hôte. La route demandée pour l'auteur ne sort pas du transport : elle n'est pas recopiée dans `ExecutionResult`. Le résumé rendu à l'orchestrateur constate seulement la fin, l'échec ou l'absence de fin. Il ne contient pas de profil.

Le port ne fusionne pas, ne déploie pas, ne commente pas et ne ferme pas d'issue. Il ne fabrique pas la vérification `brain-pro-ci/verification`. Cette vérification reste un contrôle publié à part, lu ensuite par le garde-fou de fusion, qui ne fusionne pas non plus.
