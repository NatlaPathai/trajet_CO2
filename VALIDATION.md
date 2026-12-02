# Validation — version terrestre 0.3

Mise à jour : 2 décembre 2026. Vérification sous Windows, Python 3.12,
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

Les ajouts de commentaires pédagogiques dans `ecotrajets.py`, `moteur.py`,
`app.py` et `cartographie.py` ont été vérifiés par comparaison des arbres de
syntaxe Python, hors docstrings : la logique exécutable reste identique.

Les **20 tests** n'appellent pas les API de calcul :

- 8 tests d'adaptateurs : GPX, XML invalide, polylines, fuseaux et attente,
  annulations, catégories carbone et distances inconnues.
- 6 tests moteur : occupation/stationnement, erreur isolée, exports, entrées
  invalides, cohérence des trois exemples et contrôle des seuls appels aux
  trois modes ORS puis aux transports publics.
  La sélection publique est vérifiée avec une proposition reçue en premier qui
  est plus courte en mouvement, mais plus longue une fois l'attente incluse :
  elle doit être écartée au profit du trajet au temps total minimal. Le carbone
  est demandé pour les seuls quatre trajets conservés.
- 4 tests interface : démarrage sans exemple ni appel API, choix des deux points,
  activation du calcul, comparaison avec réponse simulée, clic sur chacun des
  quatre résultats sans recalcul ni modification des points et mode indisponible
  visible mais désactivé. Le trajet transmis au dessin est vérifié à chaque clic.
  L'identité et le script de base du composant restent strictement identiques
  entre démarrage, affichage des quatre modes, recalcul et modification d'un point ;
  seul le groupe de couches change.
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

Panneau comparatif : vérification dans l'application avec des données de test,
aux tailles 1440×1000 et 390×844. Les quatre boutons sont contenus dans le panneau,
superposés à la zone de carte et visibles sans défiler. Le clic met à jour la
sélection ; la liste déroulante des trajets est absente. Le chargement des tuiles
et ressources cartographiques externes n'est pas couvert par cette vérification.

Persistance : un repère posé sur le nœud iframe dans le navigateur reste présent
après sélection des quatre modes, calcul avec réponse simulée et nouvelle sélection,
y compris lorsque l'avertissement des paramètres modifiés disparaît. Le composant
n'est donc pas remonté lors de ces actions. La persistance du nœud et du script
initial est vérifiée sans dépendre du réseau ; le chargement effectif des tuiles
externes n'est pas mesuré. Le script de hauteur est aussi testé après réception
d'un nouvel événement de rendu du composant.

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
