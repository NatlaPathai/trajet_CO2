import copy
import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from moteur import load_demo
from cartographie import add_route

ROOT = Path(__file__).resolve().parents[1]


class InterfaceTests(unittest.TestCase):
    def test_starts_without_examples_or_network_calls(self):
        with patch('moteur.load_demo', side_effect=AssertionError('Exemple chargé')), \
             patch('moteur.compare', side_effect=AssertionError('Calcul non demandé')):
            app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
        self.assertEqual(len(app.exception), 0)
        self.assertIsNone(app.session_state['bundle'])
        self.assertIsNone(app.session_state['points']['depart'])
        self.assertIsNone(app.session_state['points']['arrivee'])
        self.assertFalse(app.selectbox)
        self.assertFalse(app.metric)
        self.assertTrue(next(b for b in app.sidebar.button if b.label == 'Comparer les trajets').disabled)

    def test_choose_points_then_compare_and_select_a_route(self):
        # Les données enregistrées servent seulement de réponse de test ;
        # l'interface ne les charge plus au démarrage.
        result = copy.deepcopy(load_demo(ROOT))
        result['snapshot'] = False
        app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
        for field, label in [('depart', 'Départ'), ('arrivee', 'Arrivée')]:
            point = result['scenario'][field]
            next(r for r in app.sidebar.radio if r.label == 'Point à modifier').set_value(label)
            next(t for t in app.sidebar.text_input if t.label == 'Nom du point').set_value(point['nom'])
            next(n for n in app.sidebar.number_input if n.label == 'Latitude').set_value(point['lat'])
            next(n for n in app.sidebar.number_input if n.label == 'Longitude').set_value(point['lon'])
            next(b for b in app.sidebar.button if b.label == 'Placer ce point').click().run()
            self.assertEqual(len(app.exception), 0)
        button = next(b for b in app.sidebar.button if b.label == 'Comparer les trajets')
        self.assertFalse(button.disabled)
        with patch('moteur.compare', return_value=result) as compare:
            button.click().run()
            self.assertEqual(len(app.exception), 0)
            self.assertFalse(app.selectbox)
            self.assertEqual(len(app.metric), 3)
            for route in result['routes']:
                with patch('cartographie.add_route', wraps=add_route) as draw:
                    app.button(key=f"route_choice_{route['id']}").click().run()
                self.assertEqual(len(app.exception), 0)
                self.assertEqual(app.session_state['selected_route_id'], route['id'])
                self.assertEqual(draw.call_args.args[1]['id'], route['id'])
                self.assertEqual(app.session_state['points']['depart']['nom'], result['scenario']['depart']['nom'])
            self.assertEqual(compare.call_count, 1)
        self.assertEqual(len(app.session_state['bundle']['routes']), 4)

    def test_unavailable_mode_remains_visible_but_disabled(self):
        result = copy.deepcopy(load_demo(ROOT))
        result['routes'] = [r for r in result['routes'] if r['mode'] != 'BIKE']
        app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
        app.session_state['bundle'] = result
        app.session_state['points'] = copy.deepcopy(result['scenario'])
        app.run()
        self.assertEqual(len(app.exception), 0)
        self.assertTrue(app.button(key='route_unavailable_BIKE').disabled)
        self.assertEqual(len([b for b in app.button if (b.key or '').startswith('route_choice_')]), 3)

    def test_map_identity_stays_stable_while_layers_change(self):
        result = copy.deepcopy(load_demo(ROOT))
        with patch('streamlit_folium._component_func', return_value=None) as component:
            app = AppTest.from_file(str(ROOT/'app.py'), default_timeout=30).run()
            app.session_state['bundle'] = result
            app.session_state['points'] = copy.deepcopy(result['scenario'])
            app.run()
            for route in result['routes']:
                app.button(key=f"route_choice_{route['id']}").click().run()
            with patch('moteur.compare', return_value=result):
                next(b for b in app.sidebar.button if b.label == 'Comparer les trajets').click().run()
            # Modifier aussi un point : seul le groupe dynamique doit changer.
            points = copy.deepcopy(app.session_state['points'])
            points['depart']['lat'] += .01
            app.session_state['points'] = points
            app.run()
        self.assertEqual(len(app.exception), 0)
        calls = [call.kwargs for call in component.call_args_list]
        self.assertGreaterEqual(len(calls), 8)
        self.assertEqual(len({call['key'] for call in calls}), 1)
        self.assertEqual(len({call['script'] for call in calls}), 1)
        self.assertGreater(len({call['feature_group'] for call in calls}), 4)
        self.assertNotIn('L.polyline(', calls[0]['script'])
        self.assertTrue(any('L.polyline(' in call['feature_group'] for call in calls))


if __name__ == '__main__':
    unittest.main()
