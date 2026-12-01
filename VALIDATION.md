# Validation — version terrestre 0.3

Mise à jour : 1er décembre 2026. Vérification sous Windows, Python 3.12,
Streamlit 1.67.0, Folium 1.0.0, streamlit-folium 0.27.4 et Plotly 7.1.0.

## Périmètre et exemples

Quatre modes : marche, vélo, voiture, transports publics. Les fichiers
historiques conservent plusieurs propositions publiques. Leur chargement
de test ne retient désormais que quatre résultats : trois modes individuels et
le trajet public dont la durée totale porte à porte est la plus courte.

Les instantanés proviennent des essais au départ du 20 novembre 2026 à 09:00
Europe/Berlin. Ils sont explicitement historiques ; leurs valeurs terrestres
ont été conservées lors de la réduction du périmètre.

## Tests automatisés

Les **18 tests** n'appellent pas les API de calcul :

- 8 tests d'adaptateurs : GPX, XML invalide, polylines, fuseaux et attente,
  annulations, catégories carbone et distances inconnues.
- 6 tests moteur : occupation/stationnement, erreur isolée, exports, entrées
  invalides, cohérence des trois exemples et contrôle des seuls appels aux
  trois modes ORS puis aux transports publics.
  La sélection publique est vérifiée avec une proposition reçue en premier qui
  est plus courte en mouvement, mais plus longue une fois l'attente incluse :
  elle doit être écartée au profit du trajet au temps total minimal. Le carbone
  est demandé pour les seuls quatre trajets conservés.
- 2 tests interface : démarrage sans exemple ni appel API, choix des deux points,
  activation du calcul, comparaison avec réponse simulée et sélection d'un trajet.
- 2 tests cartographiques : couleurs distinctes pour les modes d'un trajet,
  pointillés piétons, légende sans doublons, échappement des textes et absence
  de liaison inventée lorsqu'une géométrie manque.

Les tests des fonctions retirées ne sont plus conservés ; le nombre diffère
de l'ancienne version. Les fonctionnalités restantes restent couvertes.

Hauteur adaptative : le script local a été exécuté dans un navigateur avec un
cadre de composant simulé, sans réseau. Aux tailles 1440×1000, 1440×720 et
390×844, les hauteurs de la carte et de son cadre sont identiques et leur bas
s'aligne sur celui de la fenêtre. Un redimensionnement après défilement conserve
la bonne hauteur. Cette vérification porte sur la mise en page, sans appel aux API.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Le GPX de `tests/fixtures` est synthétique. Les données réelles historiques
se trouvent dans `exemples/`.

## Limites

Facteurs français sans correction allemande ; distances ferroviaires parfois
approximées ; marche/vélo sans pauses ; route sans trafic temps réel ; marge
de stationnement choisie par l'utilisateur. Prototype sans certification carbone
ni audit de charge d'un service public.
