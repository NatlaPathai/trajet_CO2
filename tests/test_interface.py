import unittest
from pathlib import Path
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]


class InterfaceTests(unittest.TestCase):
    def test_demonstration_starts_without_network_calls(self):
        app = AppTest.from_file(str(ROOT/'app.py'),default_timeout=30).run()
        self.assertEqual(len(app.exception),0)
        self.assertEqual(app.title[0].value,'Votre trajet, son impact.')
        self.assertEqual(len(app.metric),3)
        self.assertEqual({r['mode'] for r in app.session_state['bundle']['routes']},{'WALK','BIKE','CAR','TRANSIT'})
        self.assertEqual(len(app.session_state['bundle']['routes']),6)
        self.assertEqual({x.label for x in app.sidebar.number_input},{'Latitude','Longitude','Stationnement à destination (min)'})

    def test_switch_recorded_example(self):
        app = AppTest.from_file(str(ROOT/'app.py'),default_timeout=30).run()
        app.sidebar.selectbox[0].set_value(1)
        next(b for b in app.sidebar.button if b.label=='Charger cet exemple').click().run()
        self.assertEqual(len(app.exception),0)
        self.assertEqual(app.session_state['bundle']['scenario']['arrivee']['nom'],'Marienplatz')
        self.assertTrue(app.session_state['bundle']['snapshot'])


if __name__=='__main__':
    unittest.main()
