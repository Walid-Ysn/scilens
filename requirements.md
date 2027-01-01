# Exigences SciLens

## Recherche documentaire

- Recherche par mots-clés/sujet avec sélection du domaine, de la source autorisée (OpenAlex ou Crossref), des années min/max et d’une limite de 5, 10, 20 ou 50 résultats. Une plage d’années inversée doit produire une erreur claire.
- Le tri permet de classer par pertinence, date ou citations. Les cartes affichent les métadonnées disponibles, le lien/DOI, la source, l’accès ouvert et la langue retenue.
- N’accepter que les notices dont le titre et le résumé bibliographique attestent un texte anglais par classification locale. La métadonnée du fournisseur seule n’est pas une preuve suffisante. Écarter les textes trop courts, français ou de confiance insuffisante; expliquer que les résultats peuvent donc être moins nombreux que la limite.
- Proposer une traduction en français à la demande (`POST /api/translate`, relayé par la gestion) pour les titres, résumés et analyses. Ne jamais mélanger deux langues dans une même réponse : les analyses sont produites en anglais, puis traduites entièrement en français quand la langue française est demandée.

## Résumés et tendances

- Résumer individuellement chaque notice à partir de son résumé bibliographique disponible.
- Synthétiser les articles sélectionnés, ou tous les résultats si aucune sélection n’est faite, et afficher les références utilisées.
- Estimer une tendance descriptive à partir des années et thèmes trouvés et présenter explicitement les limites : l’extrapolation linéaire locale n’est pas une prédiction validée. Afficher les comptages observés par année, le sens de la pente, les thèmes récurrents et la projection année par année, dans une seule langue et sans liste brute.
- Ne pas prétendre avoir lu le texte intégral lorsque seuls les résumés bibliographiques sont disponibles.

## Historique et authentification

- L’interface conserve les recherches récentes dans le navigateur; le service de gestion enregistre les paramètres des recherches dans PostgreSQL lorsque la base est disponible.
- Le service auth distinct permet inscription/connexion, mots de passe Argon2 et JWT signés expirables. Le frontend dispose d’un écran de connexion/inscription et transmet le jeton; `AUTH_REQUIRED` reste désactivé par défaut dans Compose pour ne pas bloquer les appels directs à l’API.

## Architecture et qualité

- Traefik est le point d’entrée; les services FastAPI séparés sont gestion, analyse et auth. La gestion délègue à l’analyse par HTTPX et peut vérifier les JWT avec auth. Docker Compose fournit réseau privé, DNS, PostgreSQL et volume persistant.
- Valider les paramètres, fournir des erreurs HTTP compréhensibles, protéger les secrets par variables d’environnement et ne pas commiter de secrets.
- Maintenir des tests automatiques pour validation de recherche, flux interservices, JWT et détection des langues; tester le build frontend. Le déploiement complet se fait par Docker Compose, après création du réseau et des volumes par Terraform (`infra/terraform`).
- Superviser les services : chaque service FastAPI expose `/metrics`, Prometheus collecte ces métriques et celles de Traefik, Grafana affiche un tableau de bord provisionné.

## Volet MLOps

- Collecter une série annuelle réelle par requête avec source, période, filtre linguistique déclaré et date de collecte. Les agrégats `language:en|fr` reposent sur la métadonnée fournisseur et ne vérifient pas chaque texte.
- Versionner les CSV réels avec DVC ; un contrat Pandera vérifie colonnes, types, plages, comptages non négatifs, unicité des années et texte non vide avant l’entraînement.
- Comparer référence naïve (`last_value`), régression linéaire et régression de Poisson avec backtesting chronologique et métriques MAE/RMSE/déviance de Poisson.
- Isoler Pandas, scikit-learn, Pandera, DVC, Evidently et Prefect dans le groupe Poetry `ml`; les conteneurs applicatifs ne reçoivent que le bundle JSON figé.
- Suivre les runs dans MLflow avec empreintes de données/configuration et commit Git ; appliquer un quality gate (battre la référence naïve à l’horizon 1, métriques finies, au moins 3 prédictions de backtest) et enregistrer la version candidate avec les tags `quality_gate` et `promotion_status=candidate`.
- Promouvoir explicitement une version acceptée via `ml_pipeline.promote_model --version N` : export atomique du bundle, alias `champion` et `previous`, retour arrière par promotion d’une ancienne version acceptée. Le mode `--input` reste un export local soumis au même quality gate.
- Le service de prévision expose `/ready` (et `/api/ready` via la gestion), journalise chaque prédiction dans SQLite avec `request_id` et version, et expose des métriques Prometheus de prévision. Les labels retardés réels permettent de calculer MAE/RMSE et la couverture via `ml_pipeline.evaluate_predictions`.
- Produire un rapport de dérive (`ml_pipeline.monitor_drift`) avec Evidently sur Python 3.12+ et contrôle KS de repli explicite sur Python 3.11 ou avec `--no-evidently` ; une erreur Evidently réelle doit être visible et non masquée, sans conclure à une baisse de performance ni réentraîner automatiquement.
- Orchestrer validation puis entraînement avec Prefect sans promotion automatique.
- Fournir un déploiement Kubernetes local reproductible avec kind et Kustomize : PostgreSQL, services gestion/analyse/auth, Traefik en NodePort, sondes readiness/liveness, PVC de prédictions et 2 réplicas pour la gestion et l’auth. Le Secret est créé depuis l’environnement, jamais commité.
- Fournir un feature store Feast séparé du backend applicatif : caractéristiques annuelles (`article_count`, `growth_rate`, `latest_year`) par requête normalisée, stockage offline fichier Parquet et online SQLite, jointure point-in-time et test d’intégration. Feast ne remplace ni MLflow ni le bundle figé.
- Publier l’image backend sur GHCR après les tests sur `main`, puis déployer les trois Container Apps Azure par OIDC avec vérification HTTP de `/api/health` et `/api/ready`. Fournir aussi un déploiement manuel et la configuration OIDC sans secret Azure permanent. Le bundle figé et son manifeste sont versionnés pour l’image.
