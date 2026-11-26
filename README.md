# EcoTrajets — application interactive

Application web locale, principalement en Python, pour comparer les trajets et
leur empreinte climatique estimée. Première version centrée sur l’Allemagne.

## Comprendre les sources et le code

Le [guide du traitement des données](docs/TRAITEMENT_DONNEES.md) suit chaque
source depuis sa collecte jusqu'à l'affichage et aux exports. Il identifie les
fichiers et fonctions responsables, les transformations et les hypothèses.
Les modules `ecotrajets.py`, `moteur.py`, `app.py` et `configurer.py` sont
commentés en français pour accompagner la lecture.

## Démarrer sous Windows

1. Télécharger ce dépôt via **Code → Download ZIP** sur
   [GitHub](https://github.com/NatlaPathai/trajet_CO2), puis extraire entièrement
   l’archive, ou le cloner avec Git.
2. Si vous possédez déjà le fichier **`.env` du jalon 1**, le copier à côté de
   `app.py`. Sinon, les paramètres pourront être saisis dans **Connexions**.
   Un modèle vide est fourni dans `.env.example`.
3. Double-cliquer sur **`lancer.bat`**. Le premier démarrage installe les bibliothèques
   dans un environnement local `.venv` ; une connexion Internet est nécessaire.
4. Si le navigateur ne s’ouvre pas, visiter **http://localhost:8501**.
5. Garder le terminal ouvert pendant l’utilisation ; `Ctrl+C` arrête l’application.

Le fichier `.env` et les clés ne sont jamais fournis dans le dépôt. Si vous
préférez, vous pouvez saisir les paramètres dans le panneau **Connexions** de
l’application : les champs de clés sont masqués, avec le contrôle d’affichage
du navigateur. Laisser un champ de clé vide conserve la valeur déjà enregistrée.

Prérequis : Python 3.11 ou plus récent ; version vérifiée ici : Python 3.12.
Les versions des bibliothèques utilisées sont fixées dans `requirements.txt`.

### Démarrage manuel

Ouvrir un terminal dans le dossier contenant `app.py` :

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

L’application écoute uniquement sur la machine locale (`127.0.0.1`). Il n’y a
pas de compte utilisateur ni de serveur public. Le code est publié sur
[NatlaPathai/trajet_CO2](https://github.com/NatlaPathai/trajet_CO2).

## Utilisation

- Au démarrage, un **exemple enregistré** permet de découvrir l’interface sans
  appeler les API de calcul. La carte charge toutefois son fond en ligne.
- Trois exemples sont disponibles : Berlin–Hambourg, Berlin–Munich et Francfort–Cologne.
- Choisir « Le départ » ou « L’arrivée », puis cliquer sur la carte. Les points
  peuvent aussi être recherchés par nom/adresse ou saisis par coordonnées.
- Régler la date, l’heure locale allemande et le nombre d’occupants de la voiture.
- Dans « Durées et simulation aérienne », choisir les aéroports et les marges.
- Cliquer sur **Comparer les trajets**. Changer un réglage seul ne relance pas les services.
- Choisir le trajet à tracer, consulter ses étapes et télécharger les données.

Une modification des paramètres n’altère pas silencieusement les résultats
précédents : un message signale qu’une nouvelle comparaison est nécessaire.
Les exemples sont datés ; ce ne sont pas des horaires actualisés au lancement.
Leurs tracés sont limités à 24 points par tronçon pour alléger le dépôt ; les
distances, durées et émissions calculées sont conservées. Le champ
`geometry_simplified` identifie les géométries réduites. Les nouvelles recherches
en ligne conservent la géométrie fournie par les services.

## Fonctionnalités de cette version

- Carte mondiale zoomable ; périmètre d’étude allemand et recherche d’adresses
  filtrée sur l’Allemagne. Les clics manuels ne sont pas limités par une frontière
  administrative : la disponibilité des fournisseurs détermine les résultats.
- Calcul réel marche, vélo et voiture par openrouteservice, lu en **GPX/XML**.
- Jusqu’à trois itinéraires de transports publics par Transitous, lus en **JSON**.
- Aéroports issus d’OurAirports, lus en **CSV**.
- Carbone obtenu avec l’API Impact CO₂, sans conversion géographique allemande.
- Avion théorique, avec accès et sortie routiers réellement calculés, hypothèses
  de durée réglables et émissions par tronçon.
- Comparaison par mode, détail des étapes et graphique carbone.
- Exports **CSV**, **JSON** complet et **GeoJSON** du trajet sélectionné.
- Erreur isolée par fournisseur : un mode indisponible n’empêche pas les autres résultats.
- Cache pour limiter les appels, clés dans `.env`, aucune clé dans les exports.

## Ce que signifie « porte à porte » ici

| Mode | Temps comptabilisé | Limites |
|---|---|---|
| Marche / vélo | Temps de déplacement calculé | Sans pauses ni nuitées |
| Voiture | Route + marge de stationnement choisie | Sans trafic temps réel |
| Transports publics | Accès piéton, attente initiale, véhicules, correspondances, sortie piétonne | Dépend des horaires et de la couverture publiés |
| Avion simulé | Accès routier + marge avant vol + vol théorique + sortie + transfert final | Aucun vol commercial ni horaire vérifié |

L’avion utilise une distance orthodromique entre aéroports pour la simulation :
`durée = distance / vitesse choisie + temps supplémentaire choisi`.
Les valeurs initiales (650 km/h, 25 min supplémentaires, 90 min avant le vol,
30 min à la sortie) sont **des hypothèses pédagogiques modifiables**, sans prétention
à représenter une recommandation opérationnelle.

Les coordonnées OurAirports peuvent pointer le centre d’une piste. L’application
recherche alors un **arrêt aéroport proche via Transitous**, à moins de 6 km de
l’aéroport, pour approximer son accès routier. Cet arrêt n’est pas garanti être
la dépose exacte d’un terminal. Sa position, son identifiant et la méthode
sont conservés dans le JSON. Aucun arrêt éloigné n’est accepté par simple homonymie.
Si aucun accès exploitable n’est trouvé, la simulation devient indisponible.

## Méthode carbone

- Facteurs Impact CO₂ par analogie : ICE → TGV, trains longue distance → Intercités,
  régional → TER, S-Bahn → RER/Transilien. **Aucune adaptation allemande.**
- Construction des véhicules incluse et effets non-CO₂ de l’aviation conservés,
  selon les paramètres du service.
- Voiture : résultat pour un occupant divisé par le nombre choisi (1 à 5),
  sans modifier les consommations selon le chargement.
- La distance de chaque tronçon est utilisée ; les distances ferroviaires absentes
  sont approximées à partir de la géométrie fournie.
- Pour les modes terrestres, le résultat à 1 km est appliqué à la distance exacte.
  Le jalon 1 a vérifié la linéarité à 100 km pour les catégories utilisées.
- Pour l’avion, requête à la distance arrondie au kilomètre, afin de laisser le
  fournisseur choisir la catégorie de distance. Aucune majoration additionnelle
  n’est appliquée au résultat de l’API.
- Transferts aéroport en voiture avec l’occupation choisie, sans retours à vide.
- Émissions des bâtiments, de l’attente et du stationnement hors périmètre.
- Donnée inconnue = indisponible ; jamais assimilée silencieusement à zéro.

## Accès aux sources

- **HeiGIT** : réutiliser la clé gratuite du jalon 1. La recherche d’adresses
  utilise le service Pelias du même fournisseur, sur son quota propre.
- **Transitous** : contact requis dans `APP_CONTACT`, transmis dans `User-Agent`.
  Petits projets non commerciaux et code libre ; publication avant usage public régulier.
- **Impact CO₂** : essai sans clé possible à la date de validation. Une clé gratuite
  reste recommandée pour pérenniser l’accès.
- **OurAirports** : référentiel allemand enregistré le 19 novembre 2026 ; bouton
  d’actualisation disponible dans Connexions.

Les comparaisons utilisent jusqu’à cinq requêtes routières ORS (trois modes +
deux transferts aéroport), une planification Transitous, jusqu’à deux recherches
d’arrêts aéroport et les demandes carbone nécessaires, moins les réponses en cache.
La recherche d’adresses ne se lance qu’après validation explicite du formulaire.

## Vérifier le projet

Après installation des dépendances :

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Les tests s’exécutent sans appel aux API de calcul. Voir `VALIDATION.md` pour
les essais réels et les interactions vérifiées dans un navigateur.

## Fichiers principaux

| Fichier | Fonction |
|---|---|
| `app.py` | Interface Streamlit, carte Folium et graphique Plotly |
| `moteur.py` | Comparaison, simulation, temps et exports |
| `ecotrajets.py` | Adaptateurs HTTP, GPX, Transitous, Impact CO₂, OurAirports |
| `exemples/` | Données réelles enregistrées pour la démonstration |
| `tests/` | Tests des calculs, données manquantes et démarrage de l’interface |
| `docs/` | Sources et éléments pour le rapport IOD |

## Licences et publication

Code fourni sous **licence MIT**. Les données, fonds de carte, bibliothèques et
services gardent leurs propres licences et conditions. Les crédits sont visibles
sur la carte et dans l’onglet « Méthode et sources ».

Ne pas publier `.env`, `.cache/` ou `.venv/`. Ces fichiers sont exclus par
`.gitignore`. Le code est publié sous licence libre dans ce dépôt ; les conditions
propres aux services et aux données restent applicables.

Cette version sert de base fonctionnelle à tester et à expliquer dans votre rapport.
Elle n’est pas un service de réservation ni un calculateur carbone certifié.
