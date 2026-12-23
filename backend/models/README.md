# Bundles figés

Ce dossier est copié dans l'image Docker du backend (`backend/Dockerfile`).

La promotion est explicite et séparée de l'entraînement MLflow :

```bash
poetry -C backend run python -m ml_pipeline.promote_model \
  --input ../data/raw/medical_ml_annual.csv \
  --model linear_ols \
  --bundle-output models/forecast_bundle.json
```

Les bundles JSON générés ne sont pas commités. Ils sont produits avant `docker compose up --build`.

L’endpoint `POST /api/forecast` (relayé par `service-gestion`) charge ce bundle. Si sa requête d’entraînement correspond à la requête affichée, il prédit avec le modèle figé. Sinon, il récupère les comptages annuels OpenAlex de la requête sur la même période, ajuste le même type de modèle et prédit. Le chemin est réglable par `FORECAST_BUNDLE_PATH` (par défaut `backend/models/forecast_bundle.json`, soit `/app/models/forecast_bundle.json` dans le conteneur). Sans bundle, l’endpoint répond 503 ; si OpenAlex est indisponible, il répond 502.
Le modèle reste une extrapolation indicative, sans intervalle d'incertitude.
