# SciLens MVP

SciLens est un prototype de recherche bibliographique. Il interroge OpenAlex ou Crossref, conserve uniquement les articles dont le titre et le résumé bibliographique sont détectés localement comme français ou anglais, et permet de résumer une notice, de synthétiser plusieurs résultats ou d’estimer des tendances descriptives. Le frontend est réalisé avec React/Vite; le backend Python est organisé en services FastAPI indépendants.

## Prérequis et démarrage

- Docker Engine avec le plugin Docker Compose
- Node.js 20+ et pnpm

À la racine du dépôt, créez `.env` depuis `.env.example`, puis définissez au minimum `POSTGRES_PASSWORD` et `JWT_SECRET` (clé aléatoire d’au moins 32 caractères). En PowerShell :

```powershell
Copy-Item .env.example .env
# Modifiez .env, puis :
docker compose up --build -d
docker compose ps
Invoke-RestMethod http://localhost:8080/api/health
```

Le fichier actif est `compose.yaml`. L’API est exposée via Traefik sur `http://localhost:8080`. Dans un autre terminal :

```powershell
pnpm install
pnpm dev
```

Ouvrez `http://localhost:3000`. Pour arrêter les conteneurs : `docker compose down`. Le volume PostgreSQL est conservé; `docker compose down -v` supprime aussi les données.

## Architecture

Le backend suit une architecture microservices : plusieurs services FastAPI distincts, déployables/réplicables indépendamment, communiquent par HTTP sur le réseau Docker privé. Traefik sert de point d’entrée.

| Service | Responsabilité |
| --- | --- |
| `service-gestion` | API publique, validation, journalisation PostgreSQL et orchestration |
| `service-analyse` | Connecteurs OpenAlex/Crossref, filtre linguistique, résumés extractifs et estimation de tendances |
| `service-auth` | Inscription, connexion, hachage Argon2 et émission/vérification de JWT |
| `postgres` | Journal des paramètres de recherche |
| `traefik` | Routage `/api/auth/*` vers auth et des autres routes `/api/*` vers gestion |

La gestion appelle l’analyse via HTTPX, en utilisant le DNS Compose; le réseau interne n’expose pas directement l’analyse. Le diagramme détaillé est dans [architecture.md](architecture.md). Les exigences sont dans [requirements.md](requirements.md).

## Authentification

L’API auth est présente, mais le frontend courant ne possède pas d’écran de connexion. Pour que le MVP reste utilisable dès le démarrage, `AUTH_REQUIRED` vaut `false` par défaut. Les endpoints auth sont `/api/auth/register`, `/api/auth/login` et `/api/auth/me`; ne mettez `AUTH_REQUIRED=true` que lorsque le client transmet effectivement un JWT.

## Langues, résumés et tendances

OpenAlex est préfiltré par langue, puis le service d’analyse vérifie localement le texte du titre et du résumé; Crossref est vérifié de la même façon, car sa métadonnée de langue est facultative. Le filtre est volontairement strict : texte suffisant (au moins 60 lettres), confiance de détection d’au moins 0,80, et code `en` ou `fr`. Les notices sans résumé exploitable sont écartées, donc le nombre de résultats peut être inférieur à la limite demandée.

Les résumés individuels et la synthèse multi-articles sont extractifs et s’appuient sur les résumés bibliographiques fournis par les sources, pas sur les PDF. La tendance applique une régression linéaire aux nombres annuels de résultats et prolonge mécaniquement ce signal sur trois ans; c’est une estimation descriptive locale, non une prédiction validée ni un modèle entraîné. Elle dépend fortement de la requête, de la source, de la période et de l’échantillon.

## Vérification

```bash
pnpm build
uv tool run --from poetry poetry -C backend run pytest -q
```

Le démarrage Docker intégré n’a pas été exécuté dans l’environnement de développement de ce correctif.
