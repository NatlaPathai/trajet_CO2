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


if __name__ == '__main__':
    unittest.main()
