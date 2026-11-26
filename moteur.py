"""Assembler les sources pour produire une comparaison porte à porte.

ecotrajets.py collecte et normalise les réponses principales. Ce fichier
organise leur utilisation : recherche de lieux, choix des aéroports, ajout des
hypothèses, calcul par tronçon et exports. app.py affiche ensuite le résultat.
Aucun appel réseau n'est lancé au simple import de ce module.
"""
from __future__ import annotations

import copy
import csv
import io
import json
import math
from dataclasses import asdict, dataclass
from datetime import timedelta
from pathlib import Path
from typing import Callable

from ecotrajets import (AIRPORT_URL, CARBON_NOTE, HttpClient, ImpactClient, SCENARIOS,
    SourceError, fetch_ors, fetch_transit, german_airports, haversine, iso_time,
    load_env, nearest_airports, normalize_transit, utc_now)

NAMES = {'WALK': 'À pied', 'BIKE': 'À vélo', 'CAR': 'En voiture',
         'TRANSIT': 'Transports publics', 'AIRPLANE': 'Avion simulé',
         'WAIT': 'Attente', 'PARKING': 'Stationnement', 'SECURITY': 'Avant le vol',
         'EXIT': 'Sortie de l’aéroport', 'HIGHSPEED_RAIL': 'Train à grande vitesse',
         'LONG_DISTANCE': 'Train longue distance', 'REGIONAL_RAIL': 'Train régional',
         'SUBURBAN': 'S-Bahn', 'SUBWAY': 'Métro', 'TRAM': 'Tramway', 'BUS': 'Bus',
         'COACH': 'Autocar', 'NIGHT_RAIL': 'Train de nuit'}
COLORS = {'WALK': '#6b7280', 'BIKE': '#00866a', 'CAR': '#d77c38',
          'TRANSIT': '#3367aa', 'AIRPLANE': '#9469b7'}


@dataclass(frozen=True)
class Options:
    """Hypothèses choisies dans l'interface, distinctes des données fournisseurs.

    Elles sont copiées dans le résultat pour pouvoir expliquer ou reproduire
    une comparaison : occupation de la voiture, marges et vitesse de simulation.
    """
    occupants: int = 1
    parking_min: int = 10
    include_flight: bool = True
    preflight_min: int = 90
    exit_min: int = 30
    flight_speed_kmh: int = 650
    flight_fixed_min: int = 25

    def validate(self):
        if not 1 <= self.occupants <= 5:
            raise ValueError('Choisir entre 1 et 5 occupants pour la voiture.')
        for value in (self.parking_min, self.preflight_min, self.exit_min, self.flight_fixed_min):
            if not math.isfinite(value) or value < 0:
                raise ValueError('Les marges de temps doivent être positives ou nulles.')
        if not 100 <= self.flight_speed_kmh <= 1000:
            raise ValueError('Vitesse de simulation attendue entre 100 et 1 000 km/h.')


def duration_text(seconds: float | None) -> str:
    if seconds is None:
        return 'Indisponible'
    minutes = int(seconds / 60 + 0.5)
    hours, minutes = divmod(minutes, 60)
    return f'{hours} h {minutes:02d}' if hours else f'{minutes} min'


def scenario_key(scenario: dict) -> tuple:
    return tuple(round(scenario[point][axis], 6) for point in ('depart', 'arrivee') for axis in ('lat', 'lon'))


def validate_scenario(scenario: dict):
    for point in ('depart', 'arrivee'):
        lat, lon = scenario[point]['lat'], scenario[point]['lon']
        if not all(math.isfinite(x) for x in (lat, lon)) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError('Les coordonnées sélectionnées ne sont pas valides.')
    a, b = scenario['depart'], scenario['arrivee']
    if haversine((a['lat'], a['lon']), (b['lat'], b['lon'])) < 50:
        raise ValueError('Choisir deux points espacés d’au moins 50 mètres.')


def local_airports(root: Path) -> list[dict]:
    """Charger le sous-ensemble OurAirports déjà enregistré dans le projet.

    Cela initialise les sélecteurs sans téléchargement au démarrage. Ce CSV est
    un instantané daté, pas la liste mondiale mise à jour à chaque ouverture.
    """
    path = root / 'exemples/aeroports_allemands.csv'
    rows = list(csv.DictReader(path.read_text(encoding='utf-8-sig').splitlines()))
    for row in rows:
        row['lat'], row['lon'] = float(row['lat']), float(row['lon'])
    return rows


def update_airports(root: Path) -> list[dict]:
    """Télécharger le CSV mondial puis appliquer le filtre german_airports().

    Le résultat est renvoyé à l'interface, qui le garde dans sa session.
    Cette fonction ne réécrit pas le CSV d'exemple livré dans le dépôt.
    """
    config = load_env(root / '.env')
    http = HttpClient(root / '.cache', config.get('APP_CONTACT', ''))
    return german_airports(http.request(AIRPORT_URL, ttl=86400).decode('utf-8-sig'))


def search_places(root: Path, query: str) -> list[dict]:
    """Transformer un nom/adresse en candidats géographiques via Pelias/HeiGIT.

    Le JSON/GeoJSON reçu est réduit à nom, lat et lon. Le filtre DEU limite la
    recherche à l'Allemagne. Cette opération prépare les points d'entrée ;
    elle ne calcule ni itinéraire ni empreinte carbone.
    """
    if len(query.strip()) < 3:
        raise ValueError('Saisir au moins trois caractères.')
    config = load_env(root / '.env')
    if not config.get('ORS_API_KEY'):
        raise SourceError('Configurer la clé HeiGIT dans « Connexions » pour rechercher un lieu, ou cliquer sur la carte.')
    http = HttpClient(root / '.cache')
    data = json.loads(http.request('https://api.heigit.org/pelias/v1/search',
        params={'text': query.strip(), 'boundary.country': 'DEU', 'size': 5},
        token=config['ORS_API_KEY'], ttl=86400))
    result = []
    for feature in data.get('features', []):
        point = feature.get('geometry', {}).get('coordinates', [])
        if len(point) >= 2:
            # Une géométrie GeoJSON est [longitude, latitude] ; l'application
            # travaille avec latitude puis longitude, notamment pour Folium.
            result.append({'nom': feature.get('properties', {}).get('label', query),
                           'lat': float(point[1]), 'lon': float(point[0])})
    return result


def airport_access_point(http: HttpClient, airport: dict) -> dict:
    """OurAirports peut pointer une piste : utiliser un arrêt proche comme accès approximatif.

    Aucun arrêt éloigné n'est accepté sur la seule similitude du nom. Le lieu et
    la méthode retenus sont enregistrés pour rendre l'approximation vérifiable.
    """
    # Relier le code IATA du CSV à des arrêts d'une autre source (Transitous).
    # Ce rapprochement associe le nom/code recherché ET une proximité spatiale.
    rows = json.loads(http.request('https://api.transitous.org/api/v1/geocode',
        params={'text': f"Flughafen {airport['iata']}", 'type': 'STOP'}, ttl=86400))
    candidates = [row for row in rows if row.get('country') == 'DE'
        and ('flughafen' in row.get('name','').lower() or 'airport' in row.get('name','').lower())
        and haversine((airport['lat'],airport['lon']), (row['lat'],row['lon'])) < 6000]
    if not candidates:
        raise SourceError(f"Point d’accès à {airport['iata']} non identifié ; les autres modes restent disponibles.")
    # Le premier candidat filtré est retenu dans l'ordre du fournisseur.
    # Ce n'est pas une garantie de terminal exact ni d'accès le plus rapide.
    chosen = candidates[0]
    return {'nom': chosen['name'], 'lat': chosen['lat'], 'lon': chosen['lon'],
            'stop_id': chosen['id'], 'source': 'Transitous',
            'method': 'arret_aeroport_proche_acces_approximatif'}


def roadside(journey: dict, scenario: dict, departure: str, options: Options) -> dict:
    """Ajouter aux données ORS les éléments propres à notre comparaison.

    Le parcours fourni est copié : ajouter stationnement et occupation ne doit
    pas modifier le résultat d'origine. La géométrie reste celle du fournisseur.
    duration_s conserve le temps ORS ; elapsed_s ajoute nos éventuelles marges.
    """
    route = copy.deepcopy(journey)
    route.update(id=route['mode'].lower(), label=NAMES[route['mode']], simulated=False,
                 start=departure, initial_wait_s=0, legs=[])
    leg = {k: copy.deepcopy(journey.get(k)) for k in ('mode', 'distance_m', 'duration_s', 'geometry', 'distance_method', 'carbon_kg', 'geometry_simplified')}
    leg.update({'from': scenario['depart']['nom'], 'to': scenario['arrivee']['nom'], 'source': 'openrouteservice'})
    route['moving_s'] = journey['duration_s']
    route['elapsed_s'] = journey['duration_s']
    route['notes'] = []
    if route['mode'] == 'CAR':
        if leg['carbon_kg'] is not None:
            # Impact CO2 a été interrogé pour un occupant : répartir cette
            # estimation entre les personnes, sans la diviser une seconde fois ailleurs.
            leg['carbon_kg'] /= options.occupants
            route['carbon_kg'] = leg['carbon_kg']
        route['elapsed_s'] += options.parking_min * 60
        route['notes'].append(f'{options.occupants} occupant(s) ; {options.parking_min} min de stationnement supposées ; trafic en temps réel exclu.')
        route['legs'].append(leg)
        # Ce tronçon représente une hypothèse de temps, pas une réponse API.
        # Son carbone à zéro signifie « hors périmètre du calcul déplacement ».
        route['legs'].append({'mode': 'PARKING', 'duration_s': options.parking_min*60,
            'distance_m': 0, 'carbon_kg': 0, 'geometry': [],
            'from': scenario['arrivee']['nom'], 'to': scenario['arrivee']['nom'], 'source': 'Hypothèse réglable'})
    else:
        route['legs'].append(leg)
        route['notes'].append('Temps de déplacement continu ; pauses et nuitées non comptées.')
    route['door_to_door_s'] = route['elapsed_s']
    route['end'] = (iso_time(departure) + timedelta(seconds=route['elapsed_s'])).isoformat()
    route['carbon_note'] = CARBON_NOTE
    return route


def public_transport(journey: dict, index: int) -> dict:
    """Compléter le trajet Transitous normalisé pour l'affichage et les exports.

    La durée à comparer est door_to_door_s : elle inclut l'attente initiale,
    contrairement à la seule durée entre premier départ et dernière arrivée.
    """
    route = copy.deepcopy(journey)
    route.update(id=f'transit-{index}', label=f'Transports publics · {index+1}', simulated=False,
                 elapsed_s=journey['door_to_door_s'], moving_s=sum(x['duration_s'] for x in journey['legs']),
                 notes=['Accès piétons et correspondances inclus ; attente initiale depuis l’heure demandée incluse.',
                        'Les catégories allemandes sont rapprochées des catégories françaises d’Impact CO₂.'])
    for leg in route['legs']:
        leg['source'] = 'Transitous'
    return route


def sum_carbon(legs: list[dict]) -> float | None:
    """Ne publier une somme que si tous les tronçons ont un carbone connu."""
    values = [leg.get('carbon_kg') for leg in legs]
    return sum(values) if values and all(value is not None for value in values) else None


def flight_route(scenario, departure, options, origin, destination, access, egress, air_carbon):
    """Construire un scénario aérien, pas rechercher un vol commercial.

    Entrées : aéroports OurAirports, transferts routiers ORS, carbone Impact CO2
    et hypothèses utilisateur. La durée du vol est estimée par distance/vitesse
    plus une marge. L'existence de la liaison et ses horaires ne sont pas connus.
    """
    if origin['iata'] == destination['iata']:
        raise ValueError('Choisir deux aéroports distincts pour simuler un vol.')
    distance = haversine((origin['lat'], origin['lon']), (destination['lat'], destination['lon']))
    fly_seconds = (distance/1000/options.flight_speed_kmh)*3600 + options.flight_fixed_min*60
    legs = []
    for journey, first, last in ((access, scenario['depart']['nom'], origin['iata']),
                                  (egress, destination['iata'], scenario['arrivee']['nom'])):
        carbon = journey.get('carbon_kg')
        legs.append({'mode': 'CAR', 'from': first, 'to': last, 'duration_s': journey['duration_s'],
                     'distance_m': journey['distance_m'], 'geometry': journey['geometry'],
                     'distance_method': journey['distance_method'],
                     'carbon_kg': carbon/options.occupants if carbon is not None else None,
                     'source': 'openrouteservice'})
    access_leg, egress_leg = legs
    # Les cinq tronçons rendent le total explicable : route, marge avant vol,
    # vol, marge de sortie, route. Les marges de temps n'ajoutent pas d'émission
    # de déplacement ; les bâtiments et retours à vide sont hors périmètre.
    legs = [access_leg,
        {'mode': 'SECURITY', 'duration_s': options.preflight_min*60, 'distance_m': 0,
         'carbon_kg': 0, 'geometry': [], 'from': origin['iata'], 'to': origin['iata'], 'source': 'Hypothèse réglable'},
        {'mode': 'AIRPLANE', 'duration_s': fly_seconds, 'distance_m': distance, 'carbon_kg': air_carbon,
         'geometry': [[origin['lat'], origin['lon']], [destination['lat'], destination['lon']]],
         'distance_method': 'distance_orthodromique_entre_aeroports', 'from': origin['iata'], 'to': destination['iata'],
         'source': 'Simulation + Impact CO₂'},
        {'mode': 'EXIT', 'duration_s': options.exit_min*60, 'distance_m': 0, 'carbon_kg': 0,
         'geometry': [], 'from': destination['iata'], 'to': destination['iata'], 'source': 'Hypothèse réglable'},
        egress_leg]
    elapsed = sum(leg['duration_s'] for leg in legs)
    return {'id': 'airplane', 'source': 'OurAirports + openrouteservice + simulation + Impact CO₂',
            'mode': 'AIRPLANE', 'label': f"Avion simulé · {origin['iata']}–{destination['iata']}",
            'simulated': True, 'start': departure,
            'end': (iso_time(departure)+timedelta(seconds=elapsed)).isoformat(),
            'duration_s': elapsed, 'elapsed_s': elapsed, 'door_to_door_s': elapsed,
            'moving_s': access['duration_s']+egress['duration_s']+fly_seconds,
            'initial_wait_s': 0, 'distance_m': sum(x['distance_m'] for x in legs),
            'carbon_kg': sum_carbon(legs), 'carbon_note': CARBON_NOTE, 'legs': legs,
            'airports': [origin, destination],
            'notes': ['Liaison théorique : existence du vol et horaires non vérifiés.',
                      'Transferts en voiture inclus ; retours à vide et émissions des bâtiments exclus.',
                      f"Vol : distance à vol d’oiseau / {options.flight_speed_kmh} km/h + {options.flight_fixed_min} min supposées.",
                      f'Avant-vol : {options.preflight_min} min ; sortie : {options.exit_min} min. Aucun temps d’attente d’un vol programmé.',
                      'Impact CO₂ peut appliquer ses propres hypothèses aériennes ; aucune correction supplémentaire du résultat.']}


def compare(root: Path, scenario: dict, departure: str, options: Options,
            airports: tuple[dict, dict] | None = None,
            progress: Callable[[str], None] = lambda _: None) -> dict:
    """Point d'entrée du calcul déclenché par « Comparer les trajets ».

    Retourner un bundle (ensemble de résultats) avec demande, hypothèses, trajets,
    erreurs et provenance. Les clés servent aux clients HTTP et ne sont pas
    ajoutées à ce résultat exportable. Une erreur d'un fournisseur est conservée
    sans supprimer les parcours obtenus auprès des autres.
    """
    # 1. Valider les paramètres et préparer les accès communs aux services.
    validate_scenario(scenario)
    iso_time(departure)
    options.validate()
    config = load_env(root / '.env')
    http = HttpClient(root / '.cache', config.get('APP_CONTACT', ''))
    impact = ImpactClient(http, config.get('IMPACT_CO2_API_KEY', ''))
    bundle = {'schema_version': '0.2', 'created_at': utc_now(), 'snapshot': False,
              'scenario': copy.deepcopy(scenario), 'requested_departure': departure,
              'options': asdict(options), 'routes': [], 'errors': [], 'warnings': []}

    def enrich(route):
        try:
            impact.enrich(route)
        except (SourceError, ValueError, KeyError, TypeError) as exc:
            bundle['errors'].append({'mode': route['mode'], 'stage': 'carbone', 'message': str(exc)})

    # 2. Pour chaque mode terrestre : GPX ORS -> trajet normalisé -> carbone
    # Impact CO2 -> ajout des hypothèses d'occupation et de stationnement.
    for mode in ('WALK', 'BIKE', 'CAR'):
        progress(f'Calcul du trajet : {NAMES[mode].lower()}…')
        try:
            _, journey = fetch_ors(http, scenario, mode, config.get('ORS_API_KEY', ''))
            enrich(journey)
            bundle['routes'].append(roadside(journey, scenario, departure, options))
        except (SourceError, ValueError, KeyError, TypeError) as exc:
            bundle['errors'].append({'mode': mode, 'stage': 'trajet', 'message': str(exc)})

    # 3. Transitous fournit les propositions et tronçons. L'harmonisation puis
    # l'enrichissement carbone permettent de les comparer aux trajets ORS.
    progress('Recherche des correspondances en transports publics…')
    try:
        journeys = normalize_transit(fetch_transit(http, scenario, departure), departure)
        if not journeys:
            raise SourceError('Aucune correspondance trouvée pour ces points et cette date.')
        for i, journey in enumerate(journeys):
            enrich(journey)
            bundle['routes'].append(public_transport(journey, i))
    except (SourceError, ValueError, KeyError, TypeError) as exc:
        bundle['errors'].append({'mode': 'TRANSIT', 'stage': 'trajet', 'message': str(exc)})

    # 4. Si demandé, croiser les sources : aéroports CSV, arrêts Transitous
    # pour leurs accès, routes ORS et émissions Impact CO2. Le vol reste simulé.
    if options.include_flight:
        progress('Simulation aérienne et calcul des transferts aéroport…')
        try:
            if airports is None or airports[0]['iata'] == airports[1]['iata']:
                raise SourceError('Choisir deux aéroports distincts dans les options de l’avion.')
            origin, destination = copy.deepcopy(airports)
            origin['access_point'] = airport_access_point(http, origin)
            destination['access_point'] = airport_access_point(http, destination)
            access_case = {'depart': scenario['depart'], 'arrivee': origin['access_point']}
            egress_case = {'depart': destination['access_point'], 'arrivee': scenario['arrivee']}
            _, access = fetch_ors(http, access_case, 'CAR', config.get('ORS_API_KEY', ''))
            _, egress = fetch_ors(http, egress_case, 'CAR', config.get('ORS_API_KEY', ''))
            enrich(access)
            enrich(egress)
            distance = haversine((origin['lat'], origin['lon']), (destination['lat'], destination['lon']))
            try:
                air_carbon = impact.estimate('AIRPLANE', distance)
            except (SourceError, ValueError, KeyError, TypeError) as exc:
                air_carbon = None
                bundle['errors'].append({'mode': 'AIRPLANE', 'stage': 'carbone', 'message': str(exc)})
            simulated = flight_route(scenario, departure, options, origin, destination, access, egress, air_carbon)
            simulated['notes'].append('Accès routiers approximés par les arrêts aéroport identifiés dans Transitous, pas par les centres des pistes.')
            bundle['routes'].append(simulated)
        except (SourceError, ValueError, KeyError, TypeError) as exc:
            bundle['errors'].append({'mode': 'AIRPLANE', 'stage': 'simulation', 'message': str(exc)})
    bundle['warnings'] = sorted(set(impact.warnings))
    return bundle


def load_demo(root: Path, index=0) -> dict:
    """Charger des résultats déjà enregistrés, sans appeler les API de calcul.

    snapshot=True permet à app.py de signaler que les horaires sont historiques.
    Ces fichiers sont des exemples allégés, distincts du cache HTTP temporaire.
    """
    complete = root / 'exemples/comparaison_reference.json'
    if index == 0 and complete.exists():
        bundle = json.loads(complete.read_text(encoding='utf-8'))
        bundle['snapshot'] = True
        return bundle
    evidence = json.loads((root/'exemples/bilan_reference.json').read_text(encoding='utf-8'))
    scenario = copy.deepcopy(SCENARIOS[index])
    options = Options(include_flight=False)
    routes = []
    for check in evidence['checks']:
        if check['name'] == scenario['nom']:
            routes.extend(public_transport(j, i) for i, j in enumerate(check.get('journeys', [])))
        elif check['name'].startswith(scenario['nom'] + ' — '):
            routes.extend(roadside(j, scenario, evidence['requested_departure'], options) for j in check.get('journeys', []))
    return {'schema_version': '0.2', 'created_at': evidence['created_at'], 'snapshot': True,
            'scenario': scenario, 'options': asdict(options), 'requested_departure': evidence['requested_departure'],
            'routes': routes, 'errors': [], 'warnings': []}


def csv_export(bundle: dict) -> str:
    """Exporter une ligne par trajet avec unités lisibles, sources et hypothèses.

    Les conversions mètres -> km et secondes -> minutes servent ici à la lecture ;
    le modèle interne garde les unités d'origine. Le JSON conserve le détail
    des tronçons, qui n'est pas développé dans ce tableau de synthèse.
    """
    stream = io.StringIO(newline='')
    fields = ['trajet', 'mode', 'source', 'simulation', 'distance_km', 'duree_totale_min',
              'attente_initiale_min', 'kg_co2e_personne', 'depart_demande', 'cree_le',
              'occupants_voiture', 'hypotheses', 'note_carbone']
    writer = csv.DictWriter(stream, fieldnames=fields, delimiter=';')
    writer.writeheader()
    for route in bundle['routes']:
        writer.writerow(dict(trajet=route['label'], mode=route['mode'], source=route['source'],
            simulation=route['simulated'], distance_km=round(route['distance_m']/1000, 3) if route['distance_m'] is not None else '',
            duree_totale_min=round(route['elapsed_s']/60, 1), attente_initiale_min=round(route.get('initial_wait_s',0)/60,1),
            kg_co2e_personne=route.get('carbon_kg'), depart_demande=bundle['requested_departure'],
            cree_le=bundle['created_at'], occupants_voiture=bundle['options']['occupants'],
            hypotheses=' | '.join(route['notes']), note_carbone=CARBON_NOTE))
    return '\ufeff'+stream.getvalue()


def geojson_export(route: dict) -> dict:
    """Transformer les tracés internes en GeoJSON exploitable par d'autres outils.

    Une Feature est créée par tronçon possédant au moins deux points ; les
    attentes sans géométrie sont omises. Inverser lat/lon est indispensable
    car GeoJSON exige [longitude, latitude]. Les méthodes et la provenance restent
    dans properties, y compris l'indication d'un exemple à géométrie simplifiée.
    """
    features = []
    for leg in route['legs']:
        coords = leg.get('geometry') or []
        if len(coords) >= 2:
            features.append({'type': 'Feature',
                'properties': {k: leg.get(k) for k in ('mode','from','to','source','distance_method','distance_m','duration_s','carbon_kg','geometry_simplified')},
                'geometry': {'type': 'LineString', 'coordinates': [[lon, lat] for lat, lon in coords]}})
    return {'type': 'FeatureCollection', 'features': features}
