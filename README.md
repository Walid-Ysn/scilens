# SciLens MVP\n\nPrototype francophone de recherche scientifique. Il interroge OpenAlex et affiche des publications réelles avec leur PDF en accès libre, filtrées par période. L’application ne génère aucun texte. L’historique est conservé dans le navigateur.\n\n## Architecture

```mermaid
flowchart TD
    UI[Interface web] --> T[Traefik : API Gateway et load balancer]
    T -->|/api| G[Service Gestion : FastAPI]
    G -->|REST : HTTPX et aiobreaker| A[Service Analyse : FastAPI]
    G --> DB[(PostgreSQL : données des demandes)]
```

| Besoin | Solution |
| --- | --- |
| Point d’entrée HTTP | Traefik |
| Découverte de services | DNS interne de Docker Compose (`analyse`, `postgres`) |
| Répartition de charge | Traefik devant 2 instances de `gestion` |
| Appels entre services | `httpx.AsyncClient` |
| Résilience | `aiobreaker` et délais d’attente HTTPX |
| Configuration | Variables injectées par Compose, lues avec `pydantic-settings` |

Le service Gestion (`backend/gestion`) interroge les sources et enregistre les demandes. Le service Analyse (`backend/analyse`) filtre les publications (période, PDF, doublons) ; il n’est pas exposé à l’extérieur.

## Prérequis

- Docker avec Docker Compose
- Node.js 20+ et pnpm 11+

## Démarrage local

Démarrer le backend (Traefik, services et base) :

```bash
docker compose up --build -d
```

Dans un autre terminal, démarrer le frontend :

```bash
pnpm install
pnpm dev
```

Ouvrir http://localhost:3000. Le proxy Vite transmet `/api` à Traefik sur le port 8000. Le tableau de bord Traefik est sur http://localhost:8080.

Pour changer la configuration, copier `.env.example` en `.env`.

## Vérifier l’architecture

Répartition de charge (le champ `instance` alterne) :

```bash
curl http://localhost:8000/api/health
```

Demandes enregistrées :

```bash
docker compose exec postgres psql -U scilens -d scilens -c "SELECT * FROM demandes ORDER BY id DESC LIMIT 10"
```

Circuit breaker : arrêter l’analyse, lancer plusieurs recherches depuis l’interface (502 puis 503), puis relancer le service. Le circuit se referme après 30 secondes.

```bash
docker compose stop analyse
docker compose start analyse
```

## Fonctionnalités et limites du prototype\n\nSeules les publications disposant d’un PDF en accès libre sont affichées ; certains éditeurs peuvent néanmoins en bloquer l’ouverture. PostgreSQL enregistre les demandes, mais l’historique affiché dans l’interface reste stocké dans le navigateur.\n