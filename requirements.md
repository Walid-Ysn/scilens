# Exigences SciLens

## Recherche documentaire

- Recherche par mots-clés/sujet avec sélection du domaine, de la source autorisée (OpenAlex ou Crossref), des années min/max et d’une limite de 5, 10, 20 ou 50 résultats. Une plage d’années inversée doit produire une erreur claire.
- Le tri permet de classer par pertinence, date ou citations. Les cartes affichent les métadonnées disponibles, le lien/DOI, la source, l’accès ouvert et la langue retenue.
- N’accepter que les notices dont le titre et le résumé bibliographique attestent un texte français ou anglais par classification locale. La métadonnée du fournisseur seule n’est pas une preuve suffisante. Écarter les textes trop courts ou de confiance insuffisante; expliquer que les résultats peuvent donc être moins nombreux que la limite.

## Résumés et tendances

- Résumer individuellement chaque notice à partir de son résumé bibliographique disponible.
- Synthétiser les articles sélectionnés, ou tous les résultats si aucune sélection n’est faite, et afficher les références utilisées.
- Estimer une tendance descriptive à partir des années et thèmes trouvés et présenter explicitement les limites : l’extrapolation linéaire locale n’est pas une prédiction validée.
- Ne pas prétendre avoir lu le texte intégral lorsque seuls les résumés bibliographiques sont disponibles.

## Historique et authentification

- L’interface conserve les recherches récentes dans le navigateur; le service de gestion enregistre les paramètres des recherches dans PostgreSQL lorsque la base est disponible.
- Le service auth distinct permet inscription/connexion, mots de passe Argon2 et JWT signés expirables. Le frontend dispose d’un écran de connexion/inscription et transmet le jeton; `AUTH_REQUIRED` reste désactivé par défaut dans Compose pour ne pas bloquer les appels directs à l’API.

## Architecture et qualité

- Traefik est le point d’entrée; les services FastAPI séparés sont gestion, analyse et auth. La gestion délègue à l’analyse par HTTPX et peut vérifier les JWT avec auth. Docker Compose fournit réseau privé, DNS, PostgreSQL et volume persistant.
- Valider les paramètres, fournir des erreurs HTTP compréhensibles, protéger les secrets par variables d’environnement et ne pas commiter de secrets.
- Maintenir des tests automatiques pour validation de recherche, flux interservices, JWT et détection des langues; tester le build frontend. Le déploiement complet se fait par Docker Compose, après création du réseau et des volumes par Terraform (`infra/terraform`).
- Superviser les services : chaque service FastAPI expose `/metrics`, Prometheus collecte ces métriques et celles de Traefik, Grafana affiche un tableau de bord provisionné.

## Préparation progressive du volet ML

- Première étape : collecter une série annuelle réelle par requête avec source, période, filtre linguistique déclaré et date de collecte, puis valider sa complétude. Le collecteur OpenAlex actuel expose clairement que les agrégats `language:en|fr` reposent sur la métadonnée fournisseur et ne vérifient pas chaque texte.
- Pandas et scikit-learn sont isolés dans le groupe Poetry `ml`; ils ne sont pas injectés dans tous les conteneurs applicatifs. Aucun modèle ne doit être entraîné avant disponibilité d’un historique réel et d’une validation chronologique.
- Modèles et évaluation : référence naïve (`last_value`), régression linéaire et régression de Poisson, backtesting chronologique par horizon, métriques MAE/RMSE/déviance de Poisson.
- Suivi MLflow : le script `ml_pipeline.train_candidate` journalise les expériences et enregistre une version candidate (tag `promotion_status=candidate`, alias `candidate`). La promotion est explicite via `ml_pipeline.promote_model`, qui exporte un bundle JSON figé copié dans l’image Docker du backend.
- DVC nécessite un stockage distant défini; il sera ajouté avant de versionner des jeux de données volumineux. Prometheus et Grafana sont intégrés; Evidently est la deuxième étape.
