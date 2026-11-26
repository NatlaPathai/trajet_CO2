"""Interface locale : saisie, carte, comparaison et export des données.

Lancer avec python -m streamlit run app.py. Ce fichier délègue les calculs et
l'accès aux sources à moteur.py et ecotrajets.py ; il exploite leurs dictionnaires
pour produire les éléments visuels. Voir docs/TRAITEMENT_DONNEES.md.
"""
from __future__ import annotations

import copy
import html
import json
from dataclasses import asdict
from datetime import datetime, timedelta, time
from pathlib import Path
from zoneinfo import ZoneInfo

import folium
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from streamlit_folium import st_folium

from ecotrajets import CARBON_NOTE, SCENARIOS, SourceError, iso_time, load_env, nearest_airports
from moteur import (COLORS, NAMES, Options, compare, csv_export, duration_text,
    geojson_export, load_demo, local_airports, scenario_key, search_places, update_airports)

ROOT = Path(__file__).resolve().parent
BERLIN = ZoneInfo('Europe/Berlin')
st.set_page_config(page_title='EcoTrajets · comparer pour choisir', page_icon='🌍', layout='wide', initial_sidebar_state='expanded')
st.markdown('''<style>
[data-testid="stAppViewContainer"]{background:#f6f8f5}
[data-testid="stSidebar"]{background:#fff;border-right:1px solid #dce5dd}
.block-container{padding-top:4.4rem;padding-bottom:2rem;max-width:1500px}
h1,h2,h3{color:#173f35;letter-spacing:-.025em}
.eyebrow{color:#36745d;font-size:.76rem;font-weight:750;letter-spacing:.17em;margin-bottom:.5rem}
.intro{color:#5b6d62;font-size:1.05rem;max-width:740px}
.routebox{background:white;border:1px solid #dce5dd;border-left:5px solid #00866a;border-radius:12px;padding:14px 18px;margin:8px 0 16px}
.routebox small{color:#69766f}.routebox strong{font-size:1.05rem;color:#173f35}
.metricline{display:flex;justify-content:space-between;gap:8px;margin-top:9px;font-size:1.3rem;font-weight:700;color:#173f35}
.muted{font-size:.82rem;color:#65776c}
[data-testid="stMetric"]{background:#fff;border:1px solid #dce5dd;border-radius:12px;padding:14px}
button[kind="primary"]{border-radius:8px}
div[data-testid="stVerticalBlockBorderWrapper"]{background:#fff;border-radius:12px}
footer{display:none}
@media(max-width:700px){h1{font-size:2rem!important}.block-container{padding:1rem}.metricline{font-size:1.1rem}}
</style>''', unsafe_allow_html=True)


def reset_points(index):
    # Au démarrage ou au choix d'un exemple, lire des fichiers locaux plutôt que
    # consommer des appels API. Le bundle garde le statut d'instantané historique.
    st.session_state.points = copy.deepcopy(SCENARIOS[index])
    st.session_state.bundle = load_demo(ROOT, index)
    st.session_state.map_rev = st.session_state.get('map_rev', 0) + 1
    st.session_state.last_map_click = None


if 'points' not in st.session_state:
    reset_points(0)
if 'airports' not in st.session_state:
    # session_state conserve les données entre interactions d'une même session
    # Streamlit. Ce n'est ni une base partagée ni un enregistrement définitif.
    st.session_state.airports = local_airports(ROOT)


def carbon_text(value):
    if value is None:
        return 'Indisponible'
    if value == 0:
        return '0 kg CO₂e'
    if value < 0.01:
        return '< 0,01 kg CO₂e'
    return f'{value:.2f} kg CO₂e'.replace('.', ',')


def time_text(value):
    return iso_time(value).astimezone(BERLIN).strftime('%d.%m.%Y à %H:%M')


with st.sidebar:
    st.markdown('### 🌍 EcoTrajets')
    st.caption('Comparer les transports en Allemagne')
    example = st.selectbox('Un trajet pour commencer', range(len(SCENARIOS)), format_func=lambda i: SCENARIOS[i]['nom'])
    if st.button('Charger cet exemple', width='stretch'):
        reset_points(example)
        st.rerun()
    st.divider()
    st.subheader('Votre trajet')
    target = st.radio('Un clic sur la carte définit…', ['Le départ', 'L’arrivée'], horizontal=True, key='point_target')
    points = st.session_state.points
    st.markdown(f"**A · Départ**  \n{html.escape(points['depart']['nom'])}")
    st.markdown(f"**B · Arrivée**  \n{html.escape(points['arrivee']['nom'])}")
    if st.button('⇄ Inverser les points', width='stretch'):
        points['depart'], points['arrivee'] = points['arrivee'], points['depart']
        st.session_state.map_rev += 1
        st.rerun()

    with st.expander('Rechercher un lieu ou une adresse'):
        with st.form('rechercher_lieu'):
            query = st.text_input('Lieu en Allemagne', placeholder='Marienplatz, München')
            search_target = st.radio('Utiliser comme', ['Départ', 'Arrivée'], horizontal=True)
            searched = st.form_submit_button('Rechercher')
        if searched:
            # Le géocodage ne part qu'après validation du formulaire. Un candidat
            # choisi devient un point nom/lat/lon pour les futurs calculs de trajet.
            try:
                with st.spinner('Recherche du lieu…'):
                    st.session_state.geo_results = search_places(ROOT, query)
                    st.session_state.geo_target = search_target
                if not st.session_state.geo_results:
                    st.info('Aucun lieu trouvé. Vous pouvez placer le point sur la carte.')
            except (SourceError, ValueError) as exc:
                st.error(str(exc))
        if st.session_state.get('geo_results'):
            choices = st.session_state.geo_results
            location = st.selectbox('Lieu trouvé', range(len(choices)), format_func=lambda i: choices[i]['nom'])
            if st.button('Utiliser ce lieu'):
                field = 'depart' if st.session_state.geo_target == 'Départ' else 'arrivee'
                points[field] = choices[location]
                st.session_state.geo_results = []
                st.session_state.map_rev += 1
                st.rerun()

    with st.expander('Saisir des coordonnées'):
        with st.form('coordinates'):
            field_label = st.radio('Point à modifier', ['Départ', 'Arrivée'], horizontal=True)
            name = st.text_input('Nom du point', value='Point choisi')
            lat = st.number_input('Latitude', min_value=-90.0, max_value=90.0, value=52.52, format='%.6f')
            lon = st.number_input('Longitude', min_value=-180.0, max_value=180.0, value=13.41, format='%.6f')
            coord_submit = st.form_submit_button('Placer ce point')
        if coord_submit:
            points['depart' if field_label == 'Départ' else 'arrivee'] = {'nom': name or 'Point choisi', 'lat': lat, 'lon': lon}
            st.session_state.map_rev += 1
            st.rerun()

    today = datetime.now(BERLIN).date()
    day = st.date_input('Date de départ', value=today+timedelta(days=1), min_value=today, format='DD/MM/YYYY')
    hour = st.time_input('Heure', value=time(9,0), step=900)
    departure = datetime.combine(day, hour, BERLIN).isoformat()
    st.caption('Heure locale allemande · Europe/Berlin')
    occupants = st.slider('Personnes dans la voiture', 1, 5, 1)

    with st.expander('Durées et simulation aérienne'):
        parking = st.number_input('Stationnement à destination (min)', 0, 120, 10, 5)
        include_flight = st.checkbox('Inclure l’avion simulé', value=True)
        airports = st.session_state.airports
        from_candidates = nearest_airports(points['depart'], airports, len(airports))
        to_candidates = nearest_airports(points['arrivee'], airports, len(airports))
        # Un changement des points recalcule les candidats ; les choix ne sont pas réutilisés silencieusement.
        loc_key = str(scenario_key(points))
        origin = st.selectbox('Aéroport de départ', range(len(from_candidates)),
            format_func=lambda i: f"{from_candidates[i]['iata']} · {from_candidates[i]['name']} ({from_candidates[i]['straight_distance_m']/1000:.0f} km à vol d’oiseau)",
            key='airport_a_'+loc_key, disabled=not include_flight)
        dest = st.selectbox('Aéroport d’arrivée', range(len(to_candidates)),
            format_func=lambda i: f"{to_candidates[i]['iata']} · {to_candidates[i]['name']} ({to_candidates[i]['straight_distance_m']/1000:.0f} km à vol d’oiseau)",
            key='airport_b_'+loc_key, disabled=not include_flight)
        preflight = st.number_input('Marge avant le vol (min)', 0, 300, 90, 15)
        exit_minutes = st.number_input('Sortie de l’aéroport (min)', 0, 180, 30, 5)
        speed = st.number_input('Vitesse de vol supposée (km/h)', 100, 1000, 650, 50)
        flight_fixed = st.number_input('Temps de vol supplémentaire (min)', 0, 120, 25, 5)
        st.caption('Hypothèses pédagogiques réglables. Aucun horaire de vol réel. Les transferts sont calculés en voiture.')
    options = Options(occupants, parking, include_flight, preflight, exit_minutes, speed, flight_fixed)
    selected_airports = (from_candidates[origin], to_candidates[dest])
    calculate = st.button('Comparer les trajets', type='primary', width='stretch')
    st.caption('Les recherches partent uniquement après ce clic.')

    with st.expander('Connexions'):
        config = load_env(ROOT / '.env')
        st.caption('HeiGIT : ' + ('clé configurée ✓' if config.get('ORS_API_KEY') else 'clé à renseigner'))
        st.caption('Impact CO₂ : ' + ('clé configurée ✓' if config.get('IMPACT_CO2_API_KEY') else 'accès sans clé pour les essais'))
        with st.form('credentials'):
            contact = st.text_input('Contact Transitous (e-mail ou URL)', value=config.get('APP_CONTACT', ''))
            ors_key = st.text_input('Clé HeiGIT', type='password', help='Laisser vide pour conserver la clé existante.')
            impact_key = st.text_input('Clé Impact CO₂ (facultative)', type='password', help='Laisser vide pour conserver la clé existante.')
            save_keys = st.form_submit_button('Enregistrer localement')
        if save_keys:
            values = {'APP_CONTACT': contact.strip(), 'ORS_API_KEY': ors_key.strip() or config.get('ORS_API_KEY',''),
                      'IMPACT_CO2_API_KEY': impact_key.strip() or config.get('IMPACT_CO2_API_KEY','')}
            if any('\n' in value or '\r' in value for value in values.values()):
                st.error('Une valeur contient un retour à la ligne.')
            else:
                (ROOT/'.env').write_text('\n'.join(f'{k}={v}' for k,v in values.items())+'\n', encoding='utf-8')
                st.success('Configuration enregistrée. Vous pouvez lancer une comparaison.')
        if st.button('Actualiser les aéroports'):
            try:
                # Cette actualisation remplace la liste en mémoire de la session,
                # pas le CSV d'exemple présent dans le dépôt.
                st.session_state.airports = update_airports(ROOT)
                st.success('Référentiel actualisé.')
                st.rerun()
            except (SourceError, ValueError) as exc:
                st.error(str(exc))

st.markdown('<div class="eyebrow">MOBILITÉ & CLIMAT · ALLEMAGNE</div>', unsafe_allow_html=True)
st.title('Votre trajet, son impact.')
st.markdown('<p class="intro">Explorez les possibilités, comparez le temps nécessaire et les émissions estimées pour une personne.</p>', unsafe_allow_html=True)

if calculate:
    # Les calculs d'itinéraires partent seulement sur ce clic. Conserver le bundle
    # permet ensuite de changer l'affichage, le graphique ou l'export sans refaire
    # la recherche. Le géocodage et l'actualisation ont leurs propres boutons.
    with st.status('Comparaison en cours…', expanded=True) as status:
        try:
            result = compare(ROOT, copy.deepcopy(points), departure, options, selected_airports, progress=status.write)
            st.session_state.bundle = result
            status.update(label='Comparaison terminée' if result['routes'] else 'Aucun trajet obtenu',
                          state='complete' if result['routes'] else 'error', expanded=False)
        except (ValueError, SourceError) as exc:
            st.error(str(exc))
            status.update(label='Vérifier les points sélectionnés', state='error', expanded=False)

bundle = st.session_state.bundle
# Toujours afficher les hypothèses de la recherche ayant produit ces résultats,
# pas attribuer rétroactivement de nouveaux réglages à une ancienne comparaison.
routes = bundle['routes']
same_points = scenario_key(points) == scenario_key(bundle['scenario'])
same_options = asdict(options) == bundle['options']
if bundle['snapshot']:
    st.info(f"Exemple enregistré · {bundle['scenario']['depart']['nom']} → {bundle['scenario']['arrivee']['nom']} · départ du {time_text(bundle['requested_departure'])}. Cliquez sur « Comparer les trajets » pour une nouvelle recherche avec vos réglages.", icon='🗂️')
    st.caption('Les tracés des exemples enregistrés sont simplifiés pour alléger le dépôt ; leurs distances, durées et émissions calculées sont conservées. Une nouvelle recherche utilise les tracés du fournisseur.')
    if not same_points:
        st.warning('Les points ont changé. La carte montre votre nouvelle sélection ; les résultats restent ceux de l’exemple jusqu’à la prochaine comparaison.')
elif not same_points or not same_options or departure != bundle['requested_departure']:
    st.warning('Les paramètres ont changé. Les résultats ci-dessous concernent encore la dernière recherche ; cliquez sur « Comparer les trajets » pour les actualiser.')
else:
    st.caption(f"Départ demandé le {time_text(bundle['requested_departure'])} · résultats calculés le {time_text(bundle['created_at'])}")

if bundle['errors']:
    with st.expander(f"{len(bundle['errors'])} information(s) sur les résultats indisponibles", expanded=not bool(routes)):
        for error in bundle['errors']:
            st.warning(f"{NAMES.get(error['mode'],error['mode'])} · {error['stage']} : {error['message']}")

route_by_id = {route['id']: route for route in routes}
if routes:
    default_index = next((i for i,r in enumerate(routes) if r['mode']=='TRANSIT'), 0)
    selected_id = st.selectbox('Trajet affiché sur la carte', list(route_by_id), index=default_index,
        format_func=lambda key: route_by_id[key]['label'], key='route_'+bundle['created_at'])
    selected = route_by_id[selected_id]
else:
    selected = None

map_col, summary_col = st.columns([1.65, 1], gap='large')
with map_col:
    # OpenStreetMap fournit uniquement le fond cartographique (tuiles chargées
    # par le navigateur). Les lignes des trajets viennent des géométries ORS ou
    # Transitous, ou de la liaison théorique entre aéroports pour le vol simulé.
    fig = folium.Map(location=[51.1,10.4], zoom_start=6, tiles=None, control_scale=True)
    folium.TileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',
                     attr='© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>',
                     name='OpenStreetMap', max_zoom=19).add_to(fig)
    for field, letter, color in [('depart','A','#00866a'),('arrivee','B','#173f35')]:
        point = points[field]
        folium.Marker([point['lat'],point['lon']], tooltip=f"{letter} · {html.escape(point['nom'])}",
            icon=folium.DivIcon(html=f'<div style="background:{color};color:white;border:3px solid white;border-radius:50%;width:32px;height:32px;text-align:center;line-height:26px;font:bold 18px/26px sans-serif;box-shadow:0 2px 6px #5556">{letter}</div>', icon_size=(32,32), icon_anchor=(16,16))).add_to(fig)
    if selected and same_points:
        for leg in selected['legs']:
            coords = leg.get('geometry') or []
            if len(coords) >= 2:
                folium.PolyLine(coords, color=COLORS.get(selected['mode'],'#3367aa'),
                    weight=5, opacity=.85, dash_array='8 10' if leg['mode']=='AIRPLANE' else None,
                    tooltip=html.escape(NAMES.get(leg['mode'],leg['mode']))).add_to(fig)
    fit_points = [[points[x]['lat'], points[x]['lon']] for x in ('depart','arrivee')]
    fig.fit_bounds(fit_points, padding=(45,45), max_zoom=13)
    map_data = st_folium(fig, key=f"map_{st.session_state.map_rev}", height=550,
                         use_container_width=True, returned_objects=['last_clicked'])
    if map_data and map_data.get('last_clicked'):
        # Un clic fournit des coordonnées ; il prépare la prochaine demande
        # sans interroger les services de calcul d'itinéraires immédiatement.
        click = map_data['last_clicked']
        signature = (round(click['lat'],6),round(click['lng'],6))
        if signature != st.session_state.get('last_map_click'):
            st.session_state.last_map_click = signature
            field = 'depart' if target=='Le départ' else 'arrivee'
            points[field] = {'nom':f'Point choisi ({signature[0]:.4f}, {signature[1]:.4f})', 'lat':signature[0], 'lon':signature[1]}
            # Nouvelle clé : le prochain rendu ne réutilise pas un clic de l'ancienne carte.
            st.session_state.map_rev += 1
            st.rerun()
    st.caption(f"Cliquez sur la carte pour définir {'le départ A' if target=='Le départ' else 'l’arrivée B'}. Les points peuvent aussi être recherchés dans le panneau de gauche.")

with summary_col:
    st.subheader('Les options en un regard')
    st.caption('Durées totales selon les hypothèses enregistrées · émissions par personne')
    representatives = []
    # Les cartes de synthèse et le graphique gardent une proposition par mode :
    # celle dont le temps total est le plus court parmi les résultats disponibles.
    # Les autres correspondances restent dans le sélecteur et le tableau complet.
    for mode in ('WALK','BIKE','CAR','TRANSIT','AIRPLANE'):
        candidates = [r for r in routes if r['mode']==mode]
        if candidates:
            representatives.append(min(candidates,key=lambda r:r['elapsed_s']))
    for route in representatives:
        value = carbon_text(route.get('carbon_kg'))
        km = 'Distance indisponible' if route.get('distance_m') is None else f"{route['distance_m']/1000:.0f} km"
        label = NAMES[route['mode']] + (' · théorique' if route['simulated'] else '')
        extra = ' · temps en mouvement' if route['mode'] in ('WALK','BIKE') else ''
        st.markdown(f'''<div class="routebox" style="border-left-color:{COLORS[route['mode']]}"><strong>{html.escape(label)}</strong><small> · {km}{extra}</small><div class="metricline"><span>{duration_text(route['elapsed_s'])}</span><span style="font-size:1.05rem">{value}</span></div></div>''', unsafe_allow_html=True)
    if not representatives:
        st.info('Sélectionnez deux points puis lancez une comparaison.')

st.caption('Les émissions affichées utilisent Impact CO₂ sans adaptation géographique à l’Allemagne. La marche peut apparaître à zéro dans ce périmètre de calcul.')

if selected:
    st.divider()
    st.subheader(selected['label'])
    a,b,c = st.columns(3)
    a.metric('Durée totale estimée', duration_text(selected['elapsed_s']))
    b.metric('Émissions par personne', carbon_text(selected.get('carbon_kg')))
    c.metric('Distance estimée', f"{selected['distance_m']/1000:.1f} km" if selected.get('distance_m') is not None else 'Indisponible')
    if selected['simulated']:
        st.warning('Simulation aérienne : ni l’existence de la liaison ni les horaires ne sont vérifiés. Les transferts aéroport sont inclus.')
    detail_tab, chart_tab, data_tab, method_tab = st.tabs(['Étapes du trajet', 'Comparer les émissions', 'Tableau et exports', 'Méthode et sources'])
    with detail_tab:
        if selected.get('initial_wait_s',0):
            st.info(f"Attente avant de partir : {duration_text(selected['initial_wait_s'])}, incluse dans la durée totale.")
        for index,leg in enumerate(selected['legs'],1):
            mode_name = NAMES.get(leg['mode'],leg['mode'])
            label = f"{index:02d} · {mode_name}"
            if leg.get('line'):
                label += f" · {leg['line']}"
            with st.expander(f"{label} — {duration_text(leg['duration_s'])}", expanded=len(selected['legs'])<=2):
                st.write(f"{leg.get('from','')} → {leg.get('to','')}")
                if leg.get('start'):
                    st.caption(f"{time_text(leg['start'])} → {time_text(leg['end'])}")
                st.write(carbon_text(leg.get('carbon_kg'))+' par personne')
                if leg.get('distance_method')=='approximation_depuis_trace':
                    st.caption('Distance approximée à partir du tracé fourni.')
        if selected.get('transfer_wait_s',0):
            st.caption(f"Attentes de correspondance : {duration_text(selected['transfer_wait_s'])}, déjà incluses dans la durée totale.")
        for note in selected['notes']:
            st.caption('• '+note)
    with chart_tab:
        chart_routes = sorted([r for r in representatives if r.get('carbon_kg') is not None], key=lambda r:r['carbon_kg'])
        if chart_routes:
            chart = go.Figure(go.Bar(x=[r['carbon_kg'] for r in chart_routes],
                y=[NAMES[r['mode']] for r in chart_routes], orientation='h',
                marker_color=[COLORS[r['mode']] for r in chart_routes],
                text=[f"{r['carbon_kg']:.2f} kg" for r in chart_routes], textposition='outside',
                customdata=[duration_text(r['elapsed_s']) for r in chart_routes],
                hovertemplate='%{y}<br>%{x:.2f} kg CO₂e par personne<br>Durée : %{customdata}<extra></extra>'))
            chart.update_layout(height=330, margin=dict(l=5,r=75,t=15,b=25), paper_bgcolor='rgba(0,0,0,0)',
                plot_bgcolor='rgba(0,0,0,0)', xaxis_title='kg CO₂e par personne', yaxis=dict(autorange='reversed'),
                font=dict(family='Arial',color='#173f35'), showlegend=False)
            st.plotly_chart(chart, width='stretch', config={'displayModeBar':False})
            st.caption('Pour les transports publics, la proposition la plus rapide est représentée. L’avion, s’il apparaît, est simulé. Les valeurs indisponibles sont exclues du graphique.')
    with data_tab:
        # Trois sorties complémentaires : CSV de synthèse, JSON du bundle complet
        # (dont les tronçons et hypothèses), GeoJSON du seul trajet sélectionné.
        rows = [{'Trajet':r['label'], 'Durée totale':duration_text(r['elapsed_s']),
                 'Distance (km)':round(r['distance_m']/1000,1) if r['distance_m'] is not None else None,
                 'kg CO₂e / personne':round(r['carbon_kg'],3) if r.get('carbon_kg') is not None else None,
                 'Simulation':r['simulated']} for r in routes]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
        e1,e2,e3 = st.columns(3)
        e1.download_button('Exporter le tableau CSV', csv_export(bundle).encode('utf-8'), 'ecotrajets-comparaison.csv', 'text/csv', width='stretch')
        e2.download_button('Exporter les trajets JSON', json.dumps(bundle,ensure_ascii=False,indent=2), 'ecotrajets-trajets.json', 'application/json', width='stretch')
        e3.download_button('Exporter ce tracé GeoJSON', json.dumps(geojson_export(selected),ensure_ascii=False), 'ecotrajets-trace.geojson', 'application/geo+json', width='stretch')
    with method_tab:
        st.markdown('''**Un même point de départ, une même destination.** Les routes sont calculées par openrouteservice ; les transports publics par Transitous. Les géométries ferroviaires servent à estimer les distances lorsqu’elles ne sont pas fournies directement.

**Carbone.** Les émissions proviennent d’Impact CO₂ / ADEME et sont exprimées en kg CO₂e par personne. Les catégories françaises sont utilisées par analogie : ICE → TGV, trains régionaux → TER, S-Bahn → RER/Transilien. Aucune conversion allemande n’est appliquée. La construction des véhicules et les effets non-CO₂ de l’avion sont inclus selon les données du service.

**Temps.** Transports publics : marche, attentes et correspondances incluses. Voiture : marge de stationnement réglable, trafic en temps réel exclu. Marche et vélo : temps de déplacement continu, sans pauses ni nuitées. Avion : durée théorique et marges réglables, sans horaire commercial. Les émissions des marges de stationnement et d’attente sont hors périmètre.

**Aéroports.** Les candidats proviennent d’OurAirports ; leur classement à vol d’oiseau ne garantit pas une desserte ni une liaison entre deux aéroports. Les accès sont calculés en voiture avec l’occupation choisie, sans retours à vide.

**Données absentes.** Une distance ou une catégorie inconnue reste indisponible ; elle n’est pas remplacée par zéro.

[openrouteservice / HeiGIT](https://openrouteservice.org/) · [Transitous et licences de ses sources](https://transitous.org/sources/) · [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright) · [Impact CO₂ / ADEME](https://impactco2.fr/) · [OurAirports](https://ourairports.com/data/)

Code de l’application sous licence MIT. Les données conservent leurs propres conditions. L’utilisation régulière de Transitous nécessite la publication du code sous licence libre.''')
        st.json(bundle['options'], expanded=False)

st.divider()
st.caption('EcoTrajets · Projet scolaire IOD · Comparer l’impact climatique estimé des déplacements')
