<<<<<<< HEAD
# SciLens MVP

Prototype francophone de recherche scientifique. Il interroge OpenAlex ou Crossref, filtre les publications par domaine et années, et propose des résumés extractifs basés sur les résumés disponibles. L’historique est conservé localement dans le navigateur.

## Prérequis

- Node.js 20+ et pnpm 11+
- Python 3.11+

## Démarrage local

À la racine du projet, installer les dépendances frontend :

```bash
pnpm install
```

Créer l’environnement Python et installer les dépendances backend :

**Windows (PowerShell)**

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

Dans deux terminaux depuis la racine du projet, démarrer le backend :

**Windows (PowerShell)**

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

Dans l’autre terminal, démarrer le frontend :

```bash
pnpm dev
```

Ouvrir http://localhost:3000. Le proxy Vite transmet `/api` au backend sur le port 8000.

## Fonctionnalités et limites du prototype

La recherche est réelle, via les API publiques OpenAlex et Crossref. La fonction de résumé est une baseline extractive qui réorganise les phrases des résumés bibliographiques ; elle n’appelle pas de modèle génératif et n’analyse pas les PDF. La synthèse multi-articles indique les titres et liens utilisés. La base managée est provisionnée pour les évolutions, mais l’historique MVP est stocké dans le navigateur.
=======
# scilens
SciLens est un prototype francophone de recherche scientifique. Il explore OpenAlex et Crossref pour trouver des publications, les filtrer par domaine et période, puis générer des résumés extractifs et une synthèse multi-articles avec liens vers les sources.
>>>>>>> 9de50c05396865159c8c26bbfc4b164365f5b6a7
