"""Dessiner chaque tronçon avec le style de son mode, sans modifier les données."""
import html
from pathlib import Path

import folium
from branca.element import MacroElement, Template

from moteur import COLORS, NAMES


def fit_map_to_viewport(map_: folium.Map):
    """Adapter la hauteur du composant à la fenêtre, dès son premier affichage.

    Le petit script reste local et ne demande aucune donnée à un fournisseur.
    Il réagit aussi au redimensionnement et à l'ouverture du panneau latéral.
    """
    script = (Path(__file__).parent/'assets/carte_adaptive.js').read_text(encoding='utf-8')
    adaptive = MacroElement()
    adaptive._name = 'ViewportHeight'
    adaptive._template = Template('{% macro script(this, kwargs) %}\n' + script +
        '\nfitMapToViewport({{this._parent.get_name()}});\n{% endmacro %}')
    adaptive.add_to(map_)


def fit_points_when_changed(group: folium.FeatureGroup, points: list):
    """Recentrer seulement lorsque les points changent, sans recréer la carte.

    Ce script accompagne les couches dynamiques ; il ne fait pas partie du fond
    stable. Changer de mode ou recalculer les mêmes points conserve ainsi la vue.
    """
    if not points:
        return
    bounds = MacroElement()
    bounds._name = 'ChangedPointsBounds'
    bounds.points = points
    bounds._template = Template('''{% macro script(this, kwargs) %}
    (function() {
        const bounds = {{this.points|tojson}};
        const signature = JSON.stringify(bounds);
        if (window.ecoPointsSignature !== signature) {
            window.ecoPointsSignature = signature;
            window.map.fitBounds(bounds, {padding: [45, 45], maxZoom: 13});
        }
    })();
    {% endmacro %}''')
    bounds.add_to(group)


# Palette stable : un même mode garde sa couleur d'un itinéraire à l'autre.
# Les variantes ferroviaires restent distinctes, comme les modes de Transitous.
MODE_COLORS = {
    **COLORS,
    'HIGHSPEED_RAIL': '#b91c1c', 'LONG_DISTANCE': '#7c3aed',
    'NIGHT_RAIL': '#312e81', 'REGIONAL_RAIL': '#2563eb',
    'REGIONAL_FAST_RAIL': '#0891b2', 'SUBURBAN': '#15803d',
    'SUBWAY': '#c026d3', 'TRAM': '#ca8a04', 'BUS': '#e85d04',
    'COACH': '#854d0e',
}
MODE_NAMES = {**NAMES, 'REGIONAL_FAST_RAIL': 'Train régional express'}


def add_route(map_: folium.Map | folium.FeatureGroup, route: dict) -> str:
    """Ajouter les tronçons traçables et retourner leur légende HTML.

    Utiliser le mode de chaque tronçon, pas le mode global TRANSIT. Les parties
    à pied sont en pointillés, y compris les accès et correspondances. Sans
    géométrie, ne pas inventer de liaison ; ne pas l'ajouter non plus à la légende.
    """
    # Consommer le modèle harmonisé, sans rappeler ORS, Transitous ou Impact CO2.
    # Une couleur n'est qu'une présentation du code de mode ; changer de couleur
    # ou de tracé affiché ne modifie ni la distance ni le calcul d'émissions.
    modes = {}
    for leg in route['legs']:
        coords = leg.get('geometry') or []
        if len(coords) < 2:
            continue
        mode = leg['mode']
        color = MODE_COLORS.get(mode, '#475569')
        name = MODE_NAMES.get(mode, mode)
        dashed = mode == 'WALK'
        # Échapper aussi les noms de lignes/arrêts provenant des fournisseurs.
        tooltip = ' · '.join(str(x) for x in
                             (name, leg.get('line'), leg.get('from'), leg.get('to')) if x)
        folium.PolyLine(coords, color=color, weight=5, opacity=.9,
                        dash_array='2 8' if dashed else None,
                        tooltip=html.escape(tooltip)).add_to(map_)
        modes.setdefault(mode, (name, color, dashed))

    if not modes:
        return ''
    items = []
    for name, color, dashed in modes.values():
        border = 'dotted' if dashed else 'solid'
        items.append(
            f'<span style="display:inline-flex;align-items:center;gap:7px">'
            f'<span aria-hidden="true" style="width:28px;border-top:4px {border} {color}"></span>'
            f'{html.escape(name)}</span>')
    return ('<div aria-label="Légende des modes de transport" '
            'style="display:flex;flex-wrap:wrap;gap:8px 18px;margin:8px 0;font-size:.85rem">'
            + ''.join(items) + '</div>')
