# Sources — version 0.3

Périmètre : transports terrestres en Allemagne. Mise à jour : 26 novembre 2026.

| Source principale | Données | Entrée |
|---|---|---|
| openrouteservice / HeiGIT | Parcours, distances et durées | GPX/XML |
| Transitous et ses fournisseurs | Horaires, correspondances, marches et tracés | JSON |
| Impact CO₂ / ADEME | Émissions par mode et distance | JSON |

Pelias/HeiGIT complète les coordonnées des lieux recherchés. OpenStreetMap
fournit le fond cartographique, sans calculer les trajets.

## Références officielles

- ORS : https://api.heigit.org/ et https://playground.heigit.org/
- Formats ORS : https://giscience.github.io/openrouteservice/api-reference/endpoints/directions/requests-and-return-types
- Transitous : https://transitous.org/api/ ; licences : https://transitous.org/sources/
- Contrat MOTIS : https://raw.githubusercontent.com/motis-project/motis/refs/tags/v2.11.4/openapi.yaml
- Impact CO₂ : https://impactco2.fr/doc/api ; contrat : https://impactco2.fr/api/v1/doc
- Fond de carte : https://operations.osmfoundation.org/policies/tiles/
- Attribution OSM : https://www.openstreetmap.org/copyright

## Interopérabilité

Les coordonnées, unités, fuseaux et modes sont harmonisés. Les distances de
chaque tronçon sont associées aux catégories Impact CO₂, puis les contributions
sont additionnées. Sources, méthodes, hypothèses et date restent dans les exports.

Trois sources principales sont utilisées, avec **deux familles de formats
d'entrée**. Les sorties CSV/JSON/GeoJSON ne constituent pas des sources supplémentaires.
Une troisième famille d'entrée n'est pas revendiquée dans cette version.

## Conditions et limites

Transitous : projet libre, non commercial et léger ; contact dans `User-Agent`
et crédits visibles. L'usage important doit être coordonné avec ses mainteneurs.
Le code est publié sous licence MIT sur https://github.com/NatlaPathai/trajet_CO2.

OpenStreetMap : navigation interactive avec attribution, sans téléchargement
massif ni mode hors ligne. Les tuiles sont mises en cache par le navigateur.

Impact CO₂ : facteurs français sans correction allemande. La licence du code
ne remplace pas les conditions des données fournisseurs.

Les exemples sont historiques, avec géométries réduites à 24 points par tronçon
et signalées par `geometry_simplified`. Les valeurs calculées restent conservées.
