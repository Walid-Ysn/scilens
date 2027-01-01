# SciLens MVP

SciLens est un prototype de recherche bibliographique. Il interroge OpenAlex ou Crossref, conserve uniquement les articles dont le titre et le résumé bibliographique sont détectés localement comme anglais, et permet de traduire les résultats en français, de résumer une notice, de synthétiser plusieurs résultats ou d’estimer des tendances descriptives. Le frontend est réalisé avec React/Vite; le backend Python est organisé en services FastAPI indépendants.

## Prérequis et démarrage

- Docker Desktop (macOS, Windows) ou Docker Engine avec le plugin Docker Compose (Linux)
- Terraform 1.5 ou plus récent
- Node.js 20+ et pnpm

À la racine du dépôt, créez `.env` depuis `.env.example`, puis définissez au minimum `POSTGRES_PASSWORD` et `JWT_SECRET` (clé aléatoire d’au moins 32 caractères).

### Windows (PowerShell)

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

### macOS (Terminal zsh)

Installez les prérequis une seule fois :

```bash
brew install --cask docker
brew tap hashicorp/tap
brew install hashicorp/tap/terraform node pnpm
open -a Docker   # attendre que Docker Desktop soit démarré
```

Puis, à la racine du dépôt :

```bash
cp .env.example .env
# Modifiez POSTGRES_PASSWORD dans .env, puis générez un secret JWT :
openssl rand -hex 32   # coller le résultat dans JWT_SECRET
terraform -chdir=infra/terraform init
terraform -chdir=infra/terraform apply
docker compose up --build -d
docker compose ps
curl http://localhost:8080/api/health
```

Sur macOS, ne définissez pas `DOCKER_HOST` : Docker Desktop utilise le socket par défaut (`unix:///var/run/docker.sock`). Si le port `5000` est déjà pris par le récepteur AirPlay de macOS, MLflow ne peut pas démarrer : désactivez « Récepteur AirPlay » dans Réglages Système → Général → AirDrop et Handoff, ou changez le port de MLflow dans `compose.yaml`.

Le réseau Docker `scilens` et les volumes (PostgreSQL, Prometheus, Grafana) sont créés par Terraform; Compose les utilise comme ressources externes. Voir `infra/terraform/README.md`.

Le fichier actif est `compose.yaml`. L’API est exposée via Traefik sur `http://localhost:8080`. Dans un autre terminal (Windows PowerShell, Terminal macOS ou Linux) :

```bash
pnpm install
pnpm dev
```

Ouvrez `http://localhost:3000`. Pour arrêter les conteneurs : `docker compose down`. Le volume PostgreSQL est conservé; `docker compose down -v` supprime aussi les données.

## Architecture

Le backend suit une architecture microservices : plusieurs services FastAPI distincts, déployables/réplicables indépendamment, communiquent par HTTP sur le réseau Docker privé. Traefik sert de point d’entrée.

![Architecture microservices de SciLens](assets/architecture-microservices-scilens.png)

*Schéma du flux applicatif local : frontend, Traefik, services Auth, Gestion et Analyse, stockage et supervision.*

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

OpenAlex est préfiltré sur `language:en`, puis le service d’analyse vérifie localement le texte du titre et du résumé; Crossref est vérifié de la même façon, car sa métadonnée de langue est facultative. Le filtre est volontairement strict : texte suffisant (au moins 60 lettres), confiance de détection d’au moins 0,80, et code `en` uniquement. Les notices sans résumé exploitable ou détectées en français sont écartées, donc le nombre de résultats peut être inférieur à la limite demandée. Le bouton « Traduire en français » traduit les titres et résumés affichés via `POST /api/translate` (service MyMemory sans clé) ; en cas d’échec, une erreur claire est affichée et le texte d’origine reste visible.

Les résumés individuels et la synthèse multi-articles sont extractifs et s’appuient sur les résumés bibliographiques fournis par les sources, pas sur les PDF. La tendance applique une régression linéaire aux nombres annuels de résultats et prolonge mécaniquement ce signal sur trois ans; c’est une estimation descriptive locale, non une prédiction validée ni un modèle entraîné. Elle dépend fortement de la requête, de la source, de la période et de l’échantillon. La réponse indique les comptages par année, le sens de la pente, les thèmes récurrents et la projection année par année, dans une seule langue : anglais par défaut (`lang=en`), ou français intégral via `lang=fr` (traduction complète, sans mélange).

Le bouton « Prédiction » de l’interface appelle `POST /api/outlook` (relayé par la gestion). Il envoie les articles affichés et le service d’analyse renvoie une synthèse des orientations de recherche qui ressortent des thèmes les plus fréquents dans les titres et résumés récents, avec les articles d’appui. La réponse est rédigée en anglais par défaut, ou entièrement en français avec `lang=fr` (traduction de tous les champs). C’est une lecture exploratoire, pas une prédiction certaine. L’axe quantitatif MLOps reste disponible via `POST /api/forecast` : il charge le bundle ML figé (`backend/models/forecast_bundle.json`, chemin réglable par `FORECAST_BUNDLE_PATH`), utilise le modèle figé pour la requête d’entraînement ou ajuste le même modèle sur les comptages annuels OpenAlex pour une autre requête. Sans bundle, il répond 503 ; si OpenAlex est indisponible, il répond 502 avec un message explicite.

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

Chaque service FastAPI expose ses métriques Prometheus sur `/metrics` (réseau privé uniquement, via `prometheus-fastapi-instrumentator`). Prometheus collecte ces métriques et celles de Traefik. Grafana démarre avec la source Prometheus et le tableau de bord « SciLens — Vue d’ensemble » déjà provisionnés : `http://localhost:3001`. Les identifiants viennent de `GRAFANA_ADMIN_USER` et `GRAFANA_ADMIN_PASSWORD` (`admin` / `admin` par défaut dans Compose, à changer dans `.env`). Prometheus est publié sur `127.0.0.1:9090` et reste joignable par Grafana via le réseau Docker.

## MLOps : données, modèles et service de prévision

Le volet ML suit le cycle MLOps : versionner les données, valider un contrat, comparer des modèles sans mélanger les années, tracer dans MLflow, appliquer un quality gate, promouvoir explicitement, journaliser les prédictions, mesurer la dérive et évaluer avec des labels retardés. Pandas, scikit-learn, Pandera, DVC, Evidently et Prefect sont dans le groupe Poetry optionnel `ml`. Les conteneurs applicatifs n’embarquent que le bundle JSON figé.

### 1. Collecte réelle et versionnement DVC

Un collecteur est disponible dans `backend/ml_pipeline/collect_openalex_yearly.py`. Il demande à OpenAlex des comptages agrégés par année pour une requête réelle, avec le filtre de langues déclaré `en|fr`, puis écrit un CSV traçable. Aucun jeu de données artificiel n’est utilisé ni commité. La clé OpenAlex est facultative pour les petits essais.

```powershell
poetry -C backend install --with ml
# Facultatif, clé OpenAlex personnelle :
$env:OPENALEX_API_KEY = "votre_clé"
poetry -C backend run python -m ml_pipeline.collect_openalex_yearly `
  --query "machine learning in medicine" --year-min 2010 --year-max 2025 `
  --output ../data/raw/medical_ml_annual.csv
```

**Limite importante :** `group_by` repose sur la langue déclarée par OpenAlex. Ce n’est pas une validation locale des titres/résumés article par article. Le CSV marque explicitement cette provenance. Une comparaison chronologique sur ces agrégats ne valide pas une prédiction fondée sur des textes tous confirmés FR/EN.

Les trois CSV réels (`ai_research_annual.csv`, `medical_ml_annual.csv`, `sma_annual.csv`) sont suivis par DVC via leurs fichiers `.dvc`, et les octets restent hors de Git. Le remote local déclaré dans `.dvc/config.local` (ignoré par Git) pointe vers `~/scilens-dvc-store`. Sur un autre poste, déclarer un remote accessible puis restaurer les données :

```bash
poetry -C backend run python -m dvc --cd .. remote add -d --local local /chemin/vers/stockage-dvc
poetry -C backend run python -m dvc --cd .. pull
```

Le pipeline DVC est décrit dans `dvc.yaml` (stages `validate` puis `train` sur `ai_research_annual.csv`) :

```bash
poetry -C backend run python -m dvc --cd .. repro
```

DVC restaure ses sorties depuis son cache. Le suivi MLflow est un effet externe : pour créer explicitement un nouveau run et une nouvelle version, lancer `ml_pipeline.train_candidate` ou `dvc repro --force`. Conserver `dvc.lock` avec les fichiers `.dvc`.

### 2. Contrat de données Pandera

`backend/ml_pipeline/data_contract.py` vérifie les colonnes (`query`, `year`, `article_count`, `source`, `language_basis` et les colonnes optionnelles du collecteur), l’année entière, les comptages entiers non négatifs, les textes non vides, une seule requête et une seule ligne par année. Le rapport contient effectifs, plage d’années, valeurs manquantes et SHA256 du fichier.

```powershell
poetry -C backend run python -m ml_pipeline.validate_data `
  --input ../data/raw/ai_research_annual.csv --output reports/ai_data_validation.json
```

Une erreur de schéma arrête l’entraînement. L’empreinte identifie le contenu, pas sa représentativité.

### 3. Comparaison des modèles et validation chronologique

Le backtesting utilise une fenêtre croissante et ne mélange jamais les années. Trois modèles sont comparés : référence naïve (`last_value`), régression linéaire (`linear_ols`) et régression de Poisson (`poisson_regressor`). Les métriques sont MAE, RMSE et déviance de Poisson par horizon.

```powershell
poetry -C backend run python -m ml_pipeline.compare_models `
  --input ../data/raw/ai_research_annual.csv `
  --metrics-output reports/metrics.csv --backtest-output reports/backtest.csv `
  --forecast-output reports/forecast.csv --minimum-training-years 10 --horizon 3
```

### 4. MLflow Tracking, quality gate et registre

`backend/ml_pipeline/config.json` contient la politique : le candidat sélectionné à l’horizon 1 doit strictement battre `last_value`, avoir des métriques finies et au moins 3 prédictions de backtest par horizon. L’entraînement journalise les paramètres, métriques, tags de provenance (`data_sha256`, `config_sha256`, `git_commit`, Python), les artefacts d’évaluation et `bundle_source.json`. La version enregistrée reçoit les tags `quality_gate` et `promotion_status=candidate`. En cas d’échec, l’alias `candidate` n’est pas déplacé, le rapport est écrit et la commande échoue.

```powershell
poetry -C backend run python -m ml_pipeline.train_candidate `
  --input ../data/raw/ai_research_annual.csv --report-output reports/ai_candidate.json
```

MLflow est disponible sur `http://localhost:5000` (expérience `scilens-annual-forecast`) et conserve aussi les traces et le prompt `research-trend-summary`. Par défaut hors Compose, le stockage est SQLite dans `data/mlflow/`, ignoré par Git.

### 5. Promotion explicite, alias et retour arrière

La promotion est séparée de l’entraînement. Elle refuse toute version dont `quality_gate` n’est pas `passed`, télécharge `bundle_source.json`, écrit atomiquement `backend/models/forecast_bundle.json` avec `model_version`, `run_id` et provenance, puis déplace l’alias `champion` et conserve l’ancien sous l’alias `previous`.

```powershell
# Remplacer N par la version acceptée à promouvoir
poetry -C backend run python -m ml_pipeline.promote_model `
  --version N --bundle-output models/forecast_bundle.json
```

Retour arrière : promouvoir de nouveau l’ancienne version acceptée (`--version N`). Redémarrer ou reconstruire le service d’analyse pour charger le bundle. Le mode `--input` reste un export local de secours, soumis au même quality gate, avec `model_version=unregistered-manual` ; il ne déplace aucun alias MLflow.

### 6. Service de prévision, readiness, journal et métriques

`POST /api/forecast` (via la gestion) renvoie désormais `request_id`, `model_version`, `mode` (`frozen` ou `adapted`) et `source_run_id`. Chaque prévision est journalisée dans SQLite (`FORECAST_PREDICTION_DB`, par défaut `data/predictions/forecast.db` ; dans Compose `/data/predictions/forecast.db` avec le volume `./data/predictions`). Une panne du journal ne bloque pas la réponse ; la journalisation fait jusqu’à trois tentatives courtes et logue l’erreur réelle.

- `GET /ready` sur l’analyse et `GET /api/ready` sur la gestion vérifient que le bundle est disponible et exposent sa version.
- Prometheus collecte `scilens_forecast_requests_total{model,mode,result}` et `scilens_forecast_duration_seconds{mode}`. Le tableau de bord Grafana contient les panneaux de prévision.
- L’authentification reste le JWT SciLens via le service auth (`AUTH_REQUIRED`), pas la clé `X-API-Key` du cours.

### 7. Qualité réelle et labels retardés

Une prédiction n’est pas un label. Fournir un CSV `request_id,target_year,actual_count` avec des réponses réellement observées, puis calculer MAE/RMSE par version et mode, avec la couverture :

```powershell
poetry -C backend run python -m ml_pipeline.evaluate_predictions `
  --labels labels.csv --db ../data/predictions/forecast.db `
  --output reports/forecast_performance.json
```

Le script refuse les doublons et les valeurs invalides. Une couverture faible ou sélective biaise l’évaluation. Aucun réentraînement n’est déclenché automatiquement.

### 8. Dérive des entrées avec Evidently et KS

```powershell
poetry -C backend run python -m ml_pipeline.monitor_drift `
  --reference ../data/raw/ai_research_annual.csv --output-dir reports
# Avec un autre lot réel de même schéma :
poetry -C backend run python -m ml_pipeline.monitor_drift `
  --reference ../data/raw/ai_research_annual.csv --current ../data/raw/autre_serie.csv --output-dir reports
```

Sans `--current`, le script crée un scénario explicitement simulé (décalage multiplicatif ×9 des comptages) marqué `simulated=true`. Il produit `reports/drift.html` et `reports/drift.json` : test KS sur `article_count` et `growth_rate` avec correction de Bonferroni, plus rapport Evidently sur Python 3.12+ (vérifié avec Evidently 0.7.16 : HTML Evidently généré, `evidently_status=generated`). Sur Python 3.11, où Evidently 0.7 ne s’importe pas, le repli KS est explicite (`evidently_status=unsupported_python`) et signalé dans le HTML et le JSON. Toute panne Evidently sur Python 3.12+ n’est plus masquée : le repli est écrit avec `evidently_status=error`, puis la commande échoue. La CI utilise Python 3.12 et exécute un test réel de génération du rapport Evidently. Une alerte de dérive n’est pas une preuve de baisse de performance et ne remplace pas le champion.

### 9. Orchestration Prefect

```powershell
poetry -C backend run python -m ml_pipeline.flow
```

Le flow valide le CSV (une nouvelle tentative en cas d’erreur) puis entraîne sans nouvelle tentative pour éviter des versions candidates en double. Il ne promeut jamais automatiquement. Définir `MLFLOW_TRACKING_URI` pour cibler un serveur MLflow ; sinon le stockage SQLite local est utilisé.

### 10. Kubernetes local avec kind

Le parcours Kubernetes/kind du cours est adapté aux trois microservices SciLens, à PostgreSQL et à Traefik :

```bash
export POSTGRES_PASSWORD="mot-de-passe-local"
export JWT_SECRET="secret-de-32-caracteres-minimum"
./infra/kind/up.sh
```

`infra/kind/up.sh` construit `scilens-backend:local`, crée le cluster kind `scilens` (configuration `infra/kind/kind-cluster.yaml`), charge l’image, crée le Secret `scilens-secrets` depuis l’environnement puis applique `infra/k8s` avec Kustomize. L’API est exposée par Traefik sur `http://127.0.0.1:8088` (port hôte choisi pour ne pas entrer en conflit avec Compose sur 8080).

- `service-gestion` et `service-auth` ont 2 réplicas ; `service-analyse` a 1 réplica et un PVC pour le journal SQLite, car une seule instance doit écrire dans ce fichier.
- Des sondes readiness/liveness sont définies sur chaque service ; supprimer un pod de gestion montre que le Deployment le recrée.
- Les manifestes sont dans `infra/k8s` (`kubectl kustomize infra/k8s`), le modèle de Secret dans `infra/k8s/secret.example.yaml` et le nettoyage dans `infra/kind/down.sh`.
- Limite locale : pas de TLS, frontend React/Vite, MLflow, Prometheus ni Grafana dans ce cluster kind ; ces composants restent dans Compose.

### 11. Feature store Feast

Le dépôt `feast_repo/` est un environnement Python séparé qui adapte Feast aux caractéristiques annuelles SciLens (`article_count`, `growth_rate`, `latest_year` par `query_slug`). Il ne remplace pas MLflow ni le bundle figé utilisé par l’API.

```bash
cd feast_repo
poetry install --no-interaction
poetry run python prepare.py
poetry run feast apply
poetry run python client.py
poetry run pytest -q
```

`prepare.py` lit les CSV réels `data/raw/*.csv` et écrit `data/annual_features.parquet` ; `features.py` déclare l’entité, la source, la FeatureView et la matérialisation en ligne SQLite ; `client.py` fait une jointure historique point-in-time puis interroge le magasin en ligne. Les fichiers générés (`feast_repo/data/`) sont ignorés par Git.

### 12. CI/CD GitHub Actions, GHCR et Azure Container Apps

Le workflow `.github/workflows/ci.yml` ajoute :

- le job `feast` (test d’intégration Feast) et le job `kubernetes` (création d’un cluster kind en CI puis validation serveur des manifestes avec `kubectl apply --dry-run=server`) ;
- le job `publish`, sur push `main`, qui publie l’image backend sur `ghcr.io/<owner>/<repo>:<sha>` avec l’image figée du modèle ;
- le job `deploy`, sur push `main`, qui se connecte à Azure par OIDC et met à jour les trois Container Apps (`gestion`, `analyse`, `auth`) puis vérifie `/api/health` et `/api/ready` sur l’URL publique. Le job est ignoré tant que la variable GitHub `AZURE_CLIENT_ID` n’est pas configurée.

Le déploiement manuel et la configuration OIDC sont décrits dans `infra/azure/README.md` avec `infra/azure/deploy-manual.sh` et `infra/azure/setup-oidc.sh`. La même image backend sert les trois services via `SCILENS_APP_MODULE` et `PORT` (`backend/run_service.py`). Aucun secret Azure permanent n’est stocké dans GitHub ; PostgreSQL est externe (`DATABASE_URL`).

### 13. Limites et points de vigilance

- Le réseau et les volumes Docker restent décrits par Terraform (`infra/terraform`) pour Compose. Le déploiement kind et Azure réutilise les mêmes images et variables, mais ne déploie pas le frontend ni la pile MLflow/Prometheus/Grafana.
- Le bundle figé `backend/models/forecast_bundle.json` et son manifeste sont versionnés pour être embarqués dans l’image GHCR ; les autres JSON générés restent ignorés. Ne jamais commiter de secrets réels.
- Le journal SQLite des prévisions est éphémère dans l’exemple Azure (`/tmp/forecast.db`) ; prévoir un stockage persistant ou une base externe pour une exploitation durable.
- Les tests couvrent contrat, quality gate, promotion/rollback, API, journalisation, labels retardés, dérive et Feast. La CI exécute `pytest`, DVC, Feast, un cluster kind de validation, le build frontend et la validation Terraform ; la publication GHCR et le déploiement Azure dépendent de la configuration du dépôt.
- Les comptages annuels restent des agrégats OpenAlex basés sur la langue déclarée. Le quality gate porte sur le backtesting walk-forward ; aucun intervalle d’incertitude n’est calculé. Les alertes Prometheus ne sont pas routées vers une messagerie.
