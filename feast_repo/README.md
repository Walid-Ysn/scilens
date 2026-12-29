# Feature store Feast SciLens

Ce dossier est un environnement séparé du backend applicatif. Il reprend le volet Feast du cours MLOps pour les caractéristiques annuelles SciLens : `article_count`, `growth_rate` et `latest_year` par requête de recherche normalisée (`query_slug`).

Feast ne remplace ni le registre MLflow ni le modèle figé. Le service d’analyse continue d’utiliser `backend/models/forecast_bundle.json` ; ce dépôt sert à préparer et servir les caractéristiques partagées entre expériences et prédictions.

## Commandes

```bash
cd feast_repo
poetry install --no-interaction
poetry run python prepare.py
poetry run feast apply
poetry run python client.py
```

`prepare.py` lit les CSV réels `data/raw/*.csv` et écrit `data/annual_features.parquet` (un enregistrement par requête, daté par `collected_at_utc`). `client.py` fait une jointure historique point-in-time, matérialise les valeurs vers SQLite puis interroge le magasin en ligne.

Le test d’intégration crée un dépôt temporaire, applique les définitions et vérifie que les valeurs historiques et en ligne correspondent au dernier comptage. Il utilise un petit CSV de test versionné (`fixtures/medical_ml_annual.csv`), car les CSV bruts `data/raw/*.csv` sont gérés par DVC et ne sont pas présents dans un clone Git simple :

```bash
poetry run pytest -q
```

Les fichiers générés (`data/registry.db`, `data/online.db`, `data/annual_features.parquet`) ne sont pas versionnés.
