# Sources et interopérabilité — application 0.2

Vérifications effectuées le 19 novembre 2026.

| Producteur | Données et usage | Entrée |
|---|---|---|
| HeiGIT / openrouteservice | Routes terrestres, durées et distances | GPX/XML |
| HeiGIT / Pelias | Recherche de lieux allemands | JSON |
| Transitous et ses fournisseurs | Correspondances, horaires, tracés, arrêts d’accès aéroport | JSON |
| Impact CO₂ / ADEME | Estimations d’émissions par mode et distance | JSON |
| OurAirports | Aéroports, codes IATA et coordonnées | CSV |

## Liens officiels

- ORS : https://api.heigit.org/ et https://playground.heigit.org/
- Formats ORS : https://giscience.github.io/openrouteservice/api-reference/endpoints/directions/requests-and-return-types
- Transitous : https://transitous.org/api/ ; sources et licences : https://transitous.org/sources/
- Contrat MOTIS utilisé : https://raw.githubusercontent.com/motis-project/motis/refs/tags/v2.11.4/openapi.yaml
- Impact CO₂ : https://impactco2.fr/doc/api ; contrat : https://impactco2.fr/api/v1/doc
- OurAirports : https://ourairports.com/data/
- Fond cartographique : https://operations.osmfoundation.org/policies/tiles/
- Attribution OSM : https://www.openstreetmap.org/copyright

## Transformations mises en œuvre

1. Latitude/longitude internes ; longitude/latitude dans les requêtes ORS et exports GeoJSON.
2. Mètres et secondes en interne ; kilomètres, minutes et heures dans l’interface.
3. Dates avec fuseau ; saisie et affichage Europe/Berlin, avec gestion des changements d’heure.
4. GPX : extraction des totaux de route sans additionner les mêmes données aux niveaux point et route.
5. MOTIS : décodage de polyline avec sa précision déclarée et estimation des distances manquantes.
6. Mapping des catégories de transport vers les identifiants Impact CO₂.
7. Somme des émissions par tronçon et gestion explicite des données indisponibles.
8. Aéroports CSV reliés aux points de départ/arrivée par proximité géographique ;
   recherche d’arrêts d’accès aéroport avec contrôle de proximité, puis calcul routier.
9. Sorties normalisées avec sources, méthodes, hypothèses, date et statut simulé.

Le moteur ne fait pas qu’afficher des sources côte à côte : il les relie pour
produire des trajets et des comparaisons qui ne sont proposés par aucune source seule.

## Conditions retenues

Transitous : projet libre, non commercial, léger ; contact d’application envoyé
dans `User-Agent`, lien visible vers les sources. L’usage important doit être
coordonné avec ses mainteneurs ; pas d’utilisation des serveurs internes ou d’essai.
Le code est publié sous licence MIT sur https://github.com/NatlaPathai/trajet_CO2.

OpenStreetMap : fond standard utilisé uniquement pour la navigation interactive
du visiteur, avec attribution ; pas de téléchargement massif ni de mode hors ligne.
Le cache des tuiles est celui du navigateur, selon les en-têtes du fournisseur.

OurAirports : données déclarées dans le domaine public par leur producteur,
sans garantie d’exactitude. Les codes IATA et `ident` sont conservés.

Impact CO₂ : source citée, facteurs utilisés sans modification géographique ;
la licence MIT du code n’est pas étendue aux données des fournisseurs.

Les exemples enregistrés constituent des observations datées de tests, pas des
horaires actualisés. Leurs géométries sont simplifiées à 24 points par tronçon
pour la distribution ; les valeurs calculées sont conservées et les géométries
concernées portent le champ `geometry_simplified`. Chaque source reste soumise
à ses conditions propres.
