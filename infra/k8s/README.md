# Kubernetes local avec kind

Ce dossier adapte le parcours Kubernetes/kind du cours MLOps à SciLens. Les manifestes déploient PostgreSQL, les trois microservices FastAPI et Traefik comme point d’entrée unique. Le frontend React/Vite, MLflow et Prometheus/Grafana restent lancés séparément avec Compose.

## Prérequis

- Docker Desktop démarré
- `kind` et `kubectl` dans le PATH
- bundle ML figé présent dans `backend/models/forecast_bundle.json` (le promouvoir avec `ml_pipeline.promote_model` si nécessaire)

## Démarrage

```bash
export POSTGRES_PASSWORD="choisir-un-mot-de-passe-local"
export JWT_SECRET="choisir-un-secret-de-32-caracteres-minimum"
./infra/kind/up.sh
```

Le script construit `scilens-backend:local`, crée le cluster kind `scilens`, charge l’image dans le cluster, crée le Secret `scilens-secrets` à partir des variables d’environnement et applique `infra/k8s`. Le port hôte **8088** évite le conflit avec Compose sur 8080.

```bash
kubectl --context kind-scilens -n scilens get pods,svc,ingress
curl http://127.0.0.1:8088/api/health
curl http://127.0.0.1:8088/api/ready
curl -X POST http://127.0.0.1:8088/api/forecast \
  -H 'Content-Type: application/json' \
  -d '{"query":"artificial intelligence"}'
```

Tu dois obtenir deux pods `service-gestion`, deux pods `service-auth`, un pod `service-analyse`, un pod PostgreSQL et un pod Traefik. Le Deployment `service-gestion` recrée automatiquement un pod supprimé :

```bash
kubectl --context kind-scilens -n scilens get pods
kubectl --context kind-scilens -n scilens delete pod <nom-pod-gestion>
```

## Fichiers

- `infra/kind/kind-cluster.yaml` : cluster kind à un nœud de contrôle, port hôte 8088 vers le NodePort 30080. Les deux réplicas de gestion et d’auth tournent sur ce même nœud.
- `infra/k8s/` : manifestes Kustomize (`kubectl apply -k infra/k8s`).
- `secret.example.yaml` : modèle de Secret, non appliqué automatiquement. Ne jamais commiter de vrai Secret.
- `up.sh` / `down.sh` : création et suppression du cluster local.

## Limites

- Le journal SQLite des prévisions est partagé par un PVC de 512 Mi pour l’unique pod d’analyse.
- Le stockage kind utilise la classe `standard` de kind.
- Aucun Ingress TLS n’est configuré : ce déploiement sert au laboratoire local sur `127.0.0.1:8088`.
- Nettoyage : `./infra/kind/down.sh`.
