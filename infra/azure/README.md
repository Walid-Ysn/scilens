# Déploiement Azure avec GHCR

Le workflow GitHub Actions publie l’image backend complète sur GHCR, avec le tag du commit. Azure Container Apps exécute cette même image pour les trois services SciLens grâce à la variable `SCILENS_APP_MODULE` lue par `backend/run_service.py`.

| Application Container Apps | Image et commande | Accès |
| --- | --- | --- |
| `<base>-api` (`service-gestion`) | `python run_service.py`, `SCILENS_APP_MODULE=service_gestion.main:app`, port 8000 | Externe HTTPS |
| `<base>-analyse` (`service-analyse`) | `SCILENS_APP_MODULE=service_analyse.main:app`, port 8001 | Interne |
| `<base>-auth` (`service-auth`) | `SCILENS_APP_MODULE=service_auth.main:app`, port 8002 | Interne |

PostgreSQL reste une base externe : fournir `DATABASE_URL` (par exemple Azure Database for PostgreSQL). Le journal SQLite des prévisions est écrit dans `/tmp/forecast.db` dans le conteneur d’analyse, donc éphémère dans cette démonstration. Pour une exploitation durable, utiliser un stockage persistant ou une base externe.

## Déploiement manuel

Prérequis : Azure CLI connecté, abonnement actif, image GHCR publiée par le workflow (publique ou identifiants `GHCR_USERNAME`/`GHCR_TOKEN`), base PostgreSQL accessible depuis Azure.

```bash
export RESOURCE_GROUP="rg-scilens-demo"
export LOCATION="westeurope"
export IMAGE="ghcr.io/<compte>/scilens:<commit>"
export DATABASE_URL="postgresql://utilisateur:motdepasse@serveur.postgres.database.azure.com:5432/scilens?sslmode=require"
export JWT_SECRET="remplacer-par-un-secret-de-32-caracteres-minimum"
# Facultatif si l'image GHCR est privée :
# export GHCR_USERNAME="<compte-github>"
# export GHCR_TOKEN="<jeton-avec-read:packages>"
./infra/azure/deploy-manual.sh
```

Le script crée le groupe dédié, l’environnement Container Apps et les trois applications, puis vérifie `https://<fqdn>/api/health` et `https://<fqdn>/api/ready`.

Pour simplifier l’exemple, la gestion utilise `AUTH_REQUIRED=false`. Mettre `true` après avoir vérifié le flux de connexion frontend.

## Déploiement automatique par OIDC

Une seule fois, avec Azure CLI connecté :

```bash
export GITHUB_REPO="<compte>/<depot>"
export RESOURCE_GROUP="rg-scilens-demo"
./infra/azure/setup-oidc.sh
```

Le script crée une application Microsoft Entra, son identité de service, attribue le rôle `Contributor` sur le groupe dédié et configure la confiance OIDC pour la branche `main`. Il affiche les variables à créer dans GitHub (`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP`, `AZURE_CONTAINER_APP_GESTION`, `AZURE_CONTAINER_APP_ANALYSE`, `AZURE_CONTAINER_APP_AUTH`). Aucun mot de passe Azure permanent n’est stocké dans GitHub.

Ensuite, sur un push sur `main` : tests → publication de l’image GHCR → connexion Azure par OIDC → mise à jour des trois Container Apps → contrôle HTTP de l’API publique. Le job `deploy` est ignoré tant que la variable `AZURE_CLIENT_ID` n’est pas définie.

## Retour arrière et nettoyage

```bash
# Revenir à une image précédente (remplacer <commit> par un commit déjà publié)
az containerapp update --name scilens-demo-api --resource-group "$RESOURCE_GROUP" \
  --image "ghcr.io/<compte>/scilens:<commit>"
# Attention : mettre aussi à jour analyse et auth si nécessaire.

# Supprimer toutes les ressources de démonstration
az group delete --name "$RESOURCE_GROUP"
```

Le frontend React/Vite n’est pas déployé par ce exemple ; l’API est exposée sur le FQDN public de l’application `gestion`. MLflow, Prometheus et Grafana restent disponibles localement via Compose.
