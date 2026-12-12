# SciLens MVP

Prototype francophone de recherche scientifique. Il interroge OpenAlex ou Crossref, filtre par discipline et période, puis résume les notices bibliographiques disponibles. L’interface React conserve son historique sur cet appareil. Le backend Python est séparé en services de gestion et d’analyse derrière Traefik.

## Prérequis

- Docker Engine avec le plugin Docker Compose
- Node.js 20+ et pnpm 11+
- Python 3.11+ et Poetry 2+ si vous exécutez les services Python hors de Docker

## Démarrage local recommandé

À la racine du projet, préparez les variables locales et démarrez les services Python et PostgreSQL :

```bash
cp .env.example .env
# Modifiez POSTGRES_PASSWORD et JWT_SECRET dans .env.
# Générez une clé avec : python3 -c 'import secrets; print(secrets.token_urlsafe(48))'
# Puis lancez :
docker compose up --build
```

Traefik expose l’API sur `http://localhost:8080`. Dans un second terminal, installez puis démarrez l’interface :

```bash
pnpm install
pnpm dev
```

Ouvrez `http://localhost:3000`. Vite transmet les routes `/api` à Traefik. Arrêtez les services avec `docker compose down`. Le volume `postgres_data` est conservé ; `docker compose down -v` le supprime.

Pour répliquer un service : `docker compose up --build --scale service-gestion=2`. Le DNS interne Docker Compose permet aux conteneurs de se joindre par nom de service.

## Développement Python hors Docker

Depuis la racine :

```bash
poetry -C backend install
poetry -C backend run uvicorn service_gestion.main:app --host 0.0.0.0 --port 8000 --reload
```

Ce lancement seul ne démarre ni PostgreSQL ni le service d’analyse ; pour le flux applicatif complet, utilisez Docker Compose.

## Architecture Python

- **Traefik** : point d’entrée HTTP et équilibrage des instances.
- **Service de gestion FastAPI** : validation, journalisation PostgreSQL et orchestration.
- **Service d’analyse FastAPI** : recherche OpenAlex/Crossref, résumés, synthèses et tendances.
- **Service d’authentification FastAPI** : inscription, connexion, mots de passe hachés Argon2 et jetons JWT.
- **HTTPX et aiobreaker** : appels asynchrones et coupe-circuit entre services.
- **pydantic-settings et Docker Compose** : configuration typée et découverte DNS interne.
- **PostgreSQL** : paramètres et date des recherches dans une table dédiée.

La spécification complète est dans [architecture.md](architecture.md) et les exigences dans [requirements.md](requirements.md).

Les endpoints d’authentification sont `/api/auth/register`, `/api/auth/login` et `/api/auth/me`. La protection des routes de recherche et de synthèse par JWT est activée avec `AUTH_REQUIRED=true`. Elle reste inactive (`false`) par défaut car l’interface actuelle ne présente pas encore de formulaire de connexion.

## Dépannage Docker Engine 29 (Windows PowerShell)

Les versions antérieures de Traefik peuvent utiliser une API Docker trop ancienne et échouer à interroger Docker Engine 29, même si le socket est monté correctement. Le Compose de ce projet utilise Traefik `v3.8.2`, qui comprend la négociation automatique de version de l’API Docker. Après mise à jour, depuis le dossier du projet :

```powershell
docker compose down
docker compose pull traefik
docker compose up --build -d
docker compose ps
docker compose logs --tail 50 traefik
Invoke-RestMethod http://localhost:8080/api/health
```

`docker compose down` conserve les données PostgreSQL ; n’ajoutez pas `-v` sauf si vous souhaitez supprimer le volume de la base. L’état de santé attendu contient `"status": "ok"`.

## Limites du prototype

Les résumés sont extractifs et utilisent le résumé bibliographique fourni par la source ; le MVP ne lit pas les PDF. La synthèse fusionne des extraits et cite les notices utilisées. L’estimation de tendance prolonge descriptivement les occurrences annuelles de la sélection ; ce n’est pas une prédiction validée. PostgreSQL journalise les demandes, tandis que l’historique consultable reste stocké dans le navigateur.
