# EcoTrajets — transports terrestres

Application web locale en Python pour comparer **marche, vélo, voiture et
transports publics** en Allemagne : durée estimée, tracé et kg CO₂e par personne.

Le [guide du traitement des données](docs/TRAITEMENT_DONNEES.md) décrit les
fichiers, sources et transformations. Le code est commenté en français.

## Démarrer sous Windows

1. Télécharger le dépôt avec **Code → Download ZIP** sur
   [GitHub](https://github.com/NatlaPathai/trajet_CO2) et extraire entièrement
   l'archive dans un nouveau dossier, ou le cloner avec Git.
2. Copier votre fichier `.env` existant à côté de `app.py`, si vous en avez un.
   Sinon, renseigner les accès dans **Connexions**. `.env.example` est un modèle vide.
3. Double-cliquer sur **`lancer.bat`** ; Internet est nécessaire à la première installation.
4. Si le navigateur ne s'ouvre pas, visiter **http://localhost:8501**.
5. Garder le terminal ouvert ; `Ctrl+C` arrête l'application.

Les mêmes clés HeiGIT et Impact CO₂ restent utilisables. Ne pas publier `.env`.
Dans Connexions, laisser un champ de clé vide conserve la valeur existante.
Python 3.11 ou plus récent est requis ; vérification effectuée avec Python 3.12.

### Démarrage manuel

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

L'application écoute uniquement sur la machine locale (`127.0.0.1`).

## Utilisation

- Démarrer sur une carte centrée sur l'Allemagne, sans trajet préchargé.
- Choisir départ/arrivée, puis cliquer sur la carte, rechercher une adresse
  allemande ou saisir des coordonnées.
- Régler date, heure locale allemande, occupation de la voiture et stationnement.
- Cliquer sur **Comparer les trajets** : changer un réglage seul ne relance pas les calculs.
- Pour les transports publics, un seul trajet est proposé : le plus rapide
  parmi les propositions reçues, selon la durée porte à porte, attentes comprises.
- Cliquer sur un résultat dans le panneau superposé à la carte pour afficher son
  tracé, sans liste déroulante ni nouvel appel aux API. Le mode actif est mis en
  évidence. Les quatre modes affichent durée, distance et émissions ; un mode
  indisponible reste visible avec son bouton désactivé.
- Consulter les étapes et le graphique sous la carte, exporter CSV, JSON ou GeoJSON.
- Sur la carte, chaque mode de transport a sa couleur ; les portions à pied
  sont en pointillés. Une légende présente les modes du trajet sélectionné.
- La carte utilise toute la largeur et la hauteur disponibles dès le démarrage,
  et s'adapte au redimensionnement de la fenêtre. Le panneau permet de comparer
  les résultats sans défiler ; les détails et exports restent sous la carte.
- Le fond de carte est conservé pendant les calculs et changements de mode :
  seuls les marqueurs et le tracé sont mis à jour. Le zoom et la position restent
  inchangés tant que les points ne changent pas ; de nouveaux points recentrent la vue.

Streamlit réexécute le code Python de l'interface à chaque interaction, mais le
composant cartographique garde la même identité. Un rafraîchissement complet
du navigateur ou une nouvelle session recrée la carte. Déplacer ou zoomer la
carte peut charger les nouvelles tuiles nécessaires depuis OpenStreetMap.

Le démarrage n'appelle pas les API de calcul. Le fond de carte nécessite Internet.
Le bouton de comparaison devient disponible une fois les deux points choisis.
Les fichiers historiques de `exemples/` restent réservés aux tests et à la
documentation ; ils ne sont plus proposés ni chargés dans l'interface.

## Sources et formats

| Source principale | Usage | Entrée |
|---|---|---|
| openrouteservice / HeiGIT | Parcours terrestres, distances et durées | GPX/XML |
| Transitous | Horaires, correspondances et tracés des transports publics | JSON |
| Impact CO₂ / ADEME | Émissions par mode et distance | JSON |

Pelias/HeiGIT sert au géocodage et OpenStreetMap au fond de carte.
**Trois sources principales sont conservées, avec deux familles d'entrée :
GPX/XML et JSON.** Les exports CSV et GeoJSON ne sont pas des sources d'entrée.
Si le cours exige trois formats d'entrée distincts, ce point reste à clarifier
avec l'enseignant ; cette version ne prétend pas les fournir.

## Hypothèses

- Marche/vélo : temps en mouvement, sans pauses ni nuitées.
- Voiture : durée ORS + marge de stationnement, sans trafic temps réel.
- Transports publics : marches, attente initiale et correspondances incluses.
- Facteurs français Impact CO₂, sans correction allemande. ICE → TGV,
  train régional → TER et S-Bahn → RER/Transilien sont des analogies pédagogiques.
- Construction des véhicules incluse. Résultat automobile réparti entre 1 à 5 occupants.
- Résultat carbone à 1 km multiplié par la distance exacte ; linéarité vérifiée au premier jalon.
- Distances ferroviaires manquantes approximées depuis le tracé, méthode conservée.
- Donnée inconnue = indisponible, jamais zéro par défaut. Les émissions de
  l'attente et du stationnement restent hors périmètre.

## Accès et cache

Réutiliser la clé gratuite HeiGIT. Transitous nécessite un contact dans
`APP_CONTACT`, envoyé dans `User-Agent`, et un projet libre/non commercial léger.
Une clé gratuite Impact CO₂ est recommandée ; l'accès sans clé a fonctionné
lors des validations initiales.

Une comparaison demande au maximum trois parcours ORS, une planification
Transitous et les facteurs carbone nécessaires, moins le cache. Le géocodage
a son propre formulaire et quota. Cache ORS/carbone/géocodage : 24 h ;
correspondances : 5 minutes. Les clés ne sont pas exportées.

La carte est mondiale ; la recherche d'adresses est filtrée sur l'Allemagne.
Les clics ne sont pas limités par une frontière administrative : les services
déterminent la disponibilité des résultats.

## Structure et vérification

| Fichier | Rôle |
|---|---|
| `app.py` | Interface, carte, graphique et téléchargements |
| `cartographie.py` | Couleurs par mode, pointillés piétons et légende du tracé |
| `moteur.py` | Assemblage, hypothèses et exports |
| `ecotrajets.py` | Collecte, cache et harmonisation des réponses |
| `exemples/` | Résultats terrestres historiques |
| `tests/` | Contrôles des adaptateurs, du moteur et de l'interface |
| `docs/` | Sources et guide pédagogique |

Après installation des dépendances :

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Voir [VALIDATION.md](VALIDATION.md). Code sous **licence MIT** ; les données et
services conservent leurs conditions. `.env`, `.cache/` et `.venv/` sont ignorés
par Git. Les résultats restent des estimations pédagogiques.
