"""Assembler les sources pour produire une comparaison porte à porte.

ecotrajets.py collecte et normalise les réponses principales. Ce fichier
organise leur utilisation : recherche de lieux, ajout des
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

from ecotrajets import (CARBON_NOTE, HttpClient, ImpactClient, SCENARIOS,
    SourceError, fetch_ors, fetch_transit, haversine, iso_time,
    load_env, normalize_transit, utc_now)

NAMES = {'WALK': 'À pied', 'BIKE': 'À vélo', 'CAR': 'En voiture',
         'TRANSIT': 'Transports publics',
         'WAIT': 'Attente', 'PARKING': 'Stationnement', 'HIGHSPEED_RAIL': 'Train à grande vitesse',
         'LONG_DISTANCE': 'Train longue distance', 'REGIONAL_RAIL': 'Train régional',
         'SUBURBAN': 'S-Bahn', 'SUBWAY': 'Métro', 'TRAM': 'Tramway', 'BUS': 'Bus',
         'COACH': 'Autocar', 'NIGHT_RAIL': 'Train de nuit'}
COLORS = {'WALK': '#6b7280', 'BIKE': '#00866a', 'CAR': '#d77c38',
          'TRANSIT': '#3367aa'}


@dataclass(frozen=True)
class Options:
    """Hypothèses de comparaison ajoutées aux données des fournisseurs.

    Le nombre d'occupants et le stationnement sont enregistrés avec les
    résultats pour rendre la comparaison explicable et reproductible.
    """
    occupants: int = 1
    parking_min: int = 10

    def validate(self):
        if not 1 <= self.occupants <= 5:
            raise ValueError('Choisir entre 1 et 5 occupants pour la voiture.')
        if not math.isfinite(self.parking_min) or self.parking_min < 0:
            raise ValueError('La marge de stationnement doit être positive ou nulle.')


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
    # Le géocodage est une collecte distincte, déclenchée par « Rechercher ».
    # On ne conserve que les champs nécessaires au modèle de point commun ;
    # les propriétés détaillées du lieu restent dans la réponse HTTP en cache.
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


def roadside(journey: dict, scenario: dict, departure: str, options: Options) -> dict:
    """Ajouter aux données ORS les éléments propres à notre comparaison.

    Le parcours fourni est copié : ajouter stationnement et occupation ne doit
    pas modifier le résultat d'origine. La géométrie reste celle du fournisseur.
    duration_s conserve le temps ORS ; elapsed_s ajoute nos éventuelles marges.
    """
    route = copy.deepcopy(journey)
    route.update(id=route['mode'].lower(), label=NAMES[route['mode']],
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
    # Aligner les temps ORS sur le vocabulaire des transports publics : ce champ
    # représente notre durée comparée. Les horaires ORS sont construits à partir
    # de l'heure choisie et d'une durée estimée, pas d'un horaire publié par ORS.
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
    route.update(id=f'transit-{index}', label=f'Transports publics · {index+1}',
                 elapsed_s=journey['door_to_door_s'], moving_s=sum(x['duration_s'] for x in journey['legs']),
                 notes=['Accès piétons et correspondances inclus ; attente initiale depuis l’heure demandée incluse.',
                        'Les catégories allemandes sont rapprochées des catégories françaises d’Impact CO₂.'])
    for leg in route['legs']:
        leg['source'] = 'Transitous'
    return route


def keep_fastest_transit(routes: list[dict]) -> list[dict]:
    """Garder un seul trajet public : durée totale minimale, attentes comprises.

    Ne pas se fier à l'ordre du fournisseur ou à la distance. À durée égale,
    conserver la première proposition. Les autres modes restent inchangés.
    """
    candidates = [r for r in routes if r['mode'] == 'TRANSIT']
    if not candidates:
        return list(routes)
    # Classer avec les secondes non arrondies, avant l'affichage. La sélection
    # porte sur les candidats reçus, pas sur tous les voyages du réseau allemand.
    best = min(candidates, key=lambda r: r['elapsed_s'])
    selected = {**best, 'id': 'transit', 'label': 'Transports publics'}
    return [selected if r is best else r for r in routes
            if r['mode'] != 'TRANSIT' or r is best]


def compare(root: Path, scenario: dict, departure: str, options: Options,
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
    # Le bundle est le résultat reproductible de cette recherche : paramètres,
    # hypothèses, date, routes et erreurs. Les clés d'accès de config n'y entrent
    # pas. Il alimente ensuite panneau, carte, détails et export JSON.
    bundle = {'schema_version': '0.3', 'created_at': utc_now(), 'snapshot': False,
              'scenario': copy.deepcopy(scenario), 'requested_departure': departure,
              'options': asdict(options), 'routes': [], 'errors': [], 'warnings': []}

    # Une route peut rester utilisable (durée/tracé) si la source carbone échoue.
    # Le carbone inconnu n'est pas remplacé par zéro ; l'erreur garde son étape
    # pour distinguer absence de parcours et absence d'estimation d'émissions.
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
        # Comparer les durées porte à porte après harmonisation, puis ne demander
        # le carbone que pour la proposition retenue (marche et attentes incluses).
        route = keep_fastest_transit([public_transport(j, i) for i, j in enumerate(journeys)])[0]
        enrich(route)
        bundle['routes'].append(route)
    except (SourceError, ValueError, KeyError, TypeError) as exc:
        bundle['errors'].append({'mode': 'TRANSIT', 'stage': 'trajet', 'message': str(exc)})

    bundle['warnings'] = sorted(set(impact.warnings))
    return bundle


def load_demo(root: Path, index=0) -> dict:
    """Charger des résultats déjà enregistrés, sans appeler les API de calcul.

    snapshot=True identifie des horaires historiques pour les tests et la
    documentation. L'interface actuelle n'appelle pas cette fonction ; ces
    exemples allégés sont distincts du cache HTTP temporaire.
    """
    complete = root / 'exemples/comparaison_reference.json'
    if index == 0 and complete.exists():
        bundle = json.loads(complete.read_text(encoding='utf-8'))
        bundle['snapshot'] = True
        bundle['routes'] = keep_fastest_transit(bundle['routes'])
        return bundle
    evidence = json.loads((root/'exemples/bilan_reference.json').read_text(encoding='utf-8'))
    scenario = copy.deepcopy(SCENARIOS[index])
    options = Options()
    routes = []
    for check in evidence['checks']:
        if check['name'] == scenario['nom']:
            routes.extend(public_transport(j, i) for i, j in enumerate(check.get('journeys', [])))
        elif check['name'].startswith(scenario['nom'] + ' — '):
            routes.extend(roadside(j, scenario, evidence['requested_departure'], options) for j in check.get('journeys', []))
    return {'schema_version': '0.3', 'created_at': evidence['created_at'], 'snapshot': True,
            'scenario': scenario, 'options': asdict(options), 'requested_departure': evidence['requested_departure'],
            'routes': keep_fastest_transit(routes), 'errors': [], 'warnings': []}


def csv_export(bundle: dict) -> str:
    """Exporter une ligne par trajet avec unités lisibles, sources et hypothèses.

    Les conversions mètres -> km et secondes -> minutes servent ici à la lecture ;
    le modèle interne garde les unités d'origine. Le JSON conserve le détail
    des tronçons, qui n'est pas développé dans ce tableau de synthèse.
    """
    # Sérialisation de sortie : une ligne par trajet, séparateur « ; » et BOM
    # UTF-8 pour la lecture des accents dans Excel. Ce CSV est un export produit
    # par l'application, pas une source supplémentaire collectée sur Internet.
    stream = io.StringIO(newline='')
    fields = ['trajet', 'mode', 'source', 'distance_km', 'duree_totale_min',
              'attente_initiale_min', 'kg_co2e_personne', 'depart_demande', 'cree_le',
              'occupants_voiture', 'hypotheses', 'note_carbone']
    writer = csv.DictWriter(stream, fieldnames=fields, delimiter=';')
    writer.writeheader()
    for route in bundle['routes']:
        writer.writerow(dict(trajet=route['label'], mode=route['mode'], source=route['source'],
            distance_km=round(route['distance_m']/1000, 3) if route['distance_m'] is not None else '',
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
