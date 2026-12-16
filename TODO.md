# Livrables du MVP SciLens

## Recherche d’articles avec filtres et résultats lisibles

- L’utilisateur peut saisir une requête et choisir un domaine scientifique.
- Il peut fixer une année minimale et une année maximale ; une période invalide est refusée avec un message explicite.
- Le prototype interroge des sources documentaires accessibles et autorisées, et affiche des résultats avec titre, auteurs, année, résumé, DOI, source et lien vers l’article lorsqu’ils sont disponibles.
- Les résultats peuvent être parcourus, et les erreurs de source ou l’absence de résultats sont présentées clairement.

## Résumé d’un article et synthèse de plusieurs publications

- L’utilisateur peut demander le résumé d’un article trouvé.
- L’interface indique si le résumé repose sur le résumé bibliographique ou sur un texte intégral accessible.
- L’utilisateur peut sélectionner plusieurs articles et demander une synthèse qui renvoie aux références utilisées.
- Une solution simple sans RAG est disponible pour comparaison ; une réponse générée ne doit pas inventer une consultation de texte intégral.

## Historique des recherches

- Les recherches de la session sont enregistrées et peuvent être consultées de nouveau dans l’interface.

## Backend documenté et états d’erreur

- Le backend expose des opérations de recherche et de synthèse avec validation des entrées.
- Les réponses et erreurs sont compréhensibles par le frontend et ne révèlent aucun secret.

## Interface SciLens responsive

- L’application présente une interface française de style éditorial sobre, sur fond ivoire avec accents bleu pétrole et turquoise.
- Les filtres, résultats, commandes de résumé et états de chargement/erreur sont compréhensibles sur écran large et mobile.

## Démonstration reproductible

- Le projet inclut des instructions de démarrage local.
- La démonstration couvre recherche, filtrage MIN–MAX, résumé individuel, synthèse multi-articles et consultation de l’historique.

## Backend Python en microservices

- Traefik sert de point d’entrée HTTP, route l’API de gestion et répartit les requêtes entre les instances déclarées dans Docker Compose.
- Docker Compose fournit un DNS interne par nom de service, un réseau privé, un volume PostgreSQL et les variables de configuration chargées par pydantic-settings.
- Le service de gestion FastAPI valide les requêtes, journalise les recherches dans PostgreSQL et appelle le service d’analyse avec HTTPX asynchrone, délais configurables et aiobreaker.
- Le service d’analyse FastAPI prend en charge OpenAlex, Crossref, les résumés, les synthèses et l’estimation de tendances.
- Un service d’authentification FastAPI distinct gère les comptes email/mot de passe, les mots de passe hachés Argon2 et les JWT expirables.
- Le service de gestion peut vérifier les JWT auprès du service d’authentification ; le contrôle reste désactivé tant que l’interface ne transmet pas de jeton.
