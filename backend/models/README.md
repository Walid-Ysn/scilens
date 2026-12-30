# Bundles figés

Ce dossier est copié dans l'image Docker du backend (`backend/Dockerfile`). Le bundle figé `forecast_bundle.json` et son manifeste sont versionnés avec le code afin que l'image publiée sur GHCR contienne le modèle validé ; les autres fichiers JSON générés restent ignorés. Le bundle doit être produit par la promotion explicite ci-dessous avant `docker compose up --build` ou la publication GHCR.

La promotion est explicite, séparée de l'entraînement, et passe par le registre MLflow après quality gate :

```bash
poetry -C backend run python -m ml_pipeline.train_candidate \
  --input ../data/raw/ai_research_annual.csv --report-output reports/ai_candidate.json
poetry -C backend run python -m ml_pipeline.promote_model \
  --version N --bundle-output models/forecast_bundle.json
```

Remplacer `N` par la version acceptée (`quality_gate=passed`). La commande écrit `forecast_bundle.json` atomiquement, avec `model_version`, `run_id`, provenance et règles du quality gate. L'ancien champion devient l'alias MLflow `previous` ; pour un retour arrière, promouvoir de nouveau son numéro de version puis redémarrer l'analyse.

L’endpoint `POST /api/forecast` (relayé par `service-gestion`) reste la prévision quantitative des comptages annuels ; le bouton « Prédiction » de l’interface utilise `POST /api/outlook` pour les orientations de recherche qualitatives. `POST /api/forecast` charge ce bundle. Si la requête affichée correspond à la requête d’entraînement, il prédit avec le modèle figé. Sinon, il récupère les comptages annuels OpenAlex de la requête sur la même période, ajuste le même type de modèle et prédit. Le chemin est réglable par `FORECAST_BUNDLE_PATH` (par défaut `backend/models/forecast_bundle.json`, soit `/app/models/forecast_bundle.json` dans le conteneur). Sans bundle, l’endpoint répond 503 ; si OpenAlex est indisponible, il répond 502. Chaque prévision est journalisée dans SQLite (`FORECAST_PREDICTION_DB`) et renvoie `request_id`, `model_version`, `mode` et `source_run_id`.

Le modèle reste une extrapolation indicative, sans intervalle d'incertitude.
