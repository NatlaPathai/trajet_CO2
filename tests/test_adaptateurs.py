import unittest
from pathlib import Path
from ecotrajets import (HttpClient, ImpactClient, SourceError, decode_polyline,
    german_airports, iso_time, normalize_transit, parse_gpx)


class AdaptateurTests(unittest.TestCase):
    def test_gpx_route_total_not_nested_steps(self):
        path = Path(__file__).parent / 'fixtures/route_synthetique.gpx'
        route = parse_gpx(path.read_bytes(), 'WALK')
        self.assertEqual(route['distance_m'], 150)
        self.assertEqual(route['duration_s'], 120)
        self.assertEqual(route['geometry'][0], [52.52, 13.41])

    def test_gpx_missing_total_is_not_zero(self):
        with self.assertRaises(ValueError):
            parse_gpx(b'<gpx><rte><rtept lat="52" lon="13"/></rte></gpx>', 'WALK')

    def test_invalid_xml_becomes_a_recoverable_source_error(self):
        with self.assertRaises(ValueError):
            parse_gpx(b'<gpx>document incomplet', 'WALK')

    def test_polyline_reference_precision(self):
        points = decode_polyline('_p~iF~ps|U_ulLnnqC_mqNvxq`@', 5)
        self.assertEqual(points, [[38.5, -120.2], [40.7, -120.95], [43.252, -126.453]])
        with self.assertRaises(ValueError):
            decode_polyline('_')

    def test_transit_wait_and_missing_distance(self):
        item = {'duration': 600, 'startTime': '2026-11-20T09:10:00+01:00',
                'endTime': '2026-11-20T09:20:00+01:00', 'transfers': 0,
                'legs': [{'mode': 'HIGHSPEED_RAIL', 'duration': 600,
                          'startTime': '2026-11-20T09:10:00+01:00', 'endTime': '2026-11-20T09:20:00+01:00',
                          'from': {'name': 'A'}, 'to': {'name': 'B'}}]}
        journey = normalize_transit({'itineraries': [item]}, '2026-11-20T08:00:00Z')[0]
        self.assertEqual(journey['initial_wait_s'], 600)
        self.assertEqual(journey['door_to_door_s'], 1200)
        self.assertIsNone(journey['distance_m'])
        self.assertIsNone(journey['legs'][0]['distance_m'])

    def test_cancelled_journey_excluded(self):
        self.assertEqual(normalize_transit({'itineraries': [{'legs': [{'cancelled': True}]}]}, '2026-11-20T08:00:00Z'), [])

    def test_no_timezone_is_rejected(self):
        with self.assertRaises(ValueError):
            iso_time('2026-11-20T09:00:00')

    def test_carbon_missing_mode_not_zero(self):
        impact = ImpactClient(None)
        self.assertIsNone(impact.estimate('UNKNOWN', 1000))
        self.assertIsNone(impact.estimate('BUS', None))
        impact.calls[(9, 1)] = 0.1
        self.assertAlmostEqual(impact.estimate('BUS', 1250), 0.125)
        journey = {'legs': [{'mode': 'BUS', 'distance_m': 1250}, {'mode': 'UNKNOWN', 'distance_m': 10}]}
        impact.enrich(journey)
        self.assertIsNone(journey['carbon_kg'])

    def test_airplane_uses_distance_band_not_1km_factor(self):
        impact = ImpactClient(None)
        impact.calls[(1, 500)] = 99
        self.assertEqual(impact.estimate('AIRPLANE', 500100), 99)

    def test_airports_filters_country_and_scheduled_service(self):
        text = ('ident,name,type,iso_country,scheduled_service,iata_code,latitude_deg,longitude_deg\n'
                'EDDB,Berlin,large_airport,DE,yes,BER,52.36,13.5\n'
                'EDXX,Closed,medium_airport,DE,no,XXX,50,10\n'
                'LFPG,Paris,large_airport,FR,yes,CDG,49,2\n')
        self.assertEqual([a['iata'] for a in german_airports(text)], ['BER'])


if __name__ == '__main__':
    unittest.main()
