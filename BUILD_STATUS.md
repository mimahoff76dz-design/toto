# FAIR VALUE — Rapport d'audit préproduction

**Version auditée :** 0.3.1  
**Date :** 12 décembre 2026  
**Décision :** `BLOCKED — NE PAS PUBLIER COMME OUTIL DE COTATION MONDIALE`

## Résumé des contrôles

| Contrôle | Résultat |
|---|---:|
| Tests automatisés Python | **38 / 38 réussis** |
| Tests HTTP sur serveur réellement démarré | **16 / 16 réussis** |
| Syntaxe JavaScript (`node --check`) | Réussie |
| Compilation Python (`compileall`) | Réussie |
| Références HTML / JavaScript | 147 IDs uniques ; 138 sélecteurs JS ; aucun ID absent |
| Ressources statiques référencées | 5 vérifiées ; aucune manquante |
| Pages docs et service worker | HTTP 200 |
| Démarrage local Uvicorn | Réussi |
| Contrôle accès administrateur | Réussi ; refus des clés invalides |
| Isolation des historiques et photos personnelles | Réussie |
| Photos de galerie catalogue | Import, lecture, définition couverture et suppression testés |
| Imports ZIP | Import et défense contre traversal testés |
| Rapports PDF | Génération et lecture HTTP testées |
| Docker build | Non exécuté : Docker CLI absent de l'environnement d'audit |
| Test visuel complet Chromium | Non exécuté : navigateur bloqué par la politique de cet environnement |

Le test HTTP a vérifié notamment : page d'accueil, santé serveur, pays/devises, marques, catalogue, estimation, historique privé, PDF, import photo privé, refus d'accès photo depuis une autre session, administration, rapport de qualité, galerie par modèle et diffusion d'une image catalogue locale.

## État réel des données livrées

- Référentiel pays : **249** entrées.
- Catalogue de tarification : **63 variantes** sur **41 marques**. Ce n'est pas un catalogue mondial complet.
- Taux FX : **52** entrées de démonstration, toutes non exploitables comme cotations actuelles. Date du jeu fourni : 2025-01-01.
- Ventes comparables vérifiées livrées : **0**.
- Galeries photo initiales : **0** dans une base vierge. Le mécanisme d'import est opérationnel, mais la bibliothèque n'est pas préremplie.
- Historique mondial des transactions : absent.
- Modèle d'analyse photographique des dommages : absent.

## Qualité et exactitude des prix

Le moteur utilise actuellement des valeurs de référence cataloguées, des courbes de dépréciation paramétriques, le kilométrage, les déclarations d'état et, lorsqu'elles existent, des ventes comparables locales. Les paramètres de dépréciation et les coûts de réparation génériques ne constituent pas à eux seuls une preuve du prix réellement payé dans un marché.

Le moteur n'utilise plus des taux FX de démonstration pour calculer une valeur locale. Un taux local doit être `VERIFIED`, daté de moins de 7 jours et non futur. Un marché est qualifié `MARKET_SUPPORTED` seulement à partir de 10 ventes locales récentes et vérifiées pour la version choisie.

Le contrôle de backtest actuellement disponible est une comparaison temporelle limitée à la médiane des ventes comparables antérieures avec un ajustement kilométrique simple. Il ne valide pas les effets d'accident, les coûts de réparation, les options, les taxes, l'importation, ni l'ensemble du modèle. Une MAPE calculée sur ces seules comparables ne doit donc pas être présentée comme la précision globale de FAIR VALUE.

## Bloqueurs de lancement mondial

Le rapport `/api/admin/quality` retourne intentionnellement `BLOCKED` sur une base vierge. Les seuils de préproduction sont :

1. 1 000 variantes tarifaires actives minimum.
2. 20 devises avec taux récents, vérifiés et sourcés minimum.
3. 250 ventes comparables récentes, vérifiées et convertibles minimum.
4. 25 groupes version/pays avec au moins dix comparables chacun, répartis sur 25 pays minimum.
5. 100 ventes de test hors entraînement minimum et MAPE provisoire inférieure ou égale à 15 %.
6. Galerie photo sur au moins 80 % des variantes tarifaires.
7. Secret d'administration d'au moins 32 caractères en production.

Ces critères sont des garde-fous initiaux, pas une certification statistique ou métier. Ils doivent être complétés par des audits de sources, des contrôles de représentativité, des tests par segment et une validation experte.

## Correctifs réalisés pendant l'audit

- Suppression du secret administrateur de secours faible ; démarrage production bloqué si le secret est absent ou trop court.
- Cookie de session invité HttpOnly et isolation des historiques, détails et PDF par session.
- Photos d'inspection privées sorties du répertoire statique public ; lecture et suppression réservées à la session propriétaire.
- Conversion des photos vers WebP pour supprimer les métadonnées EXIF ; validation du contenu réel et des dimensions.
- En-têtes de sécurité CSP, X-Frame-Options, CORP, COOP, nosniff et cache no-store pour les routes API.
- Refus des URLs d'images externes dans le catalogue ; validation que les couvertures locales existent.
- Galerie de fiche : la photo principale devient la couverture de la version ; le retrait de la photo met à jour la couverture.
- Stockage persistant des photos privées configuré dans Docker Compose.
- Seuil de comparables relevé de cinq à dix ventes pour une valeur dite étayée.
- Rejet des codes devises inconnus, des dates futures et des taux périmés.
- Export FAIR DATA élargi aux facteurs de marché et de réparation.

## Éléments non vérifiés dans cet environnement

- Build Docker : non vérifié, faute de binaire Docker.
- Navigation visuelle Chromium : non vérifiée, le navigateur de cet environnement bloque l'accès localhost.
- Pip check global signale un conflit entre un paquet `moviepy` préinstallé dans l'environnement d'outils et Pillow 12 ; `moviepy` n'est pas une dépendance de FAIR VALUE et n'est pas installé dans le Dockerfile. Les tests applicatifs eux-mêmes passent.

## Conclusion

La base logicielle 0.3.1 est exécutable et les parcours testés sont fonctionnels. **Elle n'est pas prête à être commercialisée comme estimateur précis mondial.** Il faut enrichir les données de véhicules, les références de ventes conclues, les taux FX, les coûts locaux et les photos avec des licences vérifiées, puis mesurer les erreurs sur un jeu de ventes distinct du jeu d'entraînement.
