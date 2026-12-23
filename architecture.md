# Architecture technique SciLens

## Architecture microservices : vérification

Oui. Le backend est organisé en plusieurs applications FastAPI distinctes (`service_gestion`, `service_analyse`, `service_auth`), chacune ayant un point d’entrée et une responsabilité propres. Elles sont construites à partir du backend commun mais lancées comme conteneurs distincts; elles communiquent par HTTP dans le réseau privé de Docker Compose et peuvent être répliquées séparément. PostgreSQL et Traefik sont des composants d’infrastructure. Le frontend React/Vite est un client web, pas un microservice Python.

## Services et responsabilités

| Composant | Responsabilité |
| --- | --- |
| Traefik | Point d’entrée sur le port hôte 8080; route `/api/auth/*` vers l’auth et le reste de `/api/*` vers la gestion. Le port de routage interne est utilisé par les services. |
| `service-gestion` | API FastAPI publique, validation, journalisation PostgreSQL et orchestration des appels |
| `service-analyse` | API FastAPI indépendante pour recherche OpenAlex/Crossref, adaptation des notices, filtre linguistique, résumés et tendance |
| `service-auth` | API FastAPI distincte d’inscription/connexion et validation JWT; mots de passe hachés Argon2 |
| PostgreSQL | Enregistre les paramètres/horodatages des demandes dans `search_requests`, avec volume persistant |
| Prometheus | Collecte les métriques `/metrics` des services FastAPI et de Traefik |
| Grafana | Présente les métriques Prometheus dans un tableau de bord provisionné (`127.0.0.1:3001`) |
| Terraform | Décrit et crée le réseau Docker `scilens` et les volumes persistants (`infra/terraform`) |
| Docker Compose | Résolution DNS par nom de service, secrets/configuration par environnement et cycle de vie des conteneurs |

## Flux

Le navigateur parle à la gestion via Traefik. La gestion valide les paramètres, enregistre la demande si PostgreSQL est disponible, puis appelle le service d’analyse par HTTPX et le DNS Docker. Pour `/api/auth/*`, Traefik route directement vers le conteneur auth. Le service analyse interroge OpenAlex/Crossref et renvoie les notices transformées à la gestion, puis au frontend.

OpenAlex est préfiltré par `language:en|fr`; en plus, le service d’analyse classe localement le titre et le résumé bibliographique, sans se fier à la métadonnée déclarée. Seuls les textes d’au moins 60 lettres, classés `en` ou `fr` avec confiance ≥ 0,80 sont retenus. Les textes courts, inconnus et les autres langues sont exclus. Crossref est filtré localement, ses métadonnées de langue étant facultatives.

Le résumé individuel et la synthèse sont extractifs et s’appuient sur les résumés bibliographiques. La tendance utilise une régression linéaire sur le nombre de publications par année dans l’échantillon, avec projection mécanique sur les trois années suivantes. Elle est descriptive, sensible au périmètre de recherche, et ne constitue pas un modèle prédictif évalué.

## Authentification et défaut de configuration

Le service auth émet et valide des JWT. L’interface React actuelle ne possède pas de formulaire de connexion et ne transmet donc pas de jeton. Pour éviter de verrouiller le MVP, `AUTH_REQUIRED` est `false` par défaut dans `compose.yaml`; l’API auth demeure joignable via Traefik. Ne passer `AUTH_REQUIRED=true` qu’après l’intégration d’un flux de connexion frontend.

## Fichiers importants

- `backend/service_gestion/main.py` : API, validation, PostgreSQL et appels interservices.
- `backend/service_analyse/main.py` : connecteurs, filtre FR/EN, résumés et tendance.
- `backend/service_auth/main.py` : inscription, connexion, hachage Argon2 et JWT.
- `backend/Dockerfile` : image backend commune, utilisée par les conteneurs distincts.
- `compose.yaml` : configuration Compose active (Traefik, trois services API, Prometheus, Grafana et PostgreSQL). L’ancien `docker-compose.yml` a été retiré car il décrivait une architecture périmée.
- `infra/terraform/` : réseau et volumes Docker gérés par Terraform, consommés comme ressources externes par Compose.
- `infra/monitoring/` : configuration Prometheus et provisioning Grafana (source et tableau de bord).

## Démarrage et limites

Créer `.env` à partir de `.env.example`, définir `POSTGRES_PASSWORD` et `JWT_SECRET`, puis créer le réseau et les volumes avec `terraform -chdir=infra/terraform init` et `terraform -chdir=infra/terraform apply` avant `docker compose up --build -d`. L’API est sur `http://localhost:8080` et Grafana sur `http://localhost:3001`; le frontend démarre séparément via `pnpm install` puis `pnpm dev` et est disponible sur le port 3000. La gestion a 2 réplicas par défaut derrière Traefik (`deploy.replicas: 2`), sans port hôte fixe; le nombre se change avec `docker compose up --build --scale service-gestion=3`.

## Supervision

Chaque service FastAPI expose `/metrics` via `prometheus-fastapi-instrumentator`; l’endpoint n’est pas routé par Traefik (seul `/api` est publié) et reste donc interne. Traefik expose ses propres métriques Prometheus sur son port d’API interne (`traefik:8080`). Prometheus collecte les cibles (gestion via DNS Docker pour couvrir les deux réplicas, analyse, auth, Traefik) et stocke ses données dans le volume `scilens_prometheus_data`. Grafana, publié sur `127.0.0.1:3001`, lit Prometheus par le réseau Docker; la source et le tableau de bord « SciLens — Vue d’ensemble » sont provisionnés par fichiers dans `infra/monitoring/grafana/`. Le volume `scilens_grafana_data` garde l’état Grafana.

## Volet ML et promotion

`backend/ml_pipeline/compare_models.py` valide le CSV, compare trois modèles avec une validation walk-forward et calcule les métriques. `ml_pipeline.train_candidate` journalise l’expérience dans MLflow et enregistre une version candidate. `ml_pipeline.promote_model` exporte explicitement un bundle JSON figé dans `backend/models/forecast_bundle.json`; `backend/Dockerfile` copie ce dossier dans l’image. Le bouton « Prédiction » de l’interface appelle `POST /api/forecast` (relayé par la gestion) : le service d’analyse charge ce bundle et prédit les comptages annuels : modèle figé si la requête affichée correspond à la requête d’entraînement, sinon comptages annuels OpenAlex de la requête et ajustement du même type de modèle. Les délais du client HTTP et de la source sont réglés par `HTTP_TIMEOUT_SECONDS` et `SOURCE_TIMEOUT_SECONDS` (le délai client est supérieur au délai source). Le circuit breaker `aiobreaker` se règle par `BREAKER_FAIL_MAX` et `BREAKER_TIMEOUT_SECONDS`.

Le journal PostgreSQL ne stocke pas le contenu des articles ni les résumés; l’historique UI reste local au navigateur. Le MVP ne télécharge ni ne lit les PDF, ne fait pas de validation humaine des tendances et dépend de la couverture/métadonnée des index OpenAlex et Crossref.

Le réseau et les volumes Docker sont créés par Terraform (`infra/terraform/main.tf`). Compose les déclare `external` : `docker compose up` échoue si `terraform apply` n’a pas été exécuté, et `docker compose down` conserve les volumes.
