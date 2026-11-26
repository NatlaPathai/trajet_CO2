"""Adaptateurs du jalon 1. Python 3.11+, bibliothèque standard uniquement.

Unités internes : mètres, secondes, kg CO2e par personne ; coordonnées lat/lon.
Les réponses réelles et les exemples synthétiques ne sont jamais confondus.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

VERSION = '0.2.0'
ORS_URL = 'https://api.heigit.org/openrouteservice/v2/directions'
TRANSIT_URL = 'https://api.transitous.org/api/v6/plan'
IMPACT_URL = 'https://impactco2.fr/api/v1/transport'
AIRPORT_URL = 'https://davidmegginson.github.io/ourairports-data/airports.csv'
CARBON_NOTE = 'Facteurs Impact CO₂ non adaptés spécifiquement à l’Allemagne ; aucune correction géographique.'
MODE_IDS = {
    'WALK': 30, 'BIKE': 7, 'CAR': 4, 'HIGHSPEED_RAIL': 2,
    'LONG_DISTANCE': 3, 'NIGHT_RAIL': 3, 'REGIONAL_RAIL': 15,
    'REGIONAL_FAST_RAIL': 15, 'SUBURBAN': 14, 'SUBWAY': 11,
    'TRAM': 10, 'BUS': 9, 'COACH': 6, 'AIRPLANE': 1,
}
SCENARIOS = [
    {'id': 'berlin-hambourg', 'nom': 'Berlin → Hambourg',
     'depart': {'nom': 'Alexanderplatz', 'lat': 52.5219, 'lon': 13.4132},
     'arrivee': {'nom': 'Rathaus Hamburg', 'lat': 53.5503, 'lon': 9.9920}},
    {'id': 'berlin-munich', 'nom': 'Berlin → Munich',
     'depart': {'nom': 'Alexanderplatz', 'lat': 52.5219, 'lon': 13.4132},
     'arrivee': {'nom': 'Marienplatz', 'lat': 48.1372, 'lon': 11.5756}},
    {'id': 'francfort-cologne', 'nom': 'Francfort → Cologne',
     'depart': {'nom': 'Römerberg', 'lat': 50.1106, 'lon': 8.6821},
     'arrivee': {'nom': 'Kölner Dom', 'lat': 50.9413, 'lon': 6.9583}},
]


class SourceError(RuntimeError):
    pass


def load_env(path: Path) -> dict[str, str]:
    values = {}
    if path.exists():
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                key, value = line.split('=', 1)
                values[key.strip()] = value.strip().strip('\"').strip("'")
    for key in ('APP_CONTACT', 'ORS_API_KEY', 'IMPACT_CO2_API_KEY'):
        if key in os.environ:
            values[key] = os.environ[key]
    return values


def iso_time(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if dt.tzinfo is None:
        raise ValueError('Date attendue avec fuseau : 2026-11-20T09:00:00+01:00')
    return dt


def haversine(a, b) -> float:
    la, lo, lb, lob = map(math.radians, (a[0], a[1], b[0], b[1]))
    v = math.sin((lb-la)/2)**2 + math.cos(la)*math.cos(lb)*math.sin((lob-lo)/2)**2
    return 6371008.8 * 2 * math.asin(math.sqrt(min(1, v)))


def decode_polyline(encoded: str, precision: int = 6) -> list[list[float]]:
    coords, cursor, lat, lon = [], 0, 0, 0
    while cursor < len(encoded):
        values = []
        for _ in range(2):
            result, shift = 0, 0
            while True:
                if cursor >= len(encoded) or shift > 60:
                    raise ValueError('Tracé polyline incomplet ou invalide')
                byte = ord(encoded[cursor]) - 63
                cursor += 1
                if not 0 <= byte <= 63:
                    raise ValueError('Caractère polyline invalide')
                result |= (byte & 31) << shift
                shift += 5
                if byte < 32:
                    break
            values.append(~(result >> 1) if result & 1 else result >> 1)
        lat += values[0]
        lon += values[1]
        coords.append([lat / 10**precision, lon / 10**precision])
    return coords


def path_distance(coords) -> float:
    return sum(haversine(a, b) for a, b in zip(coords, coords[1:]))


def nonnegative(value, field: str) -> float:
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError(f'{field} doit être positif ou nul et fini')
    return value


class HttpClient:
    def __init__(self, cache: Path, contact: str = ''):
        self.cache = cache
        self.cache.mkdir(parents=True, exist_ok=True)
        self.contact = contact
        self.last_transit_call = 0.0

    def request(self, url, *, params=None, payload=None, token='', ttl=3600) -> bytes:
        if params:
            url += '?' + urlencode(params)
        transit = url.startswith('https://api.transitous.org/')
        if transit and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+|https?://\S+', self.contact):
            raise SourceError('Renseigner APP_CONTACT dans .env avant tout appel Transitous.')
        body = None if payload is None else json.dumps(payload).encode('utf-8')
        # Le jeton n'est ni stocké dans le nom du cache ni dans les journaux.
        key = hashlib.sha256(url.encode() + (body or b'')).hexdigest()
        path = self.cache / (key + '.bin')
        if path.exists() and time.time() - path.stat().st_mtime < ttl:
            return path.read_bytes()
        if transit:
            time.sleep(max(0, 1 - (time.monotonic() - self.last_transit_call)))
            self.last_transit_call = time.monotonic()
        headers = {'User-Agent': f'EcoTrajets-IOD/{VERSION}' + (f' ({self.contact})' if transit else ''),
                   'Accept': '*/*'}
        if body is not None:
            headers['Content-Type'] = 'application/json'
        if token:
            headers['Authorization'] = token
        try:
            with urlopen(Request(url, data=body, headers=headers), timeout=60) as response:
                result = response.read(30_000_001)
            if len(result) > 30_000_000:
                raise SourceError('Réponse trop volumineuse (> 30 Mo).')
        except HTTPError as exc:
            labels = {401: 'authentification refusée', 403: 'accès refusé ou quota épuisé',
                      429: 'trop de requêtes ; réessayer plus tard', 404: 'point d’API introuvable'}
            raise SourceError(f'HTTP {exc.code} : {labels.get(exc.code, "erreur du fournisseur")}.') from None
        except (URLError, TimeoutError, OSError):
            raise SourceError('Connexion impossible ou délai dépassé ; vérifier Internet et réessayer.') from None
        path.write_bytes(result)
        return result


def parse_gpx(body: bytes, mode: str) -> dict:
    """Lit le total de la route ORS, jamais la somme des extensions de tous niveaux."""
    if b'<!DOCTYPE' in body.upper() or b'<!ENTITY' in body.upper():
        raise ValueError('Déclarations XML non autorisées')
    try:
        tree = ET.fromstring(body)
    except ET.ParseError:
        raise ValueError('Le fournisseur n’a pas renvoyé un document GPX/XML valide.') from None
    local = lambda tag: tag.rsplit('}', 1)[-1]
    routes = [node for node in tree if local(node.tag) == 'rte']
    if len(routes) != 1:
        raise ValueError('Une seule route GPX est attendue')
    route = routes[0]
    coords = [[float(node.attrib['lat']), float(node.attrib['lon'])]
              for node in route if local(node.tag) == 'rtept']
    totals = {}
    for child in route:
        if local(child.tag) == 'extensions':
            totals = {local(node.tag): node.text for node in child}
    if not coords or 'distance' not in totals or 'duration' not in totals:
        raise ValueError('GPX sans tracé ou sans total distance/durée exploitable')
    distance = nonnegative(totals['distance'], 'Distance GPX')
    duration = nonnegative(totals['duration'], 'Durée GPX')
    for lat, lon in coords:
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError('Coordonnées GPX invalides')
    return {'source': 'openrouteservice', 'mode': mode, 'distance_m': distance,
            'duration_s': duration, 'distance_method': 'total_GPX_fournisseur',
            'geometry': coords, 'carbon_kg': None}


def fetch_ors(client: HttpClient, scenario: dict, mode: str, key: str) -> tuple[bytes, dict]:
    if not key:
        raise SourceError('Clé ORS_API_KEY manquante : appel non effectué.')
    profile = {'WALK': 'foot-walking', 'BIKE': 'cycling-regular', 'CAR': 'driving-car'}[mode]
    a, b = scenario['depart'], scenario['arrivee']
    payload = {'coordinates': [[a['lon'], a['lat']], [b['lon'], b['lat']]],
               'units': 'm', 'instructions': False}
    body = client.request(f'{ORS_URL}/{profile}/gpx', payload=payload, token=key, ttl=86400)
    return body, parse_gpx(body, mode)


def fetch_transit(client: HttpClient, scenario: dict, departure: str) -> dict:
    iso_time(departure)
    a, b = scenario['depart'], scenario['arrivee']
    params = {'fromPlace': f"{a['lat']},{a['lon']}", 'toPlace': f"{b['lat']},{b['lon']}",
              'time': departure, 'numItineraries': 3, 'maxItineraries': 3,
              'preTransitModes': 'WALK', 'postTransitModes': 'WALK', 'directModes': '',
              'transitModes': 'RAIL,BUS,COACH,TRAM,SUBWAY', 'detailedLegs': 'true'}
    return json.loads(client.request(TRANSIT_URL, params=params, ttl=300))


def normalize_transit(data: dict, requested: str) -> list[dict]:
    results = []
    for item in data.get('itineraries', [])[:3]:
        if any(leg.get('cancelled') for leg in item['legs']):
            continue
        legs = []
        for leg in item['legs']:
            geom = leg.get('legGeometry') or {}
            coords = decode_polyline(geom['points'], int(geom.get('precision', 6))) if geom.get('points') else []
            distance = leg.get('distance')
            method = 'distance_fournisseur'
            if distance is None:
                distance = path_distance(coords) if len(coords) >= 2 else None
                method = 'approximation_depuis_trace' if distance is not None else 'indisponible'
            legs.append({'mode': leg['mode'], 'duration_s': nonnegative(leg['duration'], 'Durée'),
                         'distance_m': nonnegative(distance, 'Distance') if distance is not None else None,
                         'distance_method': method, 'geometry': coords,
                         'from': leg['from']['name'], 'to': leg['to']['name'],
                         'start': leg['startTime'], 'end': leg['endTime'],
                         'line': leg.get('displayName', ''), 'realtime': leg.get('realTime', False),
                         'carbon_kg': None})
        initial_wait = max(0, (iso_time(item['startTime']) - iso_time(requested)).total_seconds())
        duration = (iso_time(item['endTime']) - iso_time(item['startTime'])).total_seconds()
        if duration < 0:
            raise ValueError('Horaires incohérents')
        results.append({'source': 'Transitous', 'mode': 'TRANSIT', 'legs': legs,
                        'start': item['startTime'], 'end': item['endTime'],
                        'duration_s': duration, 'initial_wait_s': initial_wait,
                        'door_to_door_s': duration + initial_wait,
                        'transfer_wait_s': max(0, duration - sum(x['duration_s'] for x in legs)),
                        'distance_m': sum(x['distance_m'] for x in legs) if all(x['distance_m'] is not None for x in legs) else None,
                        'transfers': item.get('transfers'), 'carbon_kg': None})
    return results


class ImpactClient:
    def __init__(self, http: HttpClient, key: str = ''):
        self.http, self.key, self.calls = http, key, {}
        self.warnings = []

    def estimate(self, mode: str, distance_m: float | None) -> float | None:
        transport = MODE_IDS.get(mode)
        if transport is None or distance_m is None:
            return None
        km = nonnegative(distance_m, 'Distance') / 1000
        if km == 0:
            return 0.0
        # L'API documente des km entiers. Pour les modes terrestres, un facteur
        # obtenu à 1 km est appliqué à la distance exacte (linéarité vérifiée).
        # Pour l'avion, interroger la distance arrondie : classes court/long courrier.
        request_km = max(1, int(km + 0.5)) if mode == 'AIRPLANE' else 1
        signature = (transport, request_km)
        if signature not in self.calls:
            params = {'km': request_km, 'transports': transport, 'displayAll': 1,
                      'includeConstruction': 1, 'ignoreRadiativeForcing': 0, 'occupencyRate': 1}
            data = json.loads(self.http.request(IMPACT_URL, params=params,
                token=f'Bearer {self.key}' if self.key else '', ttl=86400))
            if data.get('warning'):
                self.warnings.append(str(data['warning']))
            matches = [row for row in data.get('data', []) if row.get('id') == transport]
            if len(matches) != 1:
                raise SourceError(f'Impact CO₂ ne fournit pas le mode demandé ({transport}).')
            self.calls[signature] = nonnegative(matches[0]['value'], 'Émissions')
        result = self.calls[signature]
        return result if mode == 'AIRPLANE' else result * km

    def enrich(self, journey: dict):
        for leg in journey.get('legs', []):
            leg['carbon_kg'] = self.estimate(leg['mode'], leg['distance_m'])
        if 'legs' in journey:
            values = [leg['carbon_kg'] for leg in journey['legs']]
            journey['carbon_kg'] = sum(values) if values and all(v is not None for v in values) else None
        else:
            journey['carbon_kg'] = self.estimate(journey['mode'], journey['distance_m'])
        journey['carbon_note'] = CARBON_NOTE


def german_airports(csv_text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(csv_text.lstrip('\ufeff')))
    required = {'iso_country', 'scheduled_service', 'type', 'iata_code', 'latitude_deg', 'longitude_deg', 'name', 'ident'}
    if not required.issubset(reader.fieldnames or []):
        raise ValueError('Colonnes OurAirports manquantes')
    rows = []
    for row in reader:
        if row['iso_country'] == 'DE' and row['scheduled_service'] == 'yes' and row['iata_code'] and row['type'] in ('large_airport', 'medium_airport'):
            rows.append({'ident': row['ident'], 'iata': row['iata_code'], 'name': row['name'],
                         'lat': float(row['latitude_deg']), 'lon': float(row['longitude_deg']),
                         'municipality': row.get('municipality', '')})
    return rows


def nearest_airports(place: dict, airports: list[dict], limit=3) -> list[dict]:
    return sorted([dict(row, straight_distance_m=haversine((place['lat'], place['lon']), (row['lat'], row['lon'])))
                   for row in airports], key=lambda row: row['straight_distance_m'])[:limit]


def dump_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def utc_now():
    return datetime.now(timezone.utc).isoformat()
