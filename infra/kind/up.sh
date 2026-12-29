#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CLUSTER_NAME="${KIND_CLUSTER_NAME:-scilens}"
CONTEXT="kind-${CLUSTER_NAME}"
IMAGE="${SCILENS_IMAGE:-scilens-backend:local}"
POSTGRES_USER="${POSTGRES_USER:-scilens}"
POSTGRES_DB="${POSTGRES_DB:-scilens}"

: "${POSTGRES_PASSWORD:?Définir POSTGRES_PASSWORD dans l'environnement}"
: "${JWT_SECRET:?Définir JWT_SECRET (au moins 32 caractères) dans l'environnement}"
if [ "${#JWT_SECRET}" -lt 32 ]; then
  echo "JWT_SECRET doit contenir au moins 32 caractères." >&2
  exit 1
fi

echo "1/5 Construction de l'image ${IMAGE}"
docker build -t "${IMAGE}" "${ROOT}/backend"

echo "2/5 Création du cluster kind ${CLUSTER_NAME}"
if ! kind get clusters | grep -qx "${CLUSTER_NAME}"; then
  kind create cluster --name "${CLUSTER_NAME}" --config "${ROOT}/infra/kind/kind-cluster.yaml"
fi
kind load docker-image "${IMAGE}" --name "${CLUSTER_NAME}"

echo "3/5 Création du namespace et du Secret"
kubectl --context "${CONTEXT}" apply -f "${ROOT}/infra/k8s/namespace.yaml"
kubectl --context "${CONTEXT}" -n scilens create secret generic scilens-secrets \
  --from-literal=POSTGRES_PASSWORD="${POSTGRES_PASSWORD}" \
  --from-literal=JWT_SECRET="${JWT_SECRET}" \
  --from-literal=DATABASE_URL="postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/${POSTGRES_DB}" \
  --dry-run=client -o yaml | kubectl --context "${CONTEXT}" apply -f -

echo "4/5 Déploiement des manifestes Kubernetes"
kubectl --context "${CONTEXT}" apply -k "${ROOT}/infra/k8s"

echo "5/5 Attente des déploiements"
kubectl --context "${CONTEXT}" -n scilens rollout status statefulset/postgres --timeout=180s
kubectl --context "${CONTEXT}" -n scilens rollout status deployment/service-analyse --timeout=180s
kubectl --context "${CONTEXT}" -n scilens rollout status deployment/service-auth --timeout=180s
kubectl --context "${CONTEXT}" -n scilens rollout status deployment/service-gestion --timeout=180s
kubectl --context "${CONTEXT}" -n scilens rollout status deployment/traefik --timeout=180s

echo "SciLens est déployé sur http://127.0.0.1:8088 (API via Traefik)."
echo "Vérifier : kubectl --context ${CONTEXT} -n scilens get pods,svc,ingress"
