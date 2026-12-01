# Traitement et utilisation des données

Version 0.3 : marche, vélo, voiture et transports publics. Les commentaires
en français dans le code accompagnent ce guide.

## Fichiers

| Fichier | Fonctions importantes |
|---|---|
| [`ecotrajets.py`](../ecotrajets.py) | `HttpClient`, `fetch_ors`, `parse_gpx`, `fetch_transit`, `normalize_transit`, `ImpactClient` |
| [`moteur.py`](../moteur.py) | `search_places`, `compare`, `roadside`, `public_transport`, `load_demo`, `csv_export`, `geojson_export` |
| [`app.py`](../app.py) | Saisie, déclenchement des calculs, état de session, carte, tableau et graphique |
| [`cartographie.py`](../cartographie.py) | `add_route` : styles par mode, pointillés piétons et légende |
| [`assets/carte_adaptive.js`](../assets/carte_adaptive.js) | Hauteur de la carte adaptée à la fenêtre du navigateur |
| [`configurer.py`](../configurer.py) | Saisie locale des clés et du contact |
| [`exemples/`](../exemples/) | Instantanés terrestres pour la démonstration |
| [`tests/`](../tests/) | Vérifications des transformations et de l'interface |

```mermaid
flowchart TD
    U[Points, date et options] --> M[moteur.py : compare]
    M --> C[ecotrajets.py : collecte et harmonisation]
    O[openrouteservice : GPX/XML] --> C
    T[Transitous : JSON] --> C
    I[Impact CO2 : JSON] --> C
    C --> R[Trajets et tronçons communs]
    R --> H[moteur.py : occupation et stationnement]
    H --> V[app.py : carte et résultats]
    F[OpenStreetMap : fond] --> V
    V --> E[Exports CSV, JSON et GeoJSON]
```

## openrouteservice

`fetch_ors()` choisit le profil marche, vélo ou voiture. Il envoie les paramètres
par POST en JSON, mais demande une **réponse GPX/XML native**.
`parse_gpx()` lit les points `rtept` et les totaux de `rte`, en vérifiant XML,
coordonnées et valeurs. Il évite d'ajouter une seconde fois les données des points
aux totaux de route.

Le résultat contient `source`, `mode`, `distance_m`, `duration_s` et `geometry`.
Le carbone reste initialement inconnu. En interne, les coordonnées sont latitude
puis longitude ; ORS et GeoJSON attendent l'ordre inverse, converti explicitement.

## Transitous

`fetch_transit()` interroge MOTIS avec les points et une date munie de son
fuseau. Les accès/sorties se font à pied et les modes demandés sont terrestres.
Jusqu'à trois propositions sont reçues. Après harmonisation,
`keep_fastest_transit()` conserve uniquement celle dont `elapsed_s` est minimal :
durée porte à porte, marche et attentes comprises. À égalité, la première est
conservée. Le carbone n'est demandé que pour le trajet retenu. Ce choix concerne
les propositions effectivement reçues, sans garantie d'optimum sur tout le réseau.

`normalize_transit()` :

1. Écarte les propositions comportant un tronçon annulé.
2. Renomme les champs et explicite les unités.
3. Décode les polylines avec la précision du fournisseur.
4. Utilise la distance fournie ou approxime la longueur du tracé avec `path_distance()`.
5. Conserve `distance_method` et laisse `None` si ni distance ni tracé ne sont disponibles.
6. Distingue voyage, attente initiale et attentes aux correspondances.

`public_transport()` prépare l'affichage. Le temps total comparé inclut
l'attente depuis l'heure demandée. Les tronçons alimentent carte, étapes et carbone.

## Impact CO2

`MODE_IDS` rapproche les modes des catégories : marche → 30, vélo → 7,
voiture → 4, grande vitesse → 2, régional → 15, bus → 9, etc.
ICE → catégorie TGV et S-Bahn → catégorie RER sont des analogies pédagogiques,
sans validation de facteurs spécifiques à l'Allemagne.

`ImpactClient.estimate()` convertit les mètres en kilomètres, demande l'impact
pour **1 km**, puis le multiplie par la distance exacte. La linéarité à 100 km
a été vérifiée au premier jalon. La construction est incluse et la voiture
est demandée pour un occupant (`occupencyRate=1`, orthographe de l'API).

`enrich()` complète les émissions des trajets ou tronçons et n'affiche un total
que si chaque contribution est calculable. `roadside()` répartit ensuite le
résultat automobile entre les occupants choisis. Un zéro pour la marche est
celui du périmètre du fournisseur, pas l'affirmation d'un cycle de vie sans impact.

## Géocodage et fond de carte

`search_places()` interroge Pelias/HeiGIT, filtre sur l'Allemagne et réduit les
résultats à `nom`, `lat`, `lon`. Cela prépare un point, sans calculer son trajet.
Folium dessine les points et tracés ; le navigateur charge les tuiles
OpenStreetMap, qui ne fournissent pas ici les distances ni les émissions.

## Croisement et hypothèses

`compare()` valide la demande, prépare les clients, demande les trois modes
ORS puis les correspondances Transitous. Chaque trajet est enrichi avec
Impact CO₂. Exemple : **marche → train → marche**, avec une estimation carbone
pour la distance de chaque tronçon, comparée au parcours automobile ORS.

`Options` conserve seulement occupation et stationnement. Ces hypothèses
proviennent de l'utilisateur, pas des API. Le stationnement ajoute du temps ;
ses émissions sont hors périmètre du calcul de déplacement. Marche/vélo
restent des durées en mouvement sans pauses ni nuitées.

Une erreur d'un fournisseur est conservée sans effacer les autres résultats.
Les valeurs inconnues restent indisponibles plutôt que remplacées par zéro.

## Modèle commun, affichage et exports

Les dictionnaires Python contiennent `mode`, `distance_m`, `geometry`,
`elapsed_s` (temps total comparé), `initial_wait_s`, `carbon_kg`, `legs`,
`source` et `distance_method`. Le bundle de schéma `0.3` conserve aussi demande,
hypothèses, date et erreurs. Les unités internes sont mètres, secondes et kg CO₂e/personne.

`app.py` démarre avec deux points non choisis et sans bundle ; il ne charge aucun
exemple. La sélection des deux points active le calcul. La carte occupe toute la
largeur et la hauteur disponibles dès son affichage. Les quatre résultats sont
dans un panneau superposé, constitué de boutons Streamlit dans le conteneur
`route_results`. Un clic met à jour `selected_route_id` avant le nouveau rendu :
`add_route()` reçoit alors le trajet choisi, sans relancer `compare()`. Le panneau
ne transmet pas de clic géographique à la carte. Les modes indisponibles restent
visibles mais désactivés ; les détails et exports sont sous la carte.
`fit_map_to_viewport()` ajoute le script local `assets/carte_adaptive.js` au rendu
Folium. Celui-ci mesure la hauteur disponible de la fenêtre parente, redimensionne
la carte et prévient Streamlit de la nouvelle hauteur de son cadre. Le calcul
est refait au redimensionnement et à l'ouverture du panneau latéral. Aucun
fournisseur n'est interrogé pour adapter l'affichage.

Le fond Folium (tuiles, contrôles et script initial) reste constant, avec la clé
`ecotrajets_map`. Marqueurs et lignes sont placés dans un `FeatureGroup` transmis
par `feature_group_to_add`, que streamlit-folium remplace sur la carte existante.
Mettre un tracé ou un `fit_bounds` variable dans le fond changerait son empreinte
et recréerait le composant, même avec une clé explicite. Le fond Python est donc
reconstruit à l'identique à chaque passage, sans réutiliser un objet Folium déjà
muté par le composant. `fit_points_when_changed()` accompagne la couche dynamique
et recentre uniquement si les coordonnées des points ont changé. Le suivi du
calcul reste dans un emplacement fixe du panneau latéral ; les avertissements
ont également un conteneur fixe. Cela préserve la position du composant dans
l'interface lorsque ces messages apparaissent ou disparaissent.

Le zoom et le déplacement sont conservés lors d'un changement de mode ou d'un
calcul sur les mêmes points. Cela ne bloque pas le chargement normal de nouvelles
tuiles après déplacement/zoom, ni la recréation après rafraîchissement complet
de la page. Voir l'[exemple officiel de mise à jour dynamique](https://github.com/randyzwitch/streamlit-folium/blob/master/examples/pages/dynamic_map_vs_rerender.py).
Après une recherche, le bundle est conservé dans `st.session_state`. La synthèse et le graphique
retiennent une proposition par mode. Il n'y a qu'un trajet public dans le
panneau cliquable, le tableau et les exports. La même sélection est appliquée aux
résultats déjà présents dans une session ouverte avant la mise à jour.

`cartographie.add_route()` dessine une ligne par tronçon avec sa propre couleur
selon `leg['mode']`, et des pointillés pour `WALK`, y compris lors des accès et
correspondances. La légende ne présente que les modes possédant un tracé ; une
géométrie absente ne crée pas de liaison artificielle. Le survol précise le mode,
la ligne et les arrêts disponibles. Cet affichage ne modifie ni les distances,
ni les durées, ni les émissions.

`csv_export()` produit un tableau par trajet ; l'interface exporte le JSON
complet ; `geojson_export()` fournit les géométries avec provenance. Les étapes
sans tracé, comme le stationnement, n'apparaissent pas dans le GeoJSON.

## Conservation et formats

- `.env` : clés/contact, local et ignoré par Git.
- `.cache/*.bin` : réponses HTTP brutes, réutilisables selon leur âge.
- `st.session_state` : points, choix et résultats pendant la session.
- `exemples/*.json` : instantanés datés avec `snapshot=True`, réservés aux tests
  et à la documentation ; non chargés par l'interface.
- Téléchargements : résultats exportés explicitement par l'utilisateur.

Le cache est réutilisé 5 minutes pour les correspondances, 24 h pour ORS,
carbone et géocodage. Le hachage URL/corps nomme les fichiers sans chiffrer
les réponses ; les caches périmés ne sont pas tous supprimés automatiquement.
Les exemples ont des tracés allégés identifiés par `geometry_simplified`, avec
les valeurs calculées d'origine conservées.

Trois sources principales restent croisées, avec **deux familles d'entrée :
GPX/XML et JSON**. Les exports CSV/GeoJSON ne constituent pas des sources.
Une troisième famille d'entrée n'est pas revendiquée. L'interopérabilité repose
sur l'harmonisation et le croisement des parcours, distances, horaires et facteurs carbone.

Voir [`SOURCES.md`](SOURCES.md) pour les références et conditions, et
[`VALIDATION.md`](../VALIDATION.md) pour les contrôles.
