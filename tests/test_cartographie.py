import unittest

import folium

from cartographie import add_route


class CartographieTests(unittest.TestCase):
    def test_multimodal_route_colors_and_walking_dashes(self):
        modes = ['WALK', 'BUS', 'SUBWAY', 'TRAM', 'REGIONAL_RAIL',
                 'HIGHSPEED_RAIL', 'WALK']
        route = {'mode': 'TRANSIT', 'legs': [
            {'mode': mode, 'geometry': [[52, 13], [52.1, 13.1]],
             'line': '<script>ligne</script>'} for mode in modes]}
        map_ = folium.Map()
        legend = add_route(map_, route)
        lines = [x for x in map_._children.values() if isinstance(x, folium.PolyLine)]
        self.assertEqual(len(lines), len(modes))
        self.assertEqual(len({x.options['color'] for x in lines[:-1]}), 6)
        self.assertEqual(lines[0].options['color'], lines[-1].options['color'])
        for mode, line in zip(modes, lines):
            self.assertEqual(line.options.get('dashArray'), '2 8' if mode == 'WALK' else None)
        self.assertEqual(legend.count('À pied'), 1)
        self.assertIn('Train à grande vitesse', legend)
        rendered = map_.get_root().render()
        self.assertNotIn('<script>ligne</script>', rendered)
        self.assertIn('&lt;script&gt;ligne&lt;/script&gt;', rendered)

    def test_missing_geometry_does_not_create_a_connection_or_legend(self):
        map_ = folium.Map()
        legend = add_route(map_, {'legs': [
            {'mode': 'WALK', 'geometry': []},
            {'mode': 'BUS', 'geometry': [[52, 13]]}]})
        self.assertEqual(legend, '')
        self.assertFalse(any(isinstance(x, folium.PolyLine) for x in map_._children.values()))


if __name__ == '__main__':
    unittest.main()
