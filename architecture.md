# Architecture technique SciLens

## Architecture microservices : vérification

Oui. Le backend est organisé en plusieurs applications FastAPI distinctes (`service_gestion`, `service_analyse`, `service_auth`), chacune ayant un point d’entrée et une responsabilité propres. Elles sont construites à partir du backend commun mais lancées comme conteneurs distincts; elles communiquent par HTTP dans le réseau privé de Docker Compose et peuvent être répliquées séparément. PostgreSQL et Traefik sont des composants d’infrastructure. Le frontend React/Vite est un client web, pas un microservice Python.

![Architecture microservices de SciLens](assets/architecture-microservices-scilens.png)

*Schéma du flux applicatif local : frontend, Traefik, services Auth, Gestion et Analyse, stockage et supervision.*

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

OpenAlex est préfiltré par `language:en`; en plus, le service d’analyse classe localement le titre et le résumé bibliographique, sans se fier à la métadonnée déclarée. Seuls les textes d’au moins 60 lettres, classés `en` avec confiance ≥ 0,80 sont retenus. Les textes courts, français, inconnus et les autres langues sont exclus. Crossref est filtré localement, ses métadonnées de langue étant facultatives. L’interface propose un bouton « Traduire en français » qui appelle `POST /api/translate` pour traduire les titres et résumés affichés.

Le résumé individuel et la synthèse sont extractifs et s’appuient sur les résumés bibliographiques. La tendance utilise une régression linéaire sur le nombre de publications par année dans l’échantillon, avec projection mécanique sur les trois années suivantes. La réponse texte indique les comptages par année, le sens de la pente, les thèmes récurrents et la projection année par année, sans liste brute. Elle est descriptive, sensible au périmètre de recherche, et ne constitue pas un modèle prédictif évalué. Les analyses sont rédigées en anglais par défaut (`lang=en`) puis traduites intégralement en français (`lang=fr`) par `POST /api/translate`.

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

Les CSV annuels réels sont versionnés avec DVC (`.dvc` et `dvc.lock`), et le pipeline `dvc.yaml` enchaîne validation Pandera puis entraînement. `backend/ml_pipeline/compare_models.py` valide le contrat et compare trois modèles avec une validation walk-forward. `ml_pipeline.train_candidate` journalise l’expérience MLflow (métriques, artefacts, provenance) et applique le quality gate de `config.json` : le candidat doit battre `last_value` à l’horizon 1, avoir des métriques finies et au moins 3 prédictions de backtest par horizon. La version est enregistrée avec les tags `quality_gate` et `promotion_status=candidate`; l’alias `candidate` n’est déplacé qu’en cas de succès.

`ml_pipeline.promote_model --version N` refuse une version non acceptée, récupère l’artefact `bundle_source.json`, écrit atomiquement le bundle dans `backend/models/forecast_bundle.json` avec `model_version`, `run_id` et provenance, puis déplace l’alias `champion` et conserve l’ancien comme `previous`. Un retour arrière consiste à promouvoir une version acceptée antérieure. `backend/Dockerfile` copie ce dossier dans l’image. `ml_pipeline.flow` orchestre validation et entraînement avec Prefect sans promotion automatique.

Le bouton « Prédiction » appelle `POST /api/outlook` (relayé par la gestion). Le service d’analyse combine les thèmes des articles affichés, donne la priorité aux publications récentes et renvoie `summary`, `directions` (avec `evidence`) et `warning`, dans une seule langue (`lang=fr` traduit tous les champs). C’est une synthèse exploratoire d’orientations de recherche, pas une prédiction certaine. L’endpoint MLOps `POST /api/forecast` conserve la prédiction des comptages annuels : le service d’analyse charge le bundle et prédit les comptages avec le modèle figé si la requête correspond à la requête d’entraînement, sinon avec les comptages annuels OpenAlex et un ajustement du même type de modèle. La réponse contient `request_id`, `model_version`, `mode` (`frozen`/`adapted`) et `source_run_id`. Chaque prévision est journalisée dans SQLite (`FORECAST_PREDICTION_DB`, volume `./data/predictions` dans Compose) pour l’évaluation ultérieure avec labels réels (`ml_pipeline.evaluate_predictions`). `/ready` et `/api/ready` exposent la disponibilité et la version du bundle. Prometheus collecte `scilens_forecast_requests_total` et `scilens_forecast_duration_seconds`; Grafana affiche les panneaux correspondants. `ml_pipeline.monitor_drift` produit un rapport KS + Evidently sur Python 3.12+ ; le repli KS est explicite sur Python 3.11 ou avec `--no-evidently`, et une panne Evidently sur Python 3.12+ fait échouer la commande au lieu d’être masquée. Aucun réentraînement automatique. Les délais du client HTTP et de la source sont réglés par `HTTP_TIMEOUT_SECONDS` et `SOURCE_TIMEOUT_SECONDS` (le délai client est supérieur au délai source). Le circuit breaker `aiobreaker` se règle par `BREAKER_FAIL_MAX` et `BREAKER_TIMEOUT_SECONDS`.

Le journal PostgreSQL ne stocke pas le contenu des articles ni les résumés; l’historique UI reste local au navigateur. Le MVP ne télécharge ni ne lit les PDF, ne fait pas de validation humaine des tendances et dépend de la couverture/métadonnée des index OpenAlex et Crossref.

Le réseau et les volumes Docker sont créés par Terraform (`infra/terraform/main.tf`). Compose les déclare `external` : `docker compose up` échoue si `terraform apply` n’a pas été exécuté, et `docker compose down` conserve les volumes.

## Kubernetes local avec kind

`infra/kind/kind-cluster.yaml` définit un cluster kind à un nœud de contrôle (plus léger sur Docker Desktop Windows ; les deux réplicas tiennent sur ce nœud). `infra/kind/up.sh` construit `scilens-backend:local`, crée le cluster, charge l’image et applique `infra/k8s` avec Kustomize après création du Secret `scilens-secrets` depuis `POSTGRES_PASSWORD` et `JWT_SECRET`. Les manifestes déploient PostgreSQL (StatefulSet + PVC), `service-analyse` (1 réplica, PVC SQLite des prédictions), `service-auth` (2 réplicas), `service-gestion` (2 réplicas) et Traefik (Service NodePort 30080, Ingress `/api/auth` vers auth et `/api` vers gestion). Le port hôte kind est `127.0.0.1:8088` pour éviter le conflit avec Compose (8080). Le frontend, MLflow et Prometheus/Grafana restent hors de ce cluster kind.

## Feature store Feast

`feast_repo/` est un projet Python isolé (Feast 0.69, pandas, PyYAML). `prepare.py` transforme les CSV annuels réels en `data/annual_features.parquet` (une ligne par requête normalisée `query_slug`, datée par `collected_at_utc`). `features.py` déclare l’entité `research_query` et la FeatureView `annual_research_features` (`article_count`, `growth_rate`, `latest_year`) avec source fichier et magasin en ligne SQLite. `client.py` réalise une jointure historique point-in-time, matérialise puis lit les valeurs en ligne. Feast ne remplace ni le registre MLflow ni le bundle figé de l’API ; les données générées `feast_repo/data/` ne sont pas versionnées.

## Livraison GHCR et Azure Container Apps

Le workflow CI ajoute les jobs `feast`, `kubernetes` (cluster kind + validation serveur des manifestes), `publish` (image backend `ghcr.io/<owner>/<repo>:<sha>` sur push `main`) et `deploy` (connexion Azure par OIDC, mise à jour des trois Container Apps, contrôle HTTP de `/api/health` et `/api/ready`). Le job `deploy` est ignoré sans variable `AZURE_CLIENT_ID`. L’image backend contient `backend/run_service.py` et démarre le service choisi par `SCILENS_APP_MODULE` et `PORT`, ce qui permet d’utiliser la même image pour gestion, analyse et auth. `infra/azure/deploy-manual.sh` et `infra/azure/setup-oidc.sh` fournissent le parcours manuel et la configuration OIDC ; PostgreSQL reste externe via `DATABASE_URL` et le journal SQLite de l’analyse est éphémère dans l’exemple Azure.
