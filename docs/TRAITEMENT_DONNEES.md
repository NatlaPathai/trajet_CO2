# Comment les sources sont traitées et utilisées

Ce guide décrit le fonctionnement effectif de la version Python publiée.
Les commentaires du code expliquent les mêmes étapes près des instructions concernées.

## 1. Où lire le code ?

| Fichier | Rôle | Fonctions à lire en priorité |
|---|---|---|
| [`ecotrajets.py`](../ecotrajets.py) | Accès HTTP, cache, lecture des formats et harmonisation des données principales | `HttpClient.request`, `fetch_ors`, `parse_gpx`, `fetch_transit`, `normalize_transit`, `ImpactClient`, `german_airports` |
| [`moteur.py`](../moteur.py) | Collectes complémentaires, croisement des sources, hypothèses, comparaison et exports | `search_places`, `local_airports`, `update_airports`, `airport_access_point`, `compare`, `roadside`, `flight_route` |
| [`app.py`](../app.py) | Saisie des points, déclenchement des recherches, carte, tableau, graphique et téléchargements | `reset_points`, bloc `if calculate`, blocs carte et exports |
| [`configurer.py`](../configurer.py) | Saisie des paramètres d'accès, conservés dans `.env` | Bloc principal avec `getpass` et écriture de `.env` |
| [`exemples/`](../exemples/) | Instantanés de données réelles pour ouvrir une démonstration sans nouveau calcul API | `aeroports_allemands.csv`, `comparaison_reference.json`, `bilan_reference.json` |
| [`tests/`](../tests/) | Vérification de la lecture, des unités, des correspondances et de l'assemblage | `test_adaptateurs.py`, `test_moteur.py`, `test_interface.py` |

```mermaid
flowchart TD
    U[Points, date et options saisis] --> M[moteur.py : compare]
    M --> C[ecotrajets.py : collecte et harmonisation]
    O[openrouteservice : GPX/XML] --> C
    T[Transitous : JSON] --> C
    I[Impact CO2 : JSON] --> C
    A[OurAirports : CSV] --> P[moteur.py : aéroports et accès]
    P --> M
    C --> R[Trajets et tronçons au format commun]
    R --> H[moteur.py : hypothèses et assemblage]
    H --> V[app.py : carte, tableau et graphique]
    V --> E[Exports CSV, JSON et GeoJSON]
    F[OpenStreetMap : fond de carte] --> V
```

Pelias/HeiGIT fournit en complément les coordonnées d'un lieu recherché.
Transitous fournit aussi des arrêts proches des aéroports, utilisés pour estimer les accès.
Le fond OpenStreetMap est affiché dans le navigateur : il ne calcule pas les trajets.

## 2. openrouteservice : calculer les parcours terrestres

**Collecte :** `ecotrajets.fetch_ors()` choisit le profil `foot-walking`,
`cycling-regular` ou `driving-car`. Il envoie les deux points par POST en JSON,
mais demande une **réponse GPX/XML**. Le format des paramètres envoyés et celui
des données reçues peuvent donc être différents.

**Transformation :** `parse_gpx()` lit les points `rtept` du tracé, puis les
extensions de la route `rte` pour la distance et la durée totales. Il vérifie
que le XML est lisible, les coordonnées valides et les totaux disponibles.
Il n'additionne pas les extensions des points aux totaux de route.

**Utilisation :** le dictionnaire obtenu contient `mode`, `distance_m`,
`duration_s`, `geometry` et `source`. `moteur.compare()` le fait enrichir en
carbone, puis `roadside()` ajoute l'occupation et la marge de stationnement.
Le tracé sert à la carte et à l'export GeoJSON.

**Attention à l'ordre :** l'application conserve latitude puis longitude ;
les requêtes ORS et les exports GeoJSON utilisent longitude puis latitude.

## 3. Transitous : obtenir des horaires et correspondances

**Collecte :** `fetch_transit()` envoie les points et une heure avec fuseau
à l'API MOTIS de Transitous. Les accès et sorties se font à pied. Le programme
ne demande pas d'itinéraire direct sans transport public et exploite au plus
trois propositions renvoyées.

**Transformation :** `normalize_transit()` parcourt chaque proposition et ses
tronçons (`legs`) :

1. Écarter une proposition si un tronçon est signalé annulé.
2. Renommer les champs : `startTime` devient `start`, `legGeometry` devient
   `geometry`, les unités sont explicitées par `distance_m` et `duration_s`.
3. Décoder le tracé compact avec `decode_polyline()` et la précision indiquée.
4. Utiliser la distance fournie lorsqu'elle existe. Sinon, additionner les
   distances entre points successifs du tracé avec `path_distance()`.
5. Conserver `distance_method` pour signaler une approximation. Sans distance
   ni tracé exploitable, conserver `None` plutôt qu'inventer un nombre.
6. Séparer attente initiale, durée du voyage et attentes aux correspondances.

**Utilisation :** chaque tronçon reçoit ensuite une estimation carbone.
`public_transport()` prépare le résultat pour la comparaison et l'affichage.
Le temps total comparé inclut l'attente entre l'heure demandée et le premier départ.
Les lignes, horaires, marches et correspondances alimentent le détail du trajet.

## 4. Impact CO2 : associer une empreinte à chaque distance

**Rapprochement des catégories :** la table `MODE_IDS` d'`ecotrajets.py` relie
les modes internes aux identifiants du service : marche → 30, vélo → 7,
voiture → 4, train à grande vitesse → 2, régional → 15, bus → 9, etc.
ICE → catégorie TGV ou S-Bahn → catégorie RER sont des analogies pédagogiques,
pas des facteurs allemands validés.

**Collecte et calcul :** `ImpactClient.estimate()` convertit les mètres en
kilomètres et interroge l'API :

- Pour un mode terrestre, demander l'impact à **1 km**, puis le multiplier par
  la distance exacte. La linéarité à 100 km a été contrôlée au premier jalon.
- Pour l'avion, demander directement la distance arrondie au kilomètre : cela
  laisse le fournisseur appliquer ses catégories de longueur de vol.
- Inclure la construction (`includeConstruction=1`), conserver les effets
  non-CO2 de l'avion (`ignoreRadiativeForcing=0`) et calculer la voiture pour
  un occupant (`occupencyRate=1`, orthographe du paramètre fournisseur).

**Assemblage :** `ImpactClient.enrich()` ajoute `carbon_kg` aux tronçons et
au trajet. Si un tronçon est inconnu, le total reste indisponible : une somme
partielle ne serait pas une empreinte complète. `roadside()` et `flight_route()`
répartissent l'estimation automobile entre les occupants choisis.

Aucune conversion France–Allemagne n'est appliquée. Le graphique et les exports
conservent cette limite. Un zéro renvoyé pour la marche vaut dans le périmètre
du service, pas comme affirmation d'un impact nul sur tout le cycle de vie.

## 5. OurAirports : choisir les aéroports du scénario aérien

**Au démarrage :** `moteur.local_airports()` lit le sous-ensemble CSV déjà
enregistré dans `exemples/aeroports_allemands.csv` et convertit les coordonnées
en nombres. Il n'appelle pas de service externe.

**Au clic sur « Actualiser les aéroports » :** `update_airports()` télécharge
le CSV mondial, éventuellement depuis un cache de moins de 24 h.
`ecotrajets.german_airports()` vérifie les colonnes et retient les aéroports :

- situés en Allemagne (`iso_country=DE`) ;
- avec desserte régulière déclarée (`scheduled_service=yes`) ;
- avec un code IATA et un type `large_airport` ou `medium_airport`.

Les colonnes sont réduites à `ident`, `iata`, `name`, `lat`, `lon`,
`municipality`. Les identifiants et les coordonnées permettent de rapprocher
les aéroports des autres données.

**Utilisation :** `nearest_airports()` classe les candidats à vol d'oiseau
par rapport aux points saisis. L'utilisateur choisit ensuite les aéroports.
Le classement ne garantit ni meilleur accès routier ni existence d'un vol direct.
La liste actualisée reste en mémoire dans `st.session_state` ; le CSV d'exemple
du dépôt n'est pas réécrit.

## 6. Géocodage et accès aux aéroports

`moteur.search_places()` interroge Pelias, hébergé par HeiGIT, avec la clé ORS.
Il filtre la recherche sur l'Allemagne et transforme chaque résultat en
`nom`, `lat`, `lon`. Le formulaire permet de choisir le candidat à utiliser.

`airport_access_point()` traite un autre problème : le point OurAirports peut
se situer au milieu d'une piste. La fonction recherche un arrêt Transitous avec
« Flughafen » et le code IATA. Elle garde les candidats allemands dont le nom
évoque un aéroport et situés à moins de 6 km du point OurAirports, puis prend
le premier dans l'ordre du fournisseur. Il s'agit d'un accès approximatif,
pas d'une garantie de dépose exacte au terminal.

Le nom, la position, l'identifiant d'arrêt et la méthode sont conservés dans
le résultat aérien. ORS calcule les routes vers/depuis ces points d'accès.

## 7. Comment les données sont croisées

`moteur.compare()` est le point d'entrée principal. Il reçoit la demande,
prépare les clients, calcule les trois parcours terrestres, récupère les
correspondances, demande les émissions et, si souhaité, construit le scénario aérien.

Un exemple de croisement est :

**Point choisi → marche Transitous → train Transitous → marche Transitous
→ destination**, avec **une estimation Impact CO2 pour chaque tronçon**.

Le scénario aérien utilise :

**aéroports CSV → arrêts d'accès Transitous → routes ORS → vol théorique
→ émissions Impact CO2 → total des cinq étapes**.

`flight_route()` additionne deux transferts routiers, une marge avant vol,
un temps de vol théorique et une marge à l'arrivée. La durée du vol vaut
distance/vitesse choisie + temps supplémentaire choisi. **Aucune API de vols
commerciaux ni d'horaires aériens n'est interrogée.**

Les marges proviennent de `Options`, donc de l'utilisateur : elles sont
différentes des durées calculées par les fournisseurs. Les attentes et le
stationnement ont un carbone de déplacement fixé à zéro dans ce modèle car
leurs émissions sont hors périmètre, pas parce qu'elles seraient réellement nulles.

## 8. Le modèle commun et sa diffusion

Les trajets sont des dictionnaires Python, et non des lignes fusionnées dans
une base de données. Les champs utiles sont notamment :

| Champ | Sens |
|---|---|
| `mode` | Catégorie commune de transport |
| `distance_m` | Distance en mètres ; éventuellement approximée ou indisponible |
| `geometry` | Suite de points latitude/longitude |
| `elapsed_s` | Temps total utilisé pour comparer les résultats finaux |
| `initial_wait_s` | Attente avant le premier départ de transport public |
| `carbon_kg` | Estimation en kg CO2e par personne ; `None` si indisponible |
| `legs` | Tronçons et détail de leur contribution |
| `source`, `distance_method` | Provenance et méthode de distance |
| `simulated` | Indique un scénario aérien théorique |

Le bundle regroupe aussi la demande, les hypothèses, la date de calcul et les
erreurs. `app.py` le conserve dans `st.session_state` et l'utilise pour :

- tracer le trajet sélectionné sur le fond OpenStreetMap ;
- afficher les durées, émissions et étapes ;
- retenir la proposition la plus rapide par mode dans les cartes de synthèse
  et le graphique ; les autres restent accessibles dans le tableau/sélecteur ;
- exporter un CSV de synthèse, un JSON complet ou un GeoJSON par tronçon.

Le JSON complet est produit dans `app.py`. Les deux autres formats sont
préparés par `csv_export()` et `geojson_export()` dans `moteur.py`.

## 9. Où les données sont-elles conservées ?

| Emplacement | Contenu | Durée/usage |
|---|---|---|
| `.env` | Clés et contact d'accès | Local, ignoré par Git ; pas de données de trajet |
| `.cache/*.bin` | Réponses HTTP brutes | Réutilisation selon le TTL, sans base de données |
| `st.session_state` | Points, résultats, choix et liste d'aéroports | Mémoire de la session Streamlit |
| `exemples/*.json` et CSV | Instantanés historiques distribués | Démonstration, sans actualisation automatique |
| Fichiers téléchargés par l'utilisateur | Résultats sélectionnés pour export | Selon le choix de l'utilisateur |

Le cache est réutilisé 5 minutes pour les correspondances, et 24 h pour les
routes ORS, les données carbone, les géocodages et le téléchargement d'aéroports.
Les appels sont identifiés par un hachage de l'URL et du corps de requête ;
ce n'est pas un chiffrement des réponses. Les fichiers périmés ne sont pas tous
supprimés automatiquement. `.cache/` est exclu du dépôt.

Un exemple enregistré est signalé par `snapshot=True`. Ses tracés peuvent
être simplifiés (`geometry_simplified=True`) alors que les distances et autres
valeurs calculées d'origine sont conservées. Il ne s'agit pas d'une nouvelle
réponse fournisseur au moment où l'application est ouverte.

## 10. Ce qui démontre l'interopérabilité

Le projet rapproche des formats GPX/XML, JSON et CSV ; harmonise unités,
coordonnées, horaires et modes ; associe distances et catégories carbone ;
relie aéroports, arrêts et parcours ; puis remet ces données à disposition
dans un résultat commun, documenté et exportable.

Les liens vers les producteurs et conditions se trouvent dans
[`SOURCES.md`](SOURCES.md). Les contrôles déjà effectués sont décrits dans
[`VALIDATION.md`](../VALIDATION.md).
