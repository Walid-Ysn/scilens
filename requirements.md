# Exigences SciLens

## Recherche scientifique

- L’utilisateur saisit une question ou des mots-clés, choisit un domaine et une source documentaire autorisée (OpenAlex ou Crossref).
- Il définit une année minimale et maximale ; une plage inversée est refusée avec une explication.
- Il choisit une limite de 5, 10, 20 ou 50 résultats et peut trier par pertinence, date ou citations.
- Les cartes indiquent les métadonnées disponibles, le résumé bibliographique, la source, le DOI, le lien et l’accès ouvert.
- Les erreurs de source et les recherches sans résultat sont présentées clairement.

## Résumés, synthèse et tendances

- L’utilisateur peut demander le résumé extractif d’un article à partir du résumé bibliographique disponible.
- Il peut synthétiser les articles sélectionnés ou l’ensemble des résultats affichés ; la réponse comprend les références utilisées.
- Il peut demander une estimation descriptive de tendance à partir des années et thèmes présents dans les résultats. L’interface précise qu’il s’agit d’une extrapolation statistique indicative.
- Le système ne prétend pas avoir consulté le texte intégral si seuls les résumés bibliographiques ont été fournis.

## Historique

- L’interface conserve les recherches récentes dans le navigateur et permet de les restaurer.
- Le service de gestion enregistre les paramètres des recherches dans PostgreSQL lorsque la base est disponible.

## Authentification séparée

- Un service FastAPI dédié permet la création de compte et la connexion par email et mot de passe.
- Les mots de passe sont stockés sous forme hachée avec Argon2 ; l’API délivre des JWT signés et expirables.
- Le service de gestion peut demander au service d’authentification de vérifier un jeton avant d’accepter une recherche ou une synthèse.
- Comme l’interface existante ne fournit pas encore de formulaire de connexion, la vérification des jetons est désactivée par défaut et peut être activée via `AUTH_REQUIRED` après intégration d’une interface d’authentification.

## Architecture du backend Python

- Traefik sert de point d’entrée HTTP et de répartiteur vers les instances FastAPI.
- Le service de gestion valide les appels de l’interface, journalise les recherches dans PostgreSQL, délègue le traitement au service d’analyse et peut vérifier les JWT via le service d’authentification.
- Le service d’analyse porte les connecteurs OpenAlex/Crossref, la synthèse extractive et l’analyse descriptive des tendances.
- Le service d’authentification est distinct des services de gestion et d’analyse.
- Les services communiquent par HTTPX asynchrone ; un coupe-circuit aiobreaker et des délais protègent les appels interservices.
- Docker Compose fournit le DNS interne par nom de service, le réseau, le volume PostgreSQL et les variables injectées dans les services.
- Les variables Python sont validées par pydantic-settings. Aucun secret n’est commité dans le dépôt.

## Qualité, sécurité et documentation

- Les endpoints valident types, bornes et choix de source et renvoient des erreurs HTTP compréhensibles.
- Les services internes ne publient pas leurs ports sur l’hôte. Seul Traefik expose son port HTTP de développement.
- Les secrets JWT et mots de passe PostgreSQL sont injectés par l’environnement et ne sont pas conservés dans Git.
- PostgreSQL utilise un volume persistant ; le mot de passe local doit être fourni dans `.env`.
- Le projet documente les commandes de démarrage, les responsabilités de services et les limites de l’analyse.
- Le frontend React/Vite existant et ses parcours fonctionnels restent compatibles.
