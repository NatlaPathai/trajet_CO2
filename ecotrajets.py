"""Collecter et harmoniser les réponses des fournisseurs de données.

Ce fichier ne dessine pas la carte : il transforme les formats externes
(GPX/XML, JSON) en dictionnaires Python utilisables par moteur.py.

Conventions internes : distances en mètres, durées en secondes, émissions
en kg CO2e par personne et coordonnées [latitude, longitude].
Un résultat inconnu reste None, pour ne pas le confondre avec un vrai zéro.
"""
from __future__ import annotations

import hashlib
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

VERSION = '0.3.0'
# Adresses des trois services de collecte principaux. Le géocodage Pelias
# (recherche de lieux) est appelé en complément dans moteur.py.
ORS_URL = 'https://api.heigit.org/openrouteservice/v2/directions'
TRANSIT_URL = 'https://api.transitous.org/api/v6/plan'
IMPACT_URL = 'https://impactco2.fr/api/v1/transport'
CARBON_NOTE = 'Facteurs Impact CO₂ non adaptés spécifiquement à l’Allemagne ; aucune correction géographique.'
# Correspondance sémantique : mode utilisé dans notre modèle -> identifiant
# compris par Impact CO2. HIGHSPEED_RAIL -> 2 signifie « utiliser la catégorie
# TGV française », pas « les émissions d'un ICE sont identiques à celles du TGV ».
MODE_IDS = {
    'WALK': 30, 'BIKE': 7, 'CAR': 4, 'HIGHSPEED_RAIL': 2,
    'LONG_DISTANCE': 3, 'NIGHT_RAIL': 3, 'REGIONAL_RAIL': 15,
    'REGIONAL_FAST_RAIL': 15, 'SUBURBAN': 14, 'SUBWAY': 11,
    'TRAM': 10, 'BUS': 9, 'COACH': 6,
}
# Points publics de démonstration ; ce ne sont pas des données renvoyées par API.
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
    """Lire les paramètres privés ; les variables d'environnement sont prioritaires.

    .env contient des clés d'accès et un contact, pas les données des trajets.
    Il reste local et est exclu du dépôt par .gitignore.
    """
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
    """Interpréter une date avec fuseau pour comparer correctement les horaires."""
    dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if dt.tzinfo is None:
        raise ValueError('Date attendue avec fuseau : 2026-11-20T09:00:00+01:00')
    return dt


def haversine(a, b) -> float:
    """Distance à vol d'oiseau, en mètres, entre deux couples (latitude, longitude).

    Sert à mesurer les segments des tracés et à valider la séparation des points ;
    ne remplace pas un calcul routier ou ferroviaire.
    """
    la, lo, lb, lob = map(math.radians, (a[0], a[1], b[0], b[1]))
    v = math.sin((lb-la)/2)**2 + math.cos(la)*math.cos(lb)*math.sin((lob-lo)/2)**2
    return 6371008.8 * 2 * math.asin(math.sqrt(min(1, v)))


def decode_polyline(encoded: str, precision: int = 6) -> list[list[float]]:
    """Décompresser le tracé MOTIS en une liste de points [latitude, longitude].

    La polyline encode des écarts successifs entre coordonnées sous forme de
    caractères. La précision fournie par l'API détermine l'échelle de décodage.
    """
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
    """Additionner les distances entre points successifs d'un tracé décodé.

    La longueur obtenue dépend de la finesse du tracé : c'est une approximation
    utilisée lorsque Transitous n'envoie pas de distance pour un tronçon.
    """
    return sum(haversine(a, b) for a, b in zip(coords, coords[1:]))


def nonnegative(value, field: str) -> float:
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError(f'{field} doit être positif ou nul et fini')
    return value


class HttpClient:
    """Accès HTTP commun : authentification, cache, identification et erreurs.

    Le cache .cache/ conserve les octets de réponse, avant leur interprétation.
    ttl est la durée de réutilisation en secondes, pas un quota de requêtes.
    Un fichier périmé n'est plus réutilisé ; le programme le remplace au prochain
    appel correspondant, sans supprimer automatiquement tous les anciens caches.
    """
    def __init__(self, cache: Path, contact: str = ''):
        self.cache = cache
        self.cache.mkdir(parents=True, exist_ok=True)
        self.contact = contact
        self.last_transit_call = 0.0

    def request(self, url, *, params=None, payload=None, token='', ttl=3600) -> bytes:
        """Retourner une réponse brute : cache récent ou nouvel appel fournisseur.

        params devient la chaîne de requête de l'URL. Sans payload, la requête
        est un GET ; avec payload, le dictionnaire est envoyé en JSON par POST.
        token est transmis dans Authorization, pas dans les exports de trajets.
        """
        if params:
            url += '?' + urlencode(params)
        transit = url.startswith('https://api.transitous.org/')
        if transit and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+|https?://\S+', self.contact):
            raise SourceError('Renseigner APP_CONTACT dans .env avant tout appel Transitous.')
        # Frontière Python -> HTTP : sérialiser le corps en JSON UTF-8. Le format
        # de réponse est indépendant : ORS reçoit du JSON mais renvoie du GPX.
        body = None if payload is None else json.dumps(payload).encode('utf-8')
        # Deux appels ayant la même URL et le même corps partagent une entrée
        # de cache. Ce hachage produit un nom de fichier, il ne chiffre pas la réponse.
        # Le jeton n'est ni stocké dans le nom du cache ni dans les journaux.
        key = hashlib.sha256(url.encode() + (body or b'')).hexdigest()
        path = self.cache / (key + '.bin')
        if path.exists() and time.time() - path.stat().st_mtime < ttl:
            return path.read_bytes()
        if transit:
            # Espacer les appels faits par cette instance du client, tout en
            # identifiant l'application avec le contact requis par Transitous.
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
        # Le cache contient la réponse brute, sans harmonisation. Même un octet
        # présent en cache doit encore passer par le parseur et ses contrôles.
        path.write_bytes(result)
        return result


def parse_gpx(body: bytes, mode: str) -> dict:
    """Transformer le GPX/XML ORS en trajet au format commun de l'application.

    Les points rtept donnent le tracé ; les extensions de rte donnent la distance
    et la durée totales. Les extensions des points ne doivent pas être ajoutées
    aux totaux de la route, ce qui compterait certaines informations deux fois.
    """
    if b'<!DOCTYPE' in body.upper() or b'<!ENTITY' in body.upper():
        raise ValueError('Déclarations XML non autorisées')
    try:
        tree = ET.fromstring(body)
    except ET.ParseError:
        raise ValueError('Le fournisseur n’a pas renvoyé un document GPX/XML valide.') from None
    # Retirer le préfixe d'espace de noms XML permet de lire les balises même
    # lorsque l'URL de l'espace de noms change entre versions du GPX d'ORS.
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
    # Frontière texte XML -> nombres : convertir les chaînes en flottants et
    # refuser les valeurs négatives, infinies ou NaN avant tout calcul carbone.
    distance = nonnegative(totals['distance'], 'Distance GPX')
    duration = nonnegative(totals['duration'], 'Durée GPX')
    for lat, lon in coords:
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError('Coordonnées GPX invalides')
    # Le carbone est ajouté plus tard, avec une autre source : Impact CO2.
    # Modèle commun : les noms et unités ci-dessous seront aussi utilisés pour
    # Transitous. Cette harmonisation permet une comparaison sans tester le format
    # XML/JSON dans l'interface. distance_method garde la provenance de la mesure.
    return {'source': 'openrouteservice', 'mode': mode, 'distance_m': distance,
            'duration_s': duration, 'distance_method': 'total_GPX_fournisseur',
            'geometry': coords, 'carbon_kg': None}


def fetch_ors(client: HttpClient, scenario: dict, mode: str, key: str) -> tuple[bytes, dict]:
    """Demander un parcours terrestre à ORS et interpréter son GPX natif.

    Retour : (réponse GPX brute, dictionnaire normalisé). Cette séparation
    permet de conserver la preuve de collecte dans un script de validation.
    """
    if not key:
        raise SourceError('Clé ORS_API_KEY manquante : appel non effectué.')
    profile = {'WALK': 'foot-walking', 'BIKE': 'cycling-regular', 'CAR': 'driving-car'}[mode]
    a, b = scenario['depart'], scenario['arrivee']
    # ORS attend longitude avant latitude, à l'inverse de nos points internes.
    payload = {'coordinates': [[a['lon'], a['lat']], [b['lon'], b['lat']]],
               'units': 'm', 'instructions': False}
    body = client.request(f'{ORS_URL}/{profile}/gpx', payload=payload, token=key, ttl=86400)
    return body, parse_gpx(body, mode)


def fetch_transit(client: HttpClient, scenario: dict, departure: str) -> dict:
    """Obtenir le JSON brut des correspondances Transitous/MOTIS.

    Les accès et sorties se font à pied ; les trajets directs sans transport
    public sont désactivés. La transformation en modèle commun est séparée,
    dans normalize_transit(), pour rendre la collecte et l'harmonisation lisibles.
    """
    iso_time(departure)
    a, b = scenario['depart'], scenario['arrivee']
    # Jusqu'à trois candidats sont demandés pour pouvoir comparer leurs durées
    # totales ensuite. Demander un seul candidat ne garantit pas que ce soit le
    # plus rapide selon notre critère, qui inclut l'attente depuis l'heure choisie.
    params = {'fromPlace': f"{a['lat']},{a['lon']}", 'toPlace': f"{b['lat']},{b['lon']}",
              'time': departure, 'numItineraries': 3, 'maxItineraries': 3,
              'preTransitModes': 'WALK', 'postTransitModes': 'WALK', 'directModes': '',
              'transitModes': 'RAIL,BUS,COACH,TRAM,SUBWAY', 'detailedLegs': 'true'}
    return json.loads(client.request(TRANSIT_URL, params=params, ttl=300))


def normalize_transit(data: dict, requested: str) -> list[dict]:
    """Convertir jusqu'à trois propositions MOTIS en trajets composés de tronçons.

    Les champs externes (startTime, legGeometry, etc.) sont remappés vers
    start, geometry, distance_m et duration_s. La méthode de distance est
    conservée afin de distinguer valeur fournie et approximation depuis le tracé.
    """
    results = []
    for item in data.get('itineraries', [])[:3]:
        # Une proposition contenant un tronçon annulé n'est pas comparée.
        if any(leg.get('cancelled') for leg in item['legs']):
            continue
        legs = []
        for leg in item['legs']:
            geom = leg.get('legGeometry') or {}
            coords = decode_polyline(geom['points'], int(geom.get('precision', 6))) if geom.get('points') else []
            distance = leg.get('distance')
            method = 'distance_fournisseur'
            if distance is None:
                # Pas de distance routière de substitution ni de ligne droite
                # entre les villes : utiliser le tracé du tronçon s'il existe.
                distance = path_distance(coords) if len(coords) >= 2 else None
                method = 'approximation_depuis_trace' if distance is not None else 'indisponible'
            # Conserver le mode de CHAQUE tronçon : un trajet global TRANSIT
            # peut contenir WALK, SUBURBAN, BUS... Ces codes servent à la fois
            # au rapprochement carbone (MODE_IDS) et au style de la carte.
            # realtime est une indication reçue, pas un abonnement aux mises à jour.
            legs.append({'mode': leg['mode'], 'duration_s': nonnegative(leg['duration'], 'Durée'),
                         'distance_m': nonnegative(distance, 'Distance') if distance is not None else None,
                         'distance_method': method, 'geometry': coords,
                         'from': leg['from']['name'], 'to': leg['to']['name'],
                         'start': leg['startTime'], 'end': leg['endTime'],
                         'line': leg.get('displayName', ''), 'realtime': leg.get('realTime', False),
                         'carbon_kg': None})
        # Le voyage commence parfois après l'heure demandée par l'utilisateur.
        # Cette attente initiale est distincte de la durée entre premier départ
        # et dernière arrivée, qui inclut déjà les correspondances.
        initial_wait = max(0, (iso_time(item['startTime']) - iso_time(requested)).total_seconds())
        duration = (iso_time(item['endTime']) - iso_time(item['startTime'])).total_seconds()
        if duration < 0:
            raise ValueError('Horaires incohérents')
        # Temps total = arrivée - premier départ + attente avant ce départ.
        # Les attentes de correspondance sont déjà dans arrivée - premier départ :
        # les ajouter une seconde fois surestimerait la durée. Les dates munies
        # d'un fuseau permettent de comparer les instants malgré leurs décalages UTC.
        results.append({'source': 'Transitous', 'mode': 'TRANSIT', 'legs': legs,
                        'start': item['startTime'], 'end': item['endTime'],
                        'duration_s': duration, 'initial_wait_s': initial_wait,
                        'door_to_door_s': duration + initial_wait,
                        'transfer_wait_s': max(0, duration - sum(x['duration_s'] for x in legs)),
                        'distance_m': sum(x['distance_m'] for x in legs) if all(x['distance_m'] is not None for x in legs) else None,
                        'transfers': item.get('transfers'), 'carbon_kg': None})
    return results


class ImpactClient:
    """Relier un mode et une distance à une estimation de l'API Impact CO2.

    MODE_IDS choisit la catégorie française par analogie. Le fournisseur calcule
    les émissions ; ce client les applique aux distances de nos différents trajets.
    Aucun facteur de correction propre à l'Allemagne n'est ajouté.
    """
    def __init__(self, http: HttpClient, key: str = ''):
        self.http, self.key, self.calls = http, key, {}
        self.warnings = []

    def estimate(self, mode: str, distance_m: float | None) -> float | None:
        """Retourner des kg CO2e par personne, ou None si l'entrée est inconnue."""
        # Jointure entre sources par une table de correspondance sémantique :
        # (mode ORS/MOTIS, distance du parcours) -> catégorie Impact CO2 -> kg CO2e.
        # Il n'existe ici ni identifiant de voyage partagé ni conversion inventée
        # pour l'Allemagne. Une catégorie non reconnue reste inconnue (None).
        transport = MODE_IDS.get(mode)
        if transport is None or distance_m is None:
            return None
        km = nonnegative(distance_m, 'Distance') / 1000
        if km == 0:
            return 0.0
        # L'API documente des km entiers. Un facteur obtenu à 1 km est appliqué
        # à la distance terrestre exacte (linéarité vérifiée au premier jalon).
        request_km = 1
        # Petit cache en mémoire pour ne pas redemander le même facteur pour
        # plusieurs tronçons ; HttpClient fournit aussi un cache sur disque.
        signature = (transport, request_km)
        if signature not in self.calls:
            # displayAll évite que l'API masque un mode sur une courte distance.
            # Construction incluse, calcul voiture pour un occupant.
            # moteur.py ajuste ensuite la répartition entre les personnes.
            params = {'km': request_km, 'transports': transport, 'displayAll': 1,
                      'includeConstruction': 1, 'occupencyRate': 1}
            data = json.loads(self.http.request(IMPACT_URL, params=params,
                token=f'Bearer {self.key}' if self.key else '', ttl=86400))
            if data.get('warning'):
                self.warnings.append(str(data['warning']))
            # Chercher la catégorie par son identifiant plutôt que prendre le
            # premier élément : l'ordre de la réponse n'est pas une correspondance.
            matches = [row for row in data.get('data', []) if row.get('id') == transport]
            if len(matches) != 1:
                raise SourceError(f'Impact CO₂ ne fournit pas le mode demandé ({transport}).')
            self.calls[signature] = nonnegative(matches[0]['value'], 'Émissions')
        result = self.calls[signature]
        # Facteur API pour 1 km (kg CO2e/personne) x distance en km.
        # Ne pas arrondir ici : seuls les écrans et le CSV arrondissent ensuite.
        return result * km

    def enrich(self, journey: dict):
        """Ajouter le carbone au dictionnaire reçu, en le modifiant sur place.

        Pour un trajet multimodal, calculer chaque tronçon puis additionner.
        Si un tronçon est inconnu, ne pas présenter une somme partielle comme
        l'empreinte totale : carbon_kg reste None pour le trajet.
        """
        for leg in journey.get('legs', []):
            leg['carbon_kg'] = self.estimate(leg['mode'], leg['distance_m'])
        if 'legs' in journey:
            values = [leg['carbon_kg'] for leg in journey['legs']]
            journey['carbon_kg'] = sum(values) if values and all(v is not None for v in values) else None
        else:
            journey['carbon_kg'] = self.estimate(journey['mode'], journey['distance_m'])
        journey['carbon_note'] = CARBON_NOTE


def dump_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def utc_now():
    return datetime.now(timezone.utc).isoformat()
