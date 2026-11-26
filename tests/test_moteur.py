import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ecotrajets import SCENARIOS, SourceError
from moteur import (Options, airport_access_point, compare, csv_export, flight_route,
                    geojson_export, roadside, validate_scenario)


def road():
    return {'mode': 'CAR', 'source': 'openrouteservice', 'distance_m': 10000,
            'duration_s': 600, 'carbon_kg': 2, 'distance_method': 'total_GPX_fournisseur',
            'geometry': [[52,13],[52.1,13.1]]}


class ComparisonTests(unittest.TestCase):
    def test_occupancy_and_parking_without_mutating_source(self):
        source = road()
        route = roadside(source, SCENARIOS[0], '2026-11-20T09:00:00+01:00', Options(occupants=2, parking_min=10))
        self.assertEqual(route['carbon_kg'], 1)
        self.assertEqual(route['elapsed_s'], 1200)
        self.assertEqual(sum(x['duration_s'] for x in route['legs']), 1200)
        self.assertEqual(source['carbon_kg'], 2)
        self.assertEqual(source['duration_s'], 600)

    def test_flight_includes_transfers_and_margins(self):
        origin = {'iata':'BER','lat':52.36,'lon':13.50}
        destination = {'iata':'HAM','lat':53.63,'lon':9.99}
        options = Options(occupants=2, preflight_min=90, exit_min=30)
        route = flight_route(SCENARIOS[0], '2026-11-20T09:00:00+01:00', options,
                             origin, destination, road(), road(), 50)
        self.assertTrue(route['simulated'])
        self.assertEqual(route['carbon_kg'], 52)
        self.assertEqual(route['elapsed_s'], sum(x['duration_s'] for x in route['legs']))
        self.assertGreater(route['elapsed_s'], 120*60+2*600)
        self.assertIn('non vérifiés',route['notes'][0])

    def test_incomplete_flight_carbon_stays_unknown(self):
        access = road()
        access['carbon_kg'] = None
        route = flight_route(SCENARIOS[0], '2026-11-20T09:00:00+01:00', Options(),
            {'iata':'BER','lat':52,'lon':13}, {'iata':'HAM','lat':53,'lon':10}, access, road(), 50)
        self.assertIsNone(route['carbon_kg'])

    def test_same_airport_rejected(self):
        airport = {'iata':'BER','lat':52,'lon':13}
        with self.assertRaises(ValueError):
            flight_route(SCENARIOS[0], '2026-11-20T09:00:00+01:00', Options(), airport, airport, road(), road(), 50)

    def test_airport_access_rejects_similar_name_far_away(self):
        class FakeHttp:
            def request(self, *args, **kwargs):
                return json.dumps([
                    {'country':'DE','name':'Flughafen BER','lat':48,'lon':7,'id':'wrong'},
                    {'country':'DE','name':'Flughafen BER','lat':52.365,'lon':13.51,'id':'right'},
                ]).encode()
        chosen = airport_access_point(FakeHttp(),{'iata':'BER','lat':52.36,'lon':13.50})
        self.assertEqual(chosen['stop_id'],'right')
        self.assertIn('approximatif',chosen['method'])

    def test_one_provider_failure_preserves_other_results(self):
        journey = {'mode':'TRANSIT','source':'Transitous','duration_s':600,'door_to_door_s':900,
                   'distance_m':1000,'initial_wait_s':300,'legs':[{'mode':'BUS','duration_s':600}],
                   'carbon_kg':1}
        with tempfile.TemporaryDirectory() as tmp, \
            patch('moteur.fetch_ors',side_effect=SourceError('Indisponible')), \
            patch('moteur.fetch_transit',return_value={}), \
            patch('moteur.normalize_transit',return_value=[journey]), \
            patch('moteur.ImpactClient.enrich'):
            result = compare(Path(tmp),SCENARIOS[0],'2026-11-20T09:00:00+01:00',Options(include_flight=False))
        self.assertEqual(len(result['errors']),3)
        self.assertEqual(len(result['routes']),1)
        self.assertEqual(result['routes'][0]['elapsed_s'],900)

    def test_export_coordinate_order_and_provenance(self):
        source = road()
        source['geometry_simplified'] = True
        route = roadside(source,SCENARIOS[0],'2026-11-20T09:00:00+01:00',Options())
        geo = geojson_export(route)
        self.assertEqual(geo['features'][0]['geometry']['coordinates'][0],[13,52])
        self.assertEqual(geo['features'][0]['properties']['source'],'openrouteservice')
        self.assertIs(geo['features'][0]['properties']['geometry_simplified'],True)
        text = csv_export({'routes':[route], 'requested_departure':route['start'],
                           'created_at':route['start'], 'options':{'occupants':1}})
        self.assertIn('occupants_voiture',text)
        self.assertIn('Aucune',text.replace('aucune','Aucune'))

    def test_invalid_points_and_options_rejected(self):
        with self.assertRaises(ValueError):
            validate_scenario({'depart':{'lat':52,'lon':13},'arrivee':{'lat':52,'lon':13}})
        with self.assertRaises(ValueError):
            Options(occupants=0).validate()


if __name__=='__main__':
    unittest.main()
