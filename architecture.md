# Architecture technique SciLens

## Périmètre retenu

Le frontend React/Vite existant reste inchangé. La présente évolution porte sur le backend Python et l’environnement Docker Compose représentés en bleu dans le diagramme fourni : Traefik, configuration Compose, services FastAPI de gestion, d’analyse et d’authentification, communication HTTPX avec aiobreaker, PostgreSQL et DNS interne Compose.

Le style visuel de SciLens reste éditorial et sobre : fond ivoire, accents bleu pétrole et turquoise, cartes lisibles et interface française. La séparation des services ne modifie pas les écrans existants.

## Services et responsabilités

| Élément | Responsabilité |
| --- | --- |
| Traefik | Point d’entrée HTTP sur le port local 8080. Il route `/api/*` vers le service de gestion et distribue les requêtes aux réplicas de ce service. Son entrypoint interne sur 8081 n’est pas publié par l’hôte. |
| Service de gestion (`service_gestion`) | API FastAPI publique pour l’application. Elle valide les paramètres, enregistre les recherches dans PostgreSQL et appelle le service d’analyse par HTTPX. |
| Service d’analyse (`service_analyse`) | API FastAPI contenant les opérations de recherche OpenAlex/Crossref, de résumé extractif, de synthèse et d’estimation descriptive des tendances. |
| Service d’authentification (`service_auth`) | API FastAPI distincte pour créer un compte par email/mot de passe, vérifier le mot de passe et émettre ou vérifier un JWT. Les mots de passe sont hachés avec Argon2. |
| PostgreSQL | Stocke les paramètres et horodatages des demandes de recherche dans `search_requests`. Un volume Compose conserve les données entre redémarrages. |
| Docker Compose | Crée un réseau privé. Les conteneurs se découvrent par nom de service (`postgres`, `service-analyse`, `traefik`) et reçoivent leur configuration via les variables d’environnement typées par `pydantic-settings`. |

## Flux de requête

Le navigateur conserve le proxy Vite local vers le port 8080 de Traefik. Traefik transmet `/api/auth/*` au service d’authentification et les autres routes `/api/*` à la gestion. Pour la recherche ou une synthèse, la gestion journalise la requête puis appelle l’analyse par HTTPX à travers l’entrypoint interne de Traefik. Ce routage interne permet au fournisseur Docker de répartir les appels sur les instances d’analyse. Le service d’analyse interroge OpenAlex ou Crossref et renvoie les résultats à la gestion, puis au navigateur.

Le service d’authentification stocke les comptes dans `app_users` et remet un JWT signé après inscription ou connexion. La gestion peut vérifier le JWT auprès du service d’authentification avant une recherche ou une synthèse. `AUTH_REQUIRED` reste à `false` par défaut car l’interface actuelle n’a pas d’écran de connexion ; le passer à `true` exige d’abord une interface qui transmet le jeton.

Le coupe-circuit `aiobreaker` protège les appels sortants de la gestion vers l’analyse. Les délais HTTP sont configurables. Une indisponibilité de l’analyse produit une erreur 503 ou 504 lisible. Si PostgreSQL est indisponible, l’API expose un état dégradé et la recherche peut continuer sans journalisation.

## Répertoires Python

- `backend/service_gestion/main.py` : API publique, validation, accès PostgreSQL et appels interservices.
- `backend/service_analyse/main.py` : routes et logique métier existantes de recherche, synthèse et tendances.
- `backend/service_auth/main.py` : inscription, connexion, hachage Argon2 et JWT.
- `backend/Dockerfile` : image commune, construite séparément pour chaque service.
- `compose.yaml` : Traefik, trois services API, PostgreSQL, réseau et volume persistant.
- `backend/pyproject.toml` : dépendances gérées par Poetry.

## Exécution locale

Copier `.env.example` en `.env`, définir un mot de passe PostgreSQL et générer une clé JWT aléatoire d’au moins 32 caractères, puis lancer `docker compose up --build`. L’API est accessible à travers Traefik sur `http://localhost:8080`; le frontend peut être démarré séparément avec `pnpm dev` sur le port 3000. Pour répartir la gestion, Compose permet `docker compose up --build --scale service-gestion=2`; les services d’analyse et d’authentification peuvent aussi être répliqués.

## Limites du MVP

La table PostgreSQL journalise les paramètres des demandes, pas le contenu des articles ni les résumés. L’historique affiché dans l’interface reste local au navigateur. La recherche et les résumés demeurent extractifs et reposent sur les métadonnées et résumés bibliographiques fournis par les sources. L’API auth est prête pour l’inscription et la connexion, mais l’interface de connexion n’est pas incluse dans ce périmètre.
