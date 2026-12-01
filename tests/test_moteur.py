import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ecotrajets import SCENARIOS, SourceError
from moteur import (Options, compare, csv_export, geojson_export, load_demo, roadside, validate_scenario)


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


    def test_one_provider_failure_preserves_other_results(self):
        journey = {'mode':'TRANSIT','source':'Transitous','duration_s':600,'door_to_door_s':900,
                   'distance_m':1000,'initial_wait_s':300,'legs':[{'mode':'BUS','duration_s':600}],
                   'carbon_kg':1}
        with tempfile.TemporaryDirectory() as tmp, \
            patch('moteur.fetch_ors',side_effect=SourceError('Indisponible')), \
            patch('moteur.fetch_transit',return_value={}), \
            patch('moteur.normalize_transit',return_value=[journey]), \
            patch('moteur.ImpactClient.enrich'):
            result = compare(Path(tmp),SCENARIOS[0],'2026-11-20T09:00:00+01:00',Options())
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


    def test_all_recorded_examples_cover_the_four_supported_modes(self):
        root = Path(__file__).resolve().parents[1]
        for index in range(3):
            bundle = load_demo(root,index)
            self.assertEqual(bundle['schema_version'],'0.3')
            self.assertEqual(set(bundle['options']),{'occupants','parking_min'})
            self.assertEqual({r['mode'] for r in bundle['routes']},{'WALK','BIKE','CAR','TRANSIT'})
            self.assertEqual(len(bundle['routes']),4)
            self.assertTrue(all(r.get('carbon_kg') is not None for r in bundle['routes']))
            table = csv_export(bundle)
            self.assertEqual(len(table.splitlines()),5)

    def test_compare_requests_only_three_road_modes_and_public_transport(self):
        def fake_ors(client,scenario,mode,key):
            journey = road()
            journey['mode'] = mode
            return b'',journey
        journey = {'mode':'TRANSIT','source':'Transitous','duration_s':600,'door_to_door_s':900,
                   'distance_m':1000,'initial_wait_s':300,'legs':[{'mode':'BUS','duration_s':600}],
                   'carbon_kg':1}
        # La première proposition a moins de temps en mouvement mais davantage
        # d'attente. Le choix doit porter sur le total, indépendamment de l'ordre.
        slower = {**journey, 'duration_s':300, 'initial_wait_s':900, 'door_to_door_s':1200}
        with tempfile.TemporaryDirectory() as tmp, \
            patch('moteur.fetch_ors',side_effect=fake_ors) as roads, \
            patch('moteur.fetch_transit',return_value={}) as transit, \
            patch('moteur.normalize_transit',return_value=[slower,journey]), \
            patch('moteur.ImpactClient.enrich') as carbon:
            result = compare(Path(tmp),SCENARIOS[0],'2026-11-20T09:00:00+01:00',Options())
        self.assertEqual([call.args[2] for call in roads.call_args_list],['WALK','BIKE','CAR'])
        self.assertEqual(transit.call_count,1)
        self.assertEqual({r['mode'] for r in result['routes']},{'WALK','BIKE','CAR','TRANSIT'})
        self.assertEqual(len(result['routes']),4)
        transit_route = next(r for r in result['routes'] if r['mode']=='TRANSIT')
        self.assertEqual(transit_route['elapsed_s'],900)
        self.assertEqual(transit_route['initial_wait_s'],300)
        self.assertEqual(transit_route['label'],'Transports publics')
        self.assertEqual(carbon.call_count,4)
        self.assertFalse(result['errors'])


if __name__=='__main__':
    unittest.main()
