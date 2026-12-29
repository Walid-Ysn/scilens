#!/usr/bin/env bash
set -euo pipefail

: "${RESOURCE_GROUP:?Définir RESOURCE_GROUP (groupe Azure dédié)}"
: "${IMAGE:?Définir IMAGE (ex. ghcr.io/compte/scilens:<commit>)}"
: "${DATABASE_URL:?Définir DATABASE_URL (PostgreSQL externe, ex. Azure Database for PostgreSQL)}"
: "${JWT_SECRET:?Définir JWT_SECRET (au moins 32 caractères)}"

LOCATION="${LOCATION:-westeurope}"
ENVIRONMENT="${ENVIRONMENT:-env-scilens-demo}"
BASE_NAME="${BASE_NAME:-scilens-demo}"
GHCR_USERNAME="${GHCR_USERNAME:-}"
GHCR_TOKEN="${GHCR_TOKEN:-}"

if [ "${#JWT_SECRET}" -lt 32 ]; then
  echo "JWT_SECRET doit contenir au moins 32 caractères." >&2
  exit 1
fi

API_NAME="${BASE_NAME}-api"
ANALYSE_NAME="${BASE_NAME}-analyse"
AUTH_NAME="${BASE_NAME}-auth"

registry_args=()
if [ -n "${GHCR_USERNAME}" ] && [ -n "${GHCR_TOKEN}" ]; then
  registry_args=(--registry-server ghcr.io --registry-username "${GHCR_USERNAME}" --registry-password "${GHCR_TOKEN}")
fi

az extension add --name containerapp --upgrade
az provider register --namespace Microsoft.App --wait
az provider register --namespace Microsoft.OperationalInsights --wait
az group create --name "${RESOURCE_GROUP}" --location "${LOCATION}"
if ! az containerapp env show --name "${ENVIRONMENT}" --resource-group "${RESOURCE_GROUP}" >/dev/null 2>&1; then
  az containerapp env create --name "${ENVIRONMENT}" --resource-group "${RESOURCE_GROUP}" --location "${LOCATION}"
fi

# service-analyse : accès interne uniquement. Le journal SQLite /tmp est éphémère
# dans Container Apps ; utiliser un stockage persistant ou une base externe en production.
az containerapp create \
  --name "${ANALYSE_NAME}" \
  --resource-group "${RESOURCE_GROUP}" \
  --environment "${ENVIRONMENT}" \
  --image "${IMAGE}" \
  --ingress internal \
  --target-port 8001 \
  --env-vars \
    SCILENS_APP_MODULE=service_analyse.main:app \
    PORT=8001 \
    FORECAST_BUNDLE_PATH=models/forecast_bundle.json \
    FORECAST_PREDICTION_DB=/tmp/forecast.db \
    SOURCE_TIMEOUT_SECONDS=15 \
    MLFLOW_EXPERIMENT_NAME=scilens-annual-forecast \
    MLFLOW_ENABLE_ASYNC_TRACE_LOGGING=true \
  --cpu 0.5 --memory 1.0Gi --min-replicas 1 --max-replicas 1 \
  ${registry_args[@]+"${registry_args[@]}"}

az containerapp create \
  --name "${AUTH_NAME}" \
  --resource-group "${RESOURCE_GROUP}" \
  --environment "${ENVIRONMENT}" \
  --image "${IMAGE}" \
  --ingress internal \
  --target-port 8002 \
  --secrets database-url="${DATABASE_URL}" jwt-secret="${JWT_SECRET}" \
  --env-vars \
    SCILENS_APP_MODULE=service_auth.main:app \
    PORT=8002 \
    DATABASE_URL=secretref:database-url \
    JWT_SECRET=secretref:jwt-secret \
    JWT_EXPIRE_MINUTES=30 \
  --cpu 0.5 --memory 1.0Gi --min-replicas 1 --max-replicas 1 \
  ${registry_args[@]+"${registry_args[@]}"}

ANALYSE_FQDN=$(az containerapp show --name "${ANALYSE_NAME}" --resource-group "${RESOURCE_GROUP}" --query properties.configuration.ingress.fqdn --output tsv)
AUTH_FQDN=$(az containerapp show --name "${AUTH_NAME}" --resource-group "${RESOURCE_GROUP}" --query properties.configuration.ingress.fqdn --output tsv)

az containerapp create \
  --name "${API_NAME}" \
  --resource-group "${RESOURCE_GROUP}" \
  --environment "${ENVIRONMENT}" \
  --image "${IMAGE}" \
  --ingress external \
  --target-port 8000 \
  --secrets database-url="${DATABASE_URL}" \
  --env-vars \
    SCILENS_APP_MODULE=service_gestion.main:app \
    PORT=8000 \
    DATABASE_URL=secretref:database-url \
    ANALYSIS_SERVICE_URL="http://${ANALYSE_FQDN}" \
    AUTH_SERVICE_URL="http://${AUTH_FQDN}" \
    AUTH_REQUIRED=false \
    HTTP_TIMEOUT_SECONDS=20 \
    SOURCE_TIMEOUT_SECONDS=15 \
    BREAKER_FAIL_MAX=5 \
    BREAKER_TIMEOUT_SECONDS=20 \
  --cpu 0.5 --memory 1.0Gi --min-replicas 1 --max-replicas 1 --revisions-mode single \
  ${registry_args[@]+"${registry_args[@]}"}

APP_HOST=$(az containerapp show --name "${API_NAME}" --resource-group "${RESOURCE_GROUP}" --query properties.configuration.ingress.fqdn --output tsv)
echo "API SciLens : https://${APP_HOST}"
curl --fail --silent --show-error \
  --retry 12 --retry-delay 10 --retry-all-errors \
  --connect-timeout 10 --max-time 20 \
  "https://${APP_HOST}/api/health"
echo
curl --fail --silent --show-error \
  --retry 12 --retry-delay 10 --retry-all-errors \
  --connect-timeout 10 --max-time 20 \
  "https://${APP_HOST}/api/ready"
echo
