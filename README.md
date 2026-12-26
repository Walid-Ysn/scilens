# SciLens MVP

SciLens est un prototype de recherche bibliographique. Il interroge OpenAlex ou Crossref, conserve uniquement les articles dont le titre et le résumé bibliographique sont détectés localement comme français ou anglais, et permet de résumer une notice, de synthétiser plusieurs résultats ou d’estimer des tendances descriptives. Le frontend est réalisé avec React/Vite; le backend Python est organisé en services FastAPI indépendants.

## Prérequis et démarrage

- Docker Engine avec le plugin Docker Compose
- Terraform 1.5 ou plus récent
- Node.js 20+ et pnpm

À la racine du dépôt, créez `.env` depuis `.env.example`, puis définissez au minimum `POSTGRES_PASSWORD` et `JWT_SECRET` (clé aléatoire d’au moins 32 caractères). En PowerShell :

```powershell
Copy-Item .env.example .env
# Modifiez .env, puis :
$env:DOCKER_HOST = "npipe:////./pipe/docker_engine"
terraform -chdir=infra/terraform init
terraform -chdir=infra/terraform apply
docker compose up --build -d
docker compose ps
Invoke-RestMethod http://localhost:8080/api/health
```

Le réseau Docker `scilens` et les volumes (PostgreSQL, Prometheus, Grafana) sont créés par Terraform; Compose les utilise comme ressources externes. Voir `infra/terraform/README.md`.

Le fichier actif est `compose.yaml`. L’API est exposée via Traefik sur `http://localhost:8080`. Dans un autre terminal :

```powershell
pnpm install
pnpm dev
```

Ouvrez `http://localhost:3000`. Pour arrêter les conteneurs : `docker compose down`. Le volume PostgreSQL est conservé; `docker compose down -v` supprime aussi les données.

## Architecture

Le backend suit une architecture microservices : plusieurs services FastAPI distincts, déployables/réplicables indépendamment, communiquent par HTTP sur le réseau Docker privé. Traefik sert de point d’entrée.

| Service | Responsabilité |
| --- | --- |
| `service-gestion` | API publique, validation, journalisation PostgreSQL et orchestration (2 instances par défaut derrière Traefik) |
| `service-analyse` | Connecteurs OpenAlex/Crossref, filtre linguistique, résumés extractifs et estimation de tendances |
| `service-auth` | Inscription, connexion, hachage Argon2 et émission/vérification de JWT |
| `postgres` | Journal des paramètres de recherche |
| `prometheus` | Collecte les métriques des services FastAPI et de Traefik sur le réseau privé |
| `grafana` | Tableaux de bord Grafana sur `http://localhost:3001`, source Prometheus provisionnée |
| `traefik` | Routage `/api/auth/*` vers auth et des autres routes `/api/*` vers gestion |

La gestion appelle l’analyse via HTTPX, avec des délais configurables et un circuit breaker `aiobreaker`, en utilisant le DNS Compose; le réseau interne n’expose pas directement l’analyse. Traefik répartit les requêtes entre les instances (2 réplicas de gestion par défaut, modifiables avec `docker compose up --scale service-gestion=3`). Le diagramme détaillé est dans [architecture.md](architecture.md). Les exigences sont dans [requirements.md](requirements.md).

## Authentification

Le frontend possède un écran de connexion/inscription (`AuthGate`) et transmet le JWT dans l’en-tête `Authorization: Bearer`. Dans Compose, `AUTH_REQUIRED` vaut encore `false` par défaut pour ne pas bloquer les appels directs à l’API; mettez `AUTH_REQUIRED=true` pour exiger la vérification du jeton par la gestion. Les endpoints auth sont `/api/auth/register`, `/api/auth/login` et `/api/auth/me`.

## Langues, résumés et tendances

OpenAlex est préfiltré par langue, puis le service d’analyse vérifie localement le texte du titre et du résumé; Crossref est vérifié de la même façon, car sa métadonnée de langue est facultative. Le filtre est volontairement strict : texte suffisant (au moins 60 lettres), confiance de détection d’au moins 0,80, et code `en` ou `fr`. Les notices sans résumé exploitable sont écartées, donc le nombre de résultats peut être inférieur à la limite demandée.

Les résumés individuels et la synthèse multi-articles sont extractifs et s’appuient sur les résumés bibliographiques fournis par les sources, pas sur les PDF. La tendance applique une régression linéaire aux nombres annuels de résultats et prolonge mécaniquement ce signal sur trois ans; c’est une estimation descriptive locale, non une prédiction validée ni un modèle entraîné. Elle dépend fortement de la requête, de la source, de la période et de l’échantillon.

Le bouton « Prédiction » de l’interface appelle `POST /api/forecast`. L’endpoint charge le bundle ML figé (`backend/models/forecast_bundle.json`, chemin réglable par `FORECAST_BUNDLE_PATH`). Si la requête affichée correspond à la requête d’entraînement du bundle, il utilise directement le modèle figé. Pour toute autre requête, il récupère les comptages annuels OpenAlex de cette requête sur la même période, ajuste le même type de modèle, puis renvoie le nombre annuel de publications prédit. Sans bundle, il répond 503 ; si OpenAlex est indisponible, il répond 502 avec un message explicite.

## Vérification

```bash
pnpm build
poetry -C backend install --with dev --with ml
poetry -C backend run pytest -q
docker compose config --quiet
terraform -chdir=infra/terraform fmt -check
terraform -chdir=infra/terraform init -backend=false
terraform -chdir=infra/terraform validate
```

La CI GitHub Actions (`.github/workflows/ci.yml`) exécute ces mêmes contrôles. Le groupe Poetry `ml` est nécessaire pour les tests ML (pandas, scikit-learn); MLflow est une dépendance principale du backend.

## Supervision (Prometheus et Grafana)

Chaque service FastAPI expose ses métriques Prometheus sur `/metrics` (réseau privé uniquement, via `prometheus-fastapi-instrumentator`). Prometheus collecte ces métriques et celles de Traefik. Grafana démarre avec la source Prometheus et le tableau de bord « SciLens — Vue d’ensemble » déjà provisionnés : `http://localhost:3001`. Les identifiants viennent de `GRAFANA_ADMIN_USER` et `GRAFANA_ADMIN_PASSWORD` (`admin` / `admin` par défaut dans Compose, à changer dans `.env`). Prometheus n’est pas publié sur l’hôte; il reste joignable par Grafana via le réseau Docker.

## Première étape ML : construire un historique annuel réel

Un collecteur expérimental est disponible dans `backend/ml_pipeline/collect_openalex_yearly.py`. Il demande à OpenAlex des comptages agrégés par année pour une requête réelle, avec son filtre de langues déclaré `en|fr`, puis écrit un CSV traçable. La récupération se fait à la demande : aucun jeu de données artificiel n’est utilisé ni commité. La clé OpenAlex est facultative pour les petits essais; pour un usage répété, la documentation officielle recommande une clé gratuite.

Installer séparément les outils de préparation/modélisation, sans alourdir les conteneurs de l’application :

```powershell
poetry -C backend install --with ml
# Facultatif, si une clé OpenAlex personnelle est configurée :
$env:OPENALEX_API_KEY = "votre_clé"
poetry -C backend run python -m ml_pipeline.collect_openalex_yearly `
  --query "machine learning in medicine" --year-min 2010 --year-max 2025 `
  --output ../data/raw/medical_ml_annual.csv
```

**Limite importante :** `group_by` retourne des comptages fondés sur la langue déclarée par OpenAlex; ce n’est pas une validation locale des titres/résumés article par article comme dans le filtre de l’interface. Le CSV marque explicitement cette provenance. Une comparaison exploratoire peut mesurer les erreurs chronologiques sur ces agrégats, mais ne valide pas encore une prédiction fondée sur des textes tous confirmés FR/EN. Avant intégration au produit, il faudra qualifier cette limite ou récupérer et classifier les notices individuellement.

Comparer le baseline naïf, la régression linéaire et la régression de Poisson avec validation walk-forward par horizons (sans mélange aléatoire des années) :

```powershell
poetry -C backend run python -m ml_pipeline.compare_models `
  --input ../data/raw/intelligence_artificielle_2000_2025.csv `
  --metrics-output ../data/raw/intelligence_artificielle_metrics.csv `
  --backtest-output ../data/raw/intelligence_artificielle_backtest.csv `
  --forecast-output ../data/raw/intelligence_artificielle_forecast.csv `
  --minimum-training-years 10 --horizon 3
```

Pandas et scikit-learn sont dans le groupe Poetry optionnel `ml`. MLflow est une dépendance principale : le service d'analyse trace ses opérations vers l'expérience `scilens-annual-forecast`.

Suivi MLflow et version candidate (stockage SQLite local par défaut dans `data/mlflow/`, ignoré par Git) :

```powershell
poetry -C backend run python -m ml_pipeline.train_candidate `
  --input ../data/raw/medical_ml_annual.csv `
  --minimum-training-years 10 --horizon 3
```

La commande journalise les métriques et artefacts, puis enregistre le meilleur modèle comme version candidate (tag `promotion_status=candidate`, alias `candidate`). Promotion explicite : elle est séparée de l’entraînement et exporte un bundle JSON figé, sans scikit-learn, copié dans l’image Docker du backend (`backend/models/`).

```powershell
poetry -C backend run python -m ml_pipeline.promote_model `
  --input ../data/raw/medical_ml_annual.csv --model linear_ols `
  --bundle-output models/forecast_bundle.json
```

DVC attendra le choix d’un stockage distant pour les vrais fichiers de données. Prometheus et Grafana sont intégrés (collecte des métriques et tableau de bord); Evidently reste la deuxième étape. Le réseau et les volumes Docker locaux sont décrits avec Terraform dans `infra/terraform`. Prefect/Kubeflow, Kubernetes et Feast ne sont pas nécessaires au MVP actuel.
