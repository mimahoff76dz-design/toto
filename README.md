# FAIR VALUE — Global Automotive Valuation

**Version:** 0.3.1 · **Statut:** préproduction technique · **Langue:** français · **API externes à l'exécution:** aucune.

FAIR VALUE est une application web autonome destinée à structurer une estimation automobile par pays, modèle, année, kilométrage et état. Elle comprend un frontend responsive, une API FastAPI, une base SQLite, un moteur déterministe et explicable, un catalogue de départ, la gestion des devises, les comparables locaux, une galerie photo par version, des rapports PDF et un espace FAIR DATA protégé.

> **Important :** cette version est un socle logiciel préproduction. Elle n'est pas une cote mondiale validée. Le nombre de pays référencés n'est pas le nombre de marchés pour lesquels les prix sont connus. Une estimation sans comparables suffisants reste explicitement indicative.

## Fonctionnalités testées

- Référentiel local de 249 pays et devises principales, sans appel réseau.
- Recherche et sélection de 63 versions de véhicules issues de 41 marques (catalogue initial de démonstration).
- Saisie de l'année, kilométrage en km ou miles, accident, dommage structurel, airbags, réparations, peinture, rayures, bosses, corrosion, mécanique, habitacle, entretien, propriétaires, importation et options.
- Moteur explicable : dépréciation de référence, ajustement kilométrique, facteurs de marché explicitement vérifiés, ajustements d'état et coût de réparation estimatif.
- Intégration de ventes comparables locales récentes, datées, explicitement vérifiées, dotées d'un taux FX vérifié et correspondant à la version / au marché sélectionnés.
- Seuil conservateur : au moins **10 comparables** sont nécessaires avant d'afficher « valeur étayée par comparables ». De 3 à 9 comparables, l'influence du marché reste faible et le résultat est signalé comme limité ; en dessous de 3, le prix est indicatif.
- Le taux local est calculé uniquement si le taux FX est explicitement `VERIFIED`, daté de moins de 7 jours et non futur. Les taux intégrés dans la démo sont périmés et ne sont pas utilisés pour afficher un prix local.
- Photos d'inspection privées : chaque utilisateur peut consulter ses propres photos uniquement via sa session ; elles ne sont pas servies depuis le dossier public.
- Galerie photo publique par véhicule : import individuel ou ZIP, vues extérieur / intérieur / détail, avec confirmation et trace de la source ou de la licence. La photo principale de la galerie devient l'image de couverture du modèle.
- Conversion / normalisation des images en WebP, suppression des métadonnées EXIF, validation du vrai format, des dimensions et des tailles.
- Historique, détail et PDF d'estimation isolés par cookie de session invité.
- Administration protégée par secret fort : véhicules, taux FX, facteurs de marché, facteurs réparation, ventes comparables, photos, import ZIP, export JSON et rapport de qualité.
- Contrôles de préparation au lancement : couverture catalogue, taux récents, comparables, pays, couverture photo, clé admin et backtest temporel.
- PWA installable et ressources statiques mises en cache ; le moteur serveur est requis pour les estimations.

## Limites de précision — à ne pas masquer

Le catalogue embarqué ne contient que 63 fiches tarifaires de démonstration. Les 52 taux FX initiaux sont `DEMO` et datés du 1er janvier 2025. Ils doivent être remplacés par des fichiers de taux vérifiés avant tout usage commercial. La base de prix n'est pas un historique mondial de ventes conclues.

Le prix de référence neuf (MSRP) et les coefficients de dépréciation par segment sont des hypothèses de départ, pas des prix d'occasion observés. Le score « confiance » mesure la complétude des données, jamais une probabilité de précision. La fourchette de prix n'est pas un intervalle statistique validé.

Le backtest disponible est un contrôle temporel de la méthode de comparables sur les lignes de transactions importées. Il ne prouve pas, à lui seul, la précision de tous les ajustements du moteur (accident, équipements, peinture, réparation, fiscalité, importation) et il ne compense pas un échantillon non représentatif.

L'analyse automatique des dégâts sur les images, le décodage VIN, les règles fiscales exhaustives, les matrices de coûts par atelier, la valeur résiduelle des options, les modifications, et une couverture tarifaire de tous les marchés ne sont pas encore implémentés / calibrés dans cette version.

### Conditions du statut « marché étayé »

Un résultat est qualifié de marché étayé uniquement s'il existe au moins 10 ventes comparables récentes et vérifiées pour cette version et ce pays, avec devise et taux FX récents. Cela ne constitue pas une certification experte. Toute publication commerciale mondiale doit en plus satisfaire le rapport `/api/admin/quality`, qui impose notamment :

- au moins 1 000 variantes tarifaires actives ;
- au moins 20 devises avec taux récents et vérifiés ;
- au moins 250 ventes comparables utilisables ;
- au moins 25 groupes modèle/pays avec dix ventes ou plus, couvrant 25 pays ;
- au moins 100 ventes de test dans le backtest temporel et une MAPE provisoire inférieure ou égale à 15 % ;
- une galerie photo sur au moins 80 % des fiches tarifaires ;
- une clé administrateur de production d'au moins 32 caractères.

Ces seuils sont des garde-fous minimaux, non une preuve définitive de précision.

## Démarrage local — Windows

Prérequis : Python 3.11 ou supérieur.

Double-cliquez sur `start_fair_value.bat`. Le script crée un environnement virtuel, installe les dépendances et génère une clé administrateur aléatoire si `FAIR_VALUE_ADMIN_KEY` n'est pas déjà définie. La clé est affichée dans la console : conservez-la pour accéder à FAIR DATA.

Ouvrez <http://127.0.0.1:8000>. Documentation API : <http://127.0.0.1:8000/api/docs>.

## Démarrage manuel

```bash
python -m venv .venv
# Windows PowerShell : .venv\\Scripts\\Activate.ps1
# macOS / Linux : source .venv/bin/activate
pip install -r requirements-dev.txt
```

Créez une clé forte et définissez-la avant le serveur :

```powershell
# PowerShell
$env:FAIR_VALUE_ADMIN_KEY = (python -c "import secrets; print(secrets.token_urlsafe(48))")
$env:APP_ENV = "development"
uvicorn app.main:app --reload
```

```bash
# macOS / Linux
export FAIR_VALUE_ADMIN_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
export APP_ENV=development
uvicorn app.main:app --reload
```

## Données et administration FAIR DATA

La clé administrateur est conservée en mémoire côté navigateur et transmise par `X-Admin-Key` uniquement aux routes `/api/admin/*`. Ne la placez jamais dans le code, le dépôt Git ou des captures d'écran.

- Importez d'abord un catalogue précis : marque, modèle, génération, finition, motorisation, années et MSRP sourcé. Une ligne du catalogue n'est pas nécessairement valorisable si sa version n'est pas correctement identifiée.
- Dans la bibliothèque photo, sélectionnez la version exacte puis importez ses images par type de vue. La photo doit être autorisée pour un usage commercial et sa source / licence doit être consignée.
- Pour un import massif, utilisez le ZIP avec le format `vehicle_id/exterior/photo.jpg` ou `vehicle_id/interior/photo.jpg`, etc. Le ZIP est limité à 100 Mo, 2 000 fichiers et 250 Mo décompressés.
- Pour les taux FX, `units_per_usd` signifie le nombre d'unités de la devise cible pour 1 USD. Utilisez `VERIFIED` uniquement avec source et date de référence fiables. Les taux de démonstration ne sont jamais utilisés pour la conversion locale.
- Les facteurs de marché et de réparation doivent être documentés par pays, datés, sourcés et `VERIFIED`. Les facteurs expirent après 90 jours.
- Les ventes comparables doivent être des ventes conclues réellement documentées, pas des prix d'annonce. L'import conserve la source texte, la date, la version, le pays, la devise, le kilométrage et le prix. L'administrateur est responsable de l'exactitude de l'indicateur `verified`.
- Vérifiez régulièrement `GET /api/admin/quality` et corrigez chacun des bloqueurs avant une commercialisation de masse.

## Routes API principales

| Route | Fonction |
|---|---|
| `GET /api/health` | Santé du serveur / version / volumes |
| `GET /api/meta` | Pays, devises, taux, couverture catalogue |
| `GET /api/brands` / `GET /api/vehicles` | Marques et variantes tarifaires disponibles |
| `GET /api/vehicles/{id}/photos` | Galerie de la version sélectionnée |
| `POST /api/photos` | Téléverser une photo privée d'inspection |
| `GET /api/photos/{photo_id}` | Lire une photo privée de la session |
| `POST /api/valuation` | Calculer et sauvegarder une estimation |
| `GET /api/history` | Historique privé de la session |
| `GET /api/valuation/{id}/report.pdf` | Rapport PDF privé |
| `POST /api/admin/fx-rates` | Actualiser un taux FX |
| `POST /api/admin/vehicles` / `catalog/import` | Ajouter / importer des variantes valorisables |
| `POST /api/admin/comparables/import` | Importer des ventes conclues comparables |
| `POST /api/admin/vehicles/{id}/photos` | Galerie par fiche véhicule |
| `POST /api/admin/photo-library/import-zip` | Import massif de photos |
| `POST /api/admin/market-factors` | Facteur de marché national documenté |
| `POST /api/admin/repair-factors` | Facteur de réparation national documenté |
| `GET /api/admin/quality` | Rapport de préparation et bloqueurs de lancement |
| `GET /api/admin/export` | Export du catalogue, des taux, ventes, photos et facteurs |

## Configuration et stockage persistant

Variables :

- `FAIR_VALUE_ADMIN_KEY` : secret d'administration (minimum 32 caractères en production).
- `APP_ENV` : `development` ou `production`.
- `FAIR_VALUE_DB` : chemin de base SQLite.
- `FAIR_VALUE_PRIVATE_UPLOAD_DIR` : répertoire privé des photos d'inspection.

Le `docker-compose.yml` monte un volume persistant `/data` pour la base et les photos privées, et un volume séparé `/app/static/uploads` pour les galeries publiques. Les photos d'inspection ne doivent jamais être placées dans `static/`.

**Vercel serverless avec disque éphémère n'est pas adapté à cette configuration SQLite / fichiers locaux.** Pour une mise en production initiale, utilisez un hôte Docker avec volumes persistants, HTTPS, sauvegardes, surveillance et contrôle d'accès. Une migration PostgreSQL peut être prévue avant la montée en charge multi-instance.

## Tests

```bash
python -m pytest -q
node --check static/app.js
python -m compileall -q app
```

La suite couvre les routes API principales, les calculs, l'absence de taux utilisable, comparables, règles de marché, facteurs réparation, import ZIP, validation d'images, isolement des historiques / photos, contrôle d'accès et rapport PDF.


## Catalogue mondial hiérarchique (2016–2026)

Le catalogue technique est désormais séparé en trois niveaux relationnels :

1. **Modèles** (catalog_models) : constructeur, nom du modèle et plage d'années.
2. **Générations** (catalog_generations) : génération, années et carrosserie.
3. **Motorisations** (catalog_engines) : libellé moteur, carburant, cylindres, cylindrée, puissance, couple, boîte, transmission intégrale, performances et dimensions.

Les variantes importées sont également exposées dans le catalogue véhicule historique pour préserver la compatibilité de l'application. Elles portent pricing_available=false et un MSRP nul tant qu'un prix de référence vérifié n'a pas été ajouté. L'API d'estimation refuse ces fiches : elles ne peuvent donc pas produire une valeur artificielle.

### Import du référentiel ouvert

Le jeu gor3a/vehicle-makes-models fournit un CSV d'environ 31 520 variantes moteur, 3 640 modèles et 8 102 générations à l'échelle mondiale. L'importateur filtre les générations qui chevauchent 2016–2026 et conserve la source et la licence. Les années de fin vides sont traitées comme des générations toujours en cours.

**Attention licence :** les données sont sous ODbL 1.0. L'attribution à vehicle-makes-models et autoevolution.com est requise. Une base adaptée diffusée publiquement doit être proposée sous ODbL (partage à l'identique). Vérifiez cette obligation avant toute redistribution commerciale du catalogue. Le code de l'application et la base de données doivent rester distingués juridiquement.

Depuis Windows PowerShell, après avoir défini les deux variables d'environnement :

```powershell
$env:FAIR_VALUE_BASE_URL = "https://VOTRE-SERVICE.onrender.com"
$env:FAIR_VALUE_ADMIN_KEY = "VOTRE_CLE_ADMIN"
python scripts/import_global_catalog.py
```

Le script télécharge le CSV source puis l'envoie à POST /api/admin/catalog/import-hierarchy. Il n'écrit pas le CSV dans le dépôt et n'expose pas la clé dans les arguments de commande. L'import est également disponible dans FAIR DATA / Admin via le champ d'import CSV.

### API hiérarchique

| Route | Fonction |
|---|---|
| GET /api/catalog/models?q=&brand=&limit=&offset= | Rechercher les modèles |
| GET /api/catalog/models/{model_id}/generations | Lister les générations |
| GET /api/catalog/generations/{generation_id}/engines | Lister les motorisations et spécifications |
| GET /api/catalog/models/{model_id}/photos | Galerie du modèle |
| POST /api/admin/catalog/import-hierarchy | Importer le CSV hiérarchique |
| POST /api/admin/catalog/models/{model_id}/photos | Ajouter une photo avec auteur, licence, URL source et attribution |

Les photos ne sont pas téléchargées automatiquement depuis des moteurs de recherche. Chaque image doit avoir une licence compatible, un auteur, une source et une attribution enregistrés. Le stockage actuel reste local : une solution persistante est nécessaire sur Render avant de charger une grande bibliothèque photo.

## Pistes de données ouvertes à évaluer (non incluses automatiquement)

- **VehiclesDB / Hugging Face** : dataset CC BY 4.0 de quelque 16,5 k lignes de modèles, avec marque, modèle, types de carrosserie, pays et années de vie ; le niveau de détail ne suffit pas à lui seul pour des finitions / motorisations précises. Source : https://huggingface.co/datasets/vehiclesdb/vehiclesdb
- **ForCar Open Data** : agrégats de prix demandés sur le marché américain, notamment 7 699 lignes par modèle / année, publiés sous CC BY 4.0. Ce sont des prix d'annonces agrégés, pas des transactions conclues : ils doivent rester un indicateur distinct. Source : https://forcar.org/open-data/
- **CarImages Rights Index** : environ 83,6 k lignes de métadonnées de photos avec URL source, auteur et champs de licence. La licence du fichier d'index ne rend pas automatiquement chaque photo libre : il faut vérifier la licence et l'attribution image par image. Source : https://huggingface.co/datasets/carimages/carimages-rights

Aucun de ces jeux n'est téléchargé ou intégré dans le catalogue livré par défaut. Toute importation future doit conserver attribution, licence, date, provenance et politique de partage à l'identique.
