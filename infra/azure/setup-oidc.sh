#!/usr/bin/env bash
set -euo pipefail

: "${GITHUB_REPO:?Définir GITHUB_REPO (owner/repo)}"
: "${RESOURCE_GROUP:?Définir RESOURCE_GROUP (groupe Azure déjà créé)}"

GITHUB_BRANCH="${GITHUB_BRANCH:-main}"
BASE_NAME="${BASE_NAME:-scilens-demo}"
DISPLAY_NAME="${DISPLAY_NAME:-github-scilens-deploy}"

SUBSCRIPTION_ID=$(az account show --query id --output tsv)
TENANT_ID=$(az account show --query tenantId --output tsv)

CLIENT_ID=$(az ad app create --display-name "${DISPLAY_NAME}" --query appId --output tsv)
PRINCIPAL_ID=$(az ad sp create --id "${CLIENT_ID}" --query id --output tsv)
SCOPE=$(az group show --name "${RESOURCE_GROUP}" --query id --output tsv)

# Rôle limité au groupe Azure dédié à SciLens, pas à tout l'abonnement.
az role assignment create \
  --assignee-object-id "${PRINCIPAL_ID}" \
  --assignee-principal-type ServicePrincipal \
  --role Contributor \
  --scope "${SCOPE}"

OIDC_FILE=$(mktemp)
trap 'rm -f "${OIDC_FILE}"' EXIT
cat > "${OIDC_FILE}" <<EOF
{
  "name": "github-${GITHUB_BRANCH}",
  "issuer": "https://token.actions.githubusercontent.com",
  "subject": "repo:${GITHUB_REPO}:ref:refs/heads/${GITHUB_BRANCH}",
  "audiences": ["api://AzureADTokenExchange"]
}
EOF

az ad app federated-credential create --id "${CLIENT_ID}" --parameters "${OIDC_FILE}"

cat <<EOF
Créer ces variables dans GitHub > Settings > Secrets and variables > Actions > Variables :
AZURE_CLIENT_ID=${CLIENT_ID}
AZURE_TENANT_ID=${TENANT_ID}
AZURE_SUBSCRIPTION_ID=${SUBSCRIPTION_ID}
AZURE_RESOURCE_GROUP=${RESOURCE_GROUP}
AZURE_CONTAINER_APP_GESTION=${BASE_NAME}-api
AZURE_CONTAINER_APP_ANALYSE=${BASE_NAME}-analyse
AZURE_CONTAINER_APP_AUTH=${BASE_NAME}-auth

Aucun AZURE_CLIENT_SECRET n'est requis : le workflow utilise OIDC.
EOF
