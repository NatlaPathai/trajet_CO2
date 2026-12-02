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
from folium.plugins import Fullscreen
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from streamlit_folium import st_folium

from cartographie import add_route, fit_map_to_viewport, fit_points_when_changed
from ecotrajets import CARBON_NOTE, SourceError, iso_time, load_env
from moteur import (COLORS, NAMES, Options, compare, csv_export, duration_text,
    geojson_export, keep_fastest_transit, scenario_key, search_places)

ROOT = Path(__file__).resolve().parent
LOGO = ROOT / 'assets/logo.png'
BERLIN = ZoneInfo('Europe/Berlin')
st.set_page_config(page_title='EcoTrajets · comparer pour choisir', page_icon=str(LOGO), layout='wide', initial_sidebar_state='expanded')
st.markdown('''<style>
[data-testid="stAppViewContainer"]{background:#f6f8f5}
[data-testid="stSidebar"]{background:#fff;border-right:1px solid #dce5dd}
.st-key-brand_logo img{width:100%!important;height:200px!important;object-fit:cover;object-position:center}
.block-container{padding:3.5rem 1rem 1rem;max-width:none}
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

.st-key-route_map{position:relative;min-height:calc(100dvh - 4.5rem)}
.st-key-route_results{position:absolute;top:1rem;right:1rem;width:300px!important;max-width:calc(100% - 4.5rem);z-index:1000;background:#fffffff5;border:1px solid #dce5dd;border-radius:14px;padding:14px;box-shadow:0 4px 22px #173f3526;max-height:calc(100% - 6rem);overflow:auto}
.st-key-route_results [data-testid="stVerticalBlock"]{gap:.5rem}
.st-key-route_results button{min-height:62px;justify-content:flex-start;text-align:left;padding:8px 12px}
.st-key-route_results button p{font-size:.88rem;line-height:1.4;text-align:left}
.st-key-route_results [data-testid="stCaptionContainer"] p{font-size:.78rem;margin:0}
@media(max-width:700px){.st-key-route_results{top:.5rem;right:.5rem;width:270px!important;padding:10px}.st-key-route_results button{min-height:54px;padding:6px 10px}}
</style>''', unsafe_allow_html=True)


# Démarrer sans lieu imposé et sans charger de résultats enregistrés.
# Une version d'interface distincte évite de conserver un ancien exemple en session.
if st.session_state.get('interface_version') != 'map-first-1':
    st.session_state.points = {'nom': 'Trajet choisi', 'depart': None, 'arrivee': None}
    st.session_state.bundle = None
    st.session_state.last_map_click = None
    st.session_state.interface_version = 'map-first-1'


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
    # Cadrer les marges transparentes par la mise en page, sans modifier le PNG.
    with st.container(key='brand_logo'):
        st.image(str(LOGO), width='stretch')
    st.caption('Comparer les transports en Allemagne')
    st.subheader('Votre trajet')
    target = st.radio('Un clic sur la carte définit…', ['Le départ', 'L’arrivée'], horizontal=True, key='point_target')
    points = st.session_state.points
    st.markdown(f"**A · Départ**  \n{html.escape(points['depart']['nom']) if points['depart'] else 'À choisir'}")
    st.markdown(f"**B · Arrivée**  \n{html.escape(points['arrivee']['nom']) if points['arrivee'] else 'À choisir'}")
    if st.button('⇄ Inverser les points', width='stretch', disabled=not all(points[x] for x in ('depart','arrivee'))):
        points['depart'], points['arrivee'] = points['arrivee'], points['depart']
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
            st.rerun()

    today = datetime.now(BERLIN).date()
    day = st.date_input('Date de départ', value=today+timedelta(days=1), min_value=today, format='DD/MM/YYYY')
    hour = st.time_input('Heure', value=time(9,0), step=900)
    departure = datetime.combine(day, hour, BERLIN).isoformat()
    st.caption('Heure locale allemande · Europe/Berlin')
    occupants = st.slider('Personnes dans la voiture', 1, 5, 1)

    with st.expander('Options de la voiture'):
        parking = st.number_input('Stationnement à destination (min)', 0, 120, 10, 5)
    options = Options(occupants=occupants, parking_min=parking)
    points_ready = all(points[x] for x in ('depart', 'arrivee'))
    calculate = st.button('Comparer les trajets', type='primary', width='stretch', disabled=not points_ready)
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

    # Emplacement fixe dans le panneau latéral : le suivi du calcul ne déplace
    # pas le composant de carte dans l'arbre d'interface.
    progress_area = st.empty()

if calculate:
    # Les calculs d'itinéraires partent seulement sur ce clic. Conserver le bundle
    # permet ensuite de changer l'affichage, le graphique ou l'export sans refaire
    # la recherche. Le géocodage a son propre bouton.
    with progress_area.status('Comparaison en cours…', expanded=True) as status:
        try:
            # Les points sont copiés pour figer la demande : déplacer ensuite un
            # marqueur ne doit pas modifier les coordonnées des résultats stockés.
            result = compare(ROOT, copy.deepcopy(points), departure, options, progress=status.write)
            st.session_state.bundle = result
            st.session_state.selected_route_id = None
            status.update(label='Comparaison terminée' if result['routes'] else 'Aucun trajet obtenu',
                          state='complete' if result['routes'] else 'error', expanded=False)
        except (ValueError, SourceError) as exc:
            st.error(str(exc))
            status.update(label='Vérifier les points sélectionnés', state='error', expanded=False)

bundle = st.session_state.bundle
# Appliquer aussi la règle aux résultats déjà présents dans une session ouverte
# avant la mise à jour ; carte, détails et exports partagent le même résultat.
if bundle:
    bundle['routes'] = keep_fastest_transit(bundle['routes'])
# Toujours afficher les hypothèses de la recherche ayant produit ces résultats,
# pas attribuer rétroactivement de nouveaux réglages à une ancienne comparaison.
routes = bundle['routes'] if bundle else []
# Comparer la demande courante à celle du bundle évite d'attribuer un ancien
# résultat à de nouveaux réglages. En cas de points modifiés, le vieux tracé
# n'est plus dessiné, mais les résultats restent consultables avec avertissement.
same_points = bool(bundle and points_ready and scenario_key(points) == scenario_key(bundle['scenario']))
# Garder cet emplacement même lorsqu'il n'y a aucun avertissement.
with st.container(key='route_notices'):
    if bundle:
        same_options = asdict(options) == bundle['options']
        if not same_points or not same_options or departure != bundle['requested_departure']:
            st.warning('Les paramètres ont changé. Les résultats concernent encore la dernière recherche ; cliquez sur « Comparer les trajets » pour les actualiser.')
        if bundle['errors']:
            with st.expander(f"{len(bundle['errors'])} information(s) sur les résultats indisponibles", expanded=not bool(routes)):
                for error in bundle['errors']:
                    st.warning(f"{NAMES.get(error['mode'],error['mode'])} · {error['stage']} : {error['message']}")

route_by_id = {route['id']: route for route in routes}
# Les boutons du panneau utilisent les résultats existants : changer de tracé
# ne recalcule aucun itinéraire et ne modifie pas les points choisis.
if st.session_state.get('selected_route_id') not in route_by_id:
    st.session_state.selected_route_id = next(
        (r['id'] for r in routes if r['mode'] == 'TRANSIT'),
        routes[0]['id'] if routes else None)
selected = route_by_id.get(st.session_state.selected_route_id)
representatives = [next((r for r in routes if r['mode'] == mode), None)
                   for mode in ('WALK', 'BIKE', 'CAR', 'TRANSIT')]
representatives = [r for r in representatives if r is not None]


def select_route(route_id):
    # Callback exécuté avant le nouveau rendu : le tracé change dès le clic.
    st.session_state.selected_route_id = route_id


# Le panneau de boutons est superposé au composant de carte, sans défilement.
with st.container(key='route_map'):
    # OpenStreetMap fournit uniquement le fond cartographique (tuiles chargées
    # par le navigateur). Les lignes des trajets viennent des géométries ORS ou
    # Transitous. Le fond de carte ne calcule aucun itinéraire.
    fig = folium.Map(location=[51.1,10.4], zoom_start=6, tiles=None, control_scale=True)
    folium.TileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',
                     attr='© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>',
                     name='OpenStreetMap', max_zoom=19).add_to(fig)
    Fullscreen(position='topleft', title='Afficher en plein écran',
               title_cancel='Quitter le plein écran').add_to(fig)
    fit_map_to_viewport(fig)
    # Garder le fond et son script constants. Les éléments variables sont transmis
    # séparément : streamlit-folium remplace cette couche sur la carte existante.
    layers = folium.FeatureGroup(name='Trajet et points')
    legend = ''
    for field, letter, color in [('depart','A','#00866a'),('arrivee','B','#173f35')]:
        point = points[field]
        if point is None:
            continue
        folium.Marker([point['lat'],point['lon']], tooltip=f"{letter} · {html.escape(point['nom'])}",
            icon=folium.DivIcon(html=f'<div style="background:{color};color:white;border:3px solid white;border-radius:50%;width:32px;height:32px;text-align:center;line-height:26px;font:bold 18px/26px sans-serif;box-shadow:0 2px 6px #5556">{letter}</div>', icon_size=(32,32), icon_anchor=(16,16))).add_to(layers)
    if selected and same_points:
        # Chaque tronçon porte son mode : couleur dédiée, marche en pointillés.
        legend = add_route(layers, selected)
    fit_points = [[points[x]['lat'], points[x]['lon']] for x in ('depart','arrivee') if points[x]]
    fit_points_when_changed(layers, fit_points)
    # Hauteur de secours avant le rendu ; le script la remplace automatiquement
    # par la hauteur disponible de la fenêtre et recalcule au redimensionnement.
    # Échange Python -> navigateur : Folium sérialise les points et lignes pour
    # Leaflet. Seules les couches changent ; les données métier restent dans le
    # bundle. Le retour navigateur ne demande ici que les coordonnées d'un clic.
    map_data = st_folium(fig, key='ecotrajets_map', height=600,
                         feature_group_to_add=layers,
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
            # La signature empêche de traiter à nouveau le dernier clic lors
            # d'un changement de trajet ; le composant conserve sa clé.
            st.rerun()
    if bundle:
        with st.container(key='route_results'):
            st.markdown('**Comparer les trajets**')
            st.caption('Durée totale · kg CO₂e par personne')
            for mode in ('WALK', 'BIKE', 'CAR', 'TRANSIT'):
                route = next((r for r in representatives if r['mode'] == mode), None)
                if route is None:
                    st.button(f"{NAMES[mode]} · Indisponible", disabled=True,
                              key=f'route_unavailable_{mode}', width='stretch')
                    continue
                # Conversion pour lecture uniquement : les valeurs en mètres,
                # secondes et kg restent intactes dans le bundle et le JSON.
                distance = (f"{route['distance_m']/1000:.0f} km"
                            if route.get('distance_m') is not None else 'Distance indisponible')
                active = route['id'] == st.session_state.selected_route_id
                label = (f"{'✓ ' if active else ''}**{NAMES[mode]}** · {distance}  \n"
                         f"{duration_text(route['elapsed_s'])} · {carbon_text(route.get('carbon_kg'))}")
                st.button(label, key=f"route_choice_{route['id']}", width='stretch',
                          type='primary' if active else 'secondary',
                          on_click=select_route, args=(route['id'],))
    if legend:
        st.markdown(legend, unsafe_allow_html=True)
    st.caption(f"Cliquez sur la carte pour définir {'le départ A' if target=='Le départ' else 'l’arrivée B'}. Les points peuvent aussi être recherchés dans le panneau de gauche.")

st.caption('Les émissions affichées utilisent Impact CO₂ sans adaptation géographique à l’Allemagne. La marche peut apparaître à zéro dans ce périmètre de calcul.')

if selected:
    st.divider()
    st.subheader(selected['label'])
    a,b,c = st.columns(3)
    a.metric('Durée totale estimée', duration_text(selected['elapsed_s']))
    b.metric('Émissions par personne', carbon_text(selected.get('carbon_kg')))
    c.metric('Distance estimée', f"{selected['distance_m']/1000:.1f} km" if selected.get('distance_m') is not None else 'Indisponible')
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
            st.caption('Transports publics : seul le trajet le plus rapide porte à porte est conservé, attentes comprises. Les valeurs indisponibles sont exclues du graphique.')
    with data_tab:
        # Trois sorties complémentaires : CSV de synthèse, JSON du bundle complet
        # (dont les tronçons et hypothèses), GeoJSON du seul trajet sélectionné.
        rows = [{'Trajet':r['label'], 'Durée totale':duration_text(r['elapsed_s']),
                 'Distance (km)':round(r['distance_m']/1000,1) if r['distance_m'] is not None else None,
                 'kg CO₂e / personne':round(r['carbon_kg'],3) if r.get('carbon_kg') is not None else None} for r in routes]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
        e1,e2,e3 = st.columns(3)
        e1.download_button('Exporter le tableau CSV', csv_export(bundle).encode('utf-8'), 'ecotrajets-comparaison.csv', 'text/csv', width='stretch')
        e2.download_button('Exporter les trajets JSON', json.dumps(bundle,ensure_ascii=False,indent=2), 'ecotrajets-trajets.json', 'application/json', width='stretch')
        e3.download_button('Exporter ce tracé GeoJSON', json.dumps(geojson_export(selected),ensure_ascii=False), 'ecotrajets-trace.geojson', 'application/geo+json', width='stretch')
    with method_tab:
        st.markdown('''**Un même point de départ, une même destination.** Les routes sont calculées par openrouteservice ; les transports publics par Transitous. Les géométries ferroviaires servent à estimer les distances lorsqu’elles ne sont pas fournies directement.

**Carbone.** Les émissions proviennent d’Impact CO₂ / ADEME et sont exprimées en kg CO₂e par personne. Les catégories françaises sont utilisées par analogie : ICE → TGV, trains régionaux → TER, S-Bahn → RER/Transilien. Aucune conversion allemande n’est appliquée. La construction des véhicules est incluse selon les données du service.

**Temps.** Transports publics : marche, attentes et correspondances incluses. Voiture : marge de stationnement réglable, trafic en temps réel exclu. Marche et vélo : temps de déplacement continu, sans pauses ni nuitées. Les émissions des marges de stationnement et d’attente sont hors périmètre.

**Données absentes.** Une distance ou une catégorie inconnue reste indisponible ; elle n’est pas remplacée par zéro.

[openrouteservice / HeiGIT](https://openrouteservice.org/) · [Transitous et licences de ses sources](https://transitous.org/sources/) · [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright) · [Impact CO₂ / ADEME](https://impactco2.fr/)

Code de l’application sous licence MIT. Les données conservent leurs propres conditions. L’utilisation régulière de Transitous nécessite la publication du code sous licence libre.''')
        st.json(bundle['options'], expanded=False)

st.divider()
st.caption('EcoTrajets · Projet scolaire IOD · Comparer l’impact climatique estimé des déplacements')
