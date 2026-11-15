---
name: routage-agents
description: "Règles de routage pour attribuer chaque tâche déléguée au bon modèle Claude (Fable 5.2, Opus 5.5, Sonnet 5.5, Haiku 5.5) et au bon niveau d'effort. À charger OBLIGATOIREMENT avant de lancer un subagent (outil Agent, Workflow), et avant de créer ou modifier un subagent (~/.claude/agents/*.md, .claude/agents/*.md, champs `model:` et `effort:`). À charger aussi dès qu'une tâche comporte des lots indépendants, une lecture volumineuse ou une évaluation : l'utilisateur demande la délégation spontanée dans ces trois cas. Mots-clés : subagent, agent, sous-agent, choix du modèle, model, effort, fable, opus, sonnet, haiku, routage, multi-agent, orchestration, délégation, review."
---

# Routage des agents : modèle et effort

La session principale tourne sur Fable 5.2 et joue l'orchestrateur. Ce document dit quand déléguer, à quel modèle, et à quel niveau d'effort. Un subagent se règle par deux paramètres : `model` et `effort`.

## Répartition des rôles

| Modèle (alias) | Rôle | Effort de départ | Tarif API en $/MTok (entrée / sortie) |
| :--- | :--- | :--- | :--- |
| Fable 5.2 (`fable`) | Orchestration : décider, planifier, découper, rédiger les briefs, intégrer les résultats | celui de la session | 8 / 40 |
| Opus 5.5 (`opus`) | Review et évaluation indépendante ; travail délégué qui exige des décisions | `medium`, `high` pour un périmètre de risque HIGH | 4 / 20 |
| Sonnet 5.5 (`sonnet`) | Développement et rédaction sur spec, sans prise de décision | `medium`, `high` pour un périmètre de risque HIGH | 2 / 10 |
| Haiku 5.5 (`haiku`) | Tâches de masse à sortie vérifiable | `low` pour un lot court et simple, `medium` sinon | 0,10 / 0,50 |

Les tarifs donnent l'ordre de grandeur du coût relatif : Haiku coûte 20 fois moins que Sonnet et 80 fois moins que Fable. Le niveau de risque HIGH est celui du CLAUDE.md (sécurité, données, auth, paiement, changement structurel ou irréversible).

## Déléguer ou garder

Un subagent neuf démarre à froid : il relit le contexte que l'orchestrateur possède déjà, et cette relecture se paie. La délégation rapporte dans trois cas :

- du volume découpable en lots indépendants, lancés en parallèle ;
- une lecture volumineuse dont seul le résultat compte, pour garder léger le contexte de l'orchestrateur ;
- une évaluation, qui doit venir d'un agent qui ne partage pas le raisonnement de l'auteur.

L'utilisateur demande ces délégations de façon permanente : dans ces trois cas, lancer le subagent sans attendre de demande explicite.

Garder le travail dans la session quand il forme une seule chaîne dépendante, qu'il tient dans le contexte, ou que la décision dépend des résultats intermédiaires. Dans ces cas, planifier, transmettre et fusionner coûte plus cher que faire.

## Règles par rôle

### Haiku : tâches de masse

Exemples : classification, extraction, tri et nettoyage de logs, données de test, renommages mécaniques, relevé d'occurrences dans de nombreux fichiers, résumé fichier par fichier.

- La sortie doit se vérifier sans refaire le travail : schéma, comptage, script, échantillon. Sans moyen de vérification, passer à Sonnet.
- Un lot par agent, assez petit pour que le prompt de chaque requête reste sous 100 000 tokens, sachant qu'il grossit à chaque résultat d'outil. Au-delà, le tarif de Haiku est multiplié par cinq.
- Pas de longue boucle agentique, ni de choix hors d'une grille fournie. À `low`, Haiku s'arrête parfois avant la fin ou saute un contrôle.
- Si le lot modifie du code (un renommage, par exemple), ajouter au brief la consigne de contrôle donnée à Sonnet ci-dessous.

### Sonnet : développement et rédaction sur spec

Sonnet exécute, Fable décide. Une décision est tout choix visible hors du fichier modifié, ou qui change un comportement. Le reste, comme le nom d'une variable locale ou l'ordre des tests, relève de l'exécution. C'est à l'orchestrateur d'anticiper les choix que la tâche fera surgir et de les trancher dans le brief avant de déléguer : fichiers concernés, interfaces, nommage, gestion des erreurs, cas limites, dépendances autorisées, critères d'acceptation, commande de vérification. Pour les anticiper, lire le code concerné avant d'écrire le brief. Un arrêt de Sonnet sur une question signale un brief incomplet. Ajouter ces deux consignes au brief :

- « Si un choix que ce brief ne couvre pas est visible hors du fichier modifié, ou change un comportement, ne tranche pas : arrête-toi et remonte la question avec les options. »
- « Avant de déclarer la tâche terminée, exécute un vrai contrôle (tests, type-check ou build) et joins sa sortie. »

Rester à `medium` : à `low`, Sonnet déclare plus souvent un changement terminé sans l'avoir vérifié. Une tâche qu'on ne peut pas spécifier sans laisser de décisions ouvertes ne relève pas de Sonnet : elle va à Opus, ou reste chez Fable.

### Opus : review et travail à décisions

Review : code, spec, livrable, audit d'accessibilité ou de sécurité, comparaison entre une maquette et son rendu. Opus 5.5 lit les captures d'écran, les schémas et les graphiques avec précision.

- Le brief contient l'objectif et les critères, pas le raisonnement de l'auteur ni la solution attendue. Le CLAUDE.md exige une évaluation indépendante.
- Demander des constats localisés (`fichier:ligne`), avec leur gravité et un scénario d'échec. Le reviewer rapporte, il ne corrige pas.

Travail à décisions : confier à Opus, et non à Sonnet, une tâche déléguée qui exige du jugement (architecture, refactorisation majeure, migration, direction artistique). Fable ne délègue ce travail que s'il est isolable : l'objectif et le périmètre tiennent dans un brief, et le résultat se juge sans refaire le travail. Sinon il le garde ; un diagnostic dont chaque étape dépend de la précédente reste dans la session. Pour une direction artistique, nommer dans le brief les motifs visuels à éviter ; « évite le style IA générique » ne suffit pas.

### Textes destinés à un humain

Rédaction sur spec (documentation, ADR dont la décision est prise, compte rendu) : Sonnet. Synthèse qui demande du jugement (veille, comparaison, analyse) : Opus. Dans les deux cas, le brief nomme le lecteur et ce qu'il doit savoir faire après lecture, et porte cette consigne :

- « Écris pour un lecteur intelligent qui n'a pas le contexte. Mets l'essentiel dans les premières phrases. Fais des phrases courtes, une idée par phrase, à la voix active. Relie les idées dans des paragraphes et garde les listes pour les éléments séparés. Quand une idée est abstraite, illustre-la par un exemple concret. Emploie des mots simples, le même mot pour la même chose, et aucun terme ou sigle inventé pendant le travail. »

Cette consigne vaut pour tout texte qu'un humain lira, rapports de review compris.

### Fable : orchestration

Fable garde le plan, le découpage, l'intégration, l'échange avec l'utilisateur, et toutes les décisions qu'il n'a pas déléguées à Opus. Il n'évalue pas son propre travail : l'évaluation revient à Opus, la validation à l'utilisateur. Il ne tranche pas non plus un arbitrage métier.

Un subagent dont ni le lancement ni la définition ne fixent le modèle tourne sur celui de la session, donc sur Fable, au tarif le plus élevé. Réserver le subagent `fable` à une tâche isolée aussi difficile que celles que l'orchestrateur garde pour lui.

Le `fork` tourne aussi sur Fable, mais il partage le cache de prompt de la session. Il sert pour un travail que Fable garderait pour lui et qui a besoin du contexte déjà chargé : il coûte alors moins qu'un subagent neuf à qui il faudrait tout retransmettre. Quand un brief court suffit, préférer un subagent neuf sur un modèle moins cher. Ne jamais utiliser un fork pour une évaluation : il hérite de l'historique, donc du raisonnement de l'auteur.

## Mécanique dans Claude Code

- **Lancement (outil Agent)** : passer `model` (un alias : `haiku`, `sonnet`, `opus`, `fable`) et `effort` (`low`, `medium`, `high`, `xhigh`, `max`). Ces paramètres priment sur le frontmatter de l'agent.
- **Agent qui déclare déjà `model:` ou `effort:`** dans son frontmatter : ne pas passer le paramètre correspondant, sauf si la tâche précise demande un autre modèle ou un autre effort que celui déclaré (la review d'un périmètre HIGH par un agent déclaré à `medium`, par exemple). Parmi les agents intégrés, claude-code-guide (Haiku) et statusline-setup (Sonnet) fixent leur modèle. Explore n'en fixe pas : lui passer `haiku` pour une recherche de masse. Dans le doute sur ce qu'un agent déclare, passer les deux.
- **Création ou modification d'un agent** (`agents/*.md`) : fixer `model:` et `effort:` dans le frontmatter selon le rôle principal de l'agent.
- **`subagent_type: "fork"`** : `model` et `effort` sont ignorés, le fork tourne sur le modèle et l'effort de la session.
- **Workflow** : fixer le modèle de chaque étape selon les mêmes règles.
- **Changement de modèle** : lancer un nouveau subagent. Un message de suivi (SendMessage) garde le modèle d'origine.
- **Variables d'environnement** : `CLAUDE_CODE_EFFORT_LEVEL` prime sur tout réglage d'effort ; `CLAUDE_CODE_SUBAGENT_MODEL` remplace Fable comme modèle par défaut des subagents, sauf pour Explore et Plan ; avec `CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1`, le paramètre `model` et le frontmatter sont ignorés. Si l'une est définie, le signaler à l'utilisateur.

## Escalade

Quand un résultat échoue à sa vérification, relancer d'abord au niveau d'effort supérieur, puis seulement au modèle supérieur, un cran à la fois. L'effort s'arrête à `high`, pour tous les modèles : `xhigh` et `max` coûtent beaucoup plus pour un gain incertain, et se réservent à une demande de l'utilisateur. Si l'échec vient d'une décision absente du brief, donner la décision au même agent par un message de suivi (SendMessage) : il garde son historique et son modèle.

## Cas limites

- Tâche à cheval sur plusieurs rôles : la découper pour que chaque partie aille à son modèle. Si elle est indivisible, retenir le modèle de la partie la plus difficile.
- Hésitation entre deux modèles, ou tâche qui ne correspond à aucun rôle : retenir le plus capable des modèles envisagés, le signaler à l'utilisateur en une ligne et continuer sans attendre de réponse.

## Enchaînement type

1. **Fable** cadre le besoin, décide, découpe et rédige les briefs.
2. **Haiku**, en parallèle, fait la collecte et le travail de masse.
3. **Sonnet** implémente chaque lot sur spec et joint la sortie de son contrôle.
4. **Opus** évalue le résultat à partir de l'objectif seul.
5. **Fable** intègre les constats et décide des corrections ; l'utilisateur valide.

## Sources

Vérifié le 2026-11-15. À revoir à chaque nouvelle génération de modèles.

- Documentation Claude Code, sous-agents : https://code.claude.com/docs/en/sub-agents (champs `model` et `effort`, ordre de priorité, héritage).
- Skill `claude-api`, `shared/model-migration.md` : sections « Migrating to » Claude Haiku 5.5, Sonnet 5.5, Opus 5.5 et Fable 5.2 (effort de départ, comportements, tarifs).
- Skill `claude-api`, `shared/cost-optimization.md` § 2.6 et § 2.7 (effort avant modèle, conditions de rentabilité d'un orchestrateur).
