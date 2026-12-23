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
Le modèle reste une extrapolation indicative, sans intervalle d'incertitude.
