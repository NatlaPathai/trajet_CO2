# Validation — application 0.2

Date : 19 novembre 2026. Environnement de vérification : Windows, Python 3.12,
Streamlit 1.67.0, Folium 1.0.0, streamlit-folium 0.27.4, Plotly 7.1.0.

## Essai réel du moteur

Recherche : Alexanderplatz (Berlin) → Rathaus Hamburg, départ demandé le
20 novembre 2026 à 09:00 Europe/Berlin. Clé HeiGIT personnelle fournie localement,
contact Transitous configuré, accès Impact CO₂ sans clé.

| Mode | Résultat | Durée totale avec les hypothèses initiales | kg CO₂e/personne |
|---|---|---:|---:|
| Marche | Tracé GPX réel obtenu | 58 h 35 | 0 |
| Vélo | Tracé GPX réel obtenu | 19 h 38 | 0,06 |
| Voiture | Tracé GPX réel + 10 min de stationnement | 2 h 54 | 41,05 |
| Transports publics | 3 propositions, première ci-dessous | 2 h 38 | 0,98 |
| Avion simulé BER–HAM | Accès routiers réels + vol théorique et marges | 3 h 55 | 66,82 |

Résultat : sept propositions pour cinq modes, sans erreur de fournisseur lors
de cet essai. Les données enregistrées sont fournies dans `exemples/`.
Les deux autres exemples de transports terrestres proviennent du bilan validé du jalon 1.

Ces chiffres ne valident pas la précision des facteurs français pour l’Allemagne
ni l’existence d’un vol commercial BER–HAM. Ils valident l’intégration technique
et l’application des hypothèses décrites dans le README.

## Tests automatisés

- 10 tests des adaptateurs : les 9 du jalon 1 et la gestion d’un document XML invalide.
- 8 tests du moteur : occupation, stationnement, simulation avec transferts,
  émissions incomplètes, aéroports distincts, rejet d’un accès aéroport éloigné,
  conservation des résultats après échec d’un fournisseur, exports et entrées invalides.
- 2 tests Streamlit : démarrage sur démonstration et changement d’exemple enregistré.

Les 20 tests ne demandent aucune connexion aux API de calcul.

## Vérification dans un navigateur

Application exécutée sur un serveur local, vérifiée dans Microsoft Edge en mode
automatisé à usage de test :

- démarrage et fond de carte effectivement affichés ;
- sélection du trajet aérien et affichage de son statut théorique ;
- détail des étapes et graphique comparatif ;
- téléchargement JSON relu : sept trajets, pas de configuration personnelle ;
- clic sur la carte modifiant le point en attente, sans calcul automatique ;
- rechargement d’un exemple ;
- clic sur « Comparer les trajets » et exécution réelle jusqu’au résultat ;
- absence d’exception applicative et d’erreur JavaScript observée pendant ce scénario ;
- vues ordinateur et mobile : carte visible, pas de débordement horizontal mobile.

## Points restant à valider avec vous

- Installation des bibliothèques et lancement sur votre propre installation Python.
- Lisibilité et ergonomie sur votre écran habituel.
- Quelques trajets nouveaux hors des scénarios fournis, selon votre démonstration prévue.
- Choix final des hypothèses pédagogiques. Le code est publié sous licence MIT
  sur https://github.com/NatlaPathai/trajet_CO2.

Le système est une première application fonctionnelle ; il n’a pas fait l’objet
d’un audit de charge, de sécurité d’un service public ou de précision carbone.
