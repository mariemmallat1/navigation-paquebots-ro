# Aide à la décision pour la navigation de paquebots
### Graphe de connaissances Neo4j + recherche opérationnelle multi-objectif + tableau de bord
## 🌐 Tableau de bord en ligne

**👉 [Ouvrir le tableau de bord interactif](https://mariemmallat1.github.io/navigation-paquebots-ro/)**

Aucune installation nécessaire : le tableau de bord s'ouvre directement dans le navigateur, sur ordinateur comme sur téléphone. Choisissez le navire, la croisière, la météo et la stratégie, puis observez la route optimisée, les indicateurs, les alertes et le front de Pareto.

[![Aperçu : plan Équilibré par mistral](results/figures/2b_carte_mistral_equilibre.png)](https://mariemmallat1.github.io/navigation-paquebots-ro/)

---

Ce projet couple un **graphe de connaissances** (navires, ports, couloirs de navigation, zones météo, zones et textes réglementaires, croisières) à un **modèle d'optimisation MILP multi-objectif**. Pour chaque étape (leg) d'une croisière, le modèle choisit la route et la vitesse en arbitrant entre coût (carburant + EU ETS), émissions, confort des passagers, risque et ponctualité. Un **tableau de bord Streamlit** expose les résultats.

> **Vérification :** `python scripts/run_pipeline.py` exécute les 5 étapes et écrit `results/verification_report.md` (**16/16 contrôles réussis**). `pytest` lance **60 tests**, plus 3 tests de parité Neo4j qui ne tournent que si une base est joignable.

---

## Sommaire
0. [Architecture et démarrage rapide](#0-architecture-et-démarrage-rapide)
1. [Étape 1 – Données et graphe de connaissances](#étape-1--données-et-graphe-de-connaissances)
2. [Étape 2 – Requêtes Cypher et conformité réglementaire](#étape-2--requêtes-cypher-et-conformité-réglementaire)
3. [Étape 3 – Modèle physique et MILP mono-objectif](#étape-3--modèle-physique-et-milp-mono-objectif)
4. [Étape 4 – Optimisation multi-objectif et front de Pareto](#étape-4--optimisation-multi-objectif-et-front-de-pareto)
5. [Étape 5 – Tableau de bord et scénarios](#étape-5--tableau-de-bord-et-scénarios)
6. [Limites et pistes d'amélioration](#6-limites-et-pistes-damélioration)

---

## 0. Architecture et démarrage rapide

```
data/raw  ──(dataset.py)──►  data/processed (CSV nœuds/relations)
                                   │                    │
                         LOAD CSV (Neo4j)        InMemoryRepository (NetworkX)
                                   └──────► Repository (même interface) ◄──────┘
                                                  │  requêtes métier (Q1–Q10)
              routing.py (NetworkX : k plus courts chemins + chemin optimal météo)
                                                  │  routes candidates par leg
              physics.py + compliance.py  ──►  colonnes (route, vitesse) faisables
                                                  │
              optimizer.py (MILP HiGHS / CP-SAT) ◄─ pareto.py (gains, ε-contrainte, somme pondérée)
                                                  │
              service.py  ──►  app/streamlit_app.py (dashboard)  ──►  Scenario réécrit dans le graphe
```

| Dossier / fichier | Rôle |
|---|---|
| `data/raw/` | Données sources : navires, ports, waypoints, couloirs, zones (JSON), croisières, hypothèses économiques |
| `neo4j/01..04_*.cypher` | Contraintes, chargement, relations dérivées, requêtes métier |
| `src/maritime/` | `geo`, `dataset`, `repository`, `routing`, `physics`, `compliance`, `optimizer`, `pareto`, `verification`, `service`, `reporting` |
| `app/streamlit_app.py` | Tableau de bord |
| `scripts/run_pipeline.py` | Exécution complète + rapport de vérification |
| `scripts/load_neo4j.py` | Chargement d'une base Neo4j réelle |
| `tests/` | Tests unitaires et d'intégration, étape par étape |
| `results/` | Rapport, JSON des scénarios, figures |

```bash
pip install -r requirements.txt
python scripts/run_pipeline.py          # étapes 1→5 + rapport (≈ 15 s)
pytest -q                               # 60 tests
streamlit run app/streamlit_app.py      # dashboard (graphe en mémoire)

# Avec une vraie base Neo4j :
docker compose up -d
NEO4J_PASSWORD=maritime2026 python scripts/load_neo4j.py
MARITIME_BACKEND=neo4j NEO4J_PASSWORD=maritime2026 streamlit run app/streamlit_app.py
NEO4J_URI=bolt://localhost:7687 NEO4J_PASSWORD=maritime2026 pytest tests/test_neo4j_parity.py
```

---

## Étape 1 – Données et graphe de connaissances

### 1.1 Objectif
Représenter **explicitement** tout ce qui conditionne une décision de navigation, de façon à pouvoir l'interroger (« quelles règles s'appliquent à ce navire sur cette route ? ») et à en extraire les paramètres des modèles d'optimisation.

### 1.2 Modèle de graphe

| Nœud | Propriétés principales | Pourquoi |
|---|---|---|
| `Ship` | longueur, largeur, tirant d'eau, GT, pax, `v_ref`, `P_prop_ref`, `P_prop_max`, `P_hotel`, SFOC, carburant, scrubber, `hs_limit` | Fiche technique et **paramètres du modèle de performance** |
| `Port` + `NavPoint` | lat/lon, tirant d'eau max, longueur max, quai / mouillage, branchement électrique, UE | Compatibilité, ETS, consommation à quai |
| `Waypoint` + `NavPoint` | lat/lon | Sommets du **graphe de navigation** |
| `WeatherZone` | polygone, priorité | Partition de la mer en zones homogènes |
| `Forecast` | scénario, Hs (m), vent (nd) | **Météo séparée de la zone** : plusieurs scénarios (ou plus tard plusieurs échéances) par zone |
| `RegZone` | polygone, type (ECA, PSSA, STRAIT) | Espace où une règle s'applique |
| `Regulation` | type, seuil soufre, vitesse recommandée, couverture ETS, GT minimale, obligatoire, source | **La règle elle-même**, distincte de son espace d'application |
| `Route` | croisière (itinéraire commercial) | |
| `Leg` | ordre, fenêtre d'arrivée [ouverture, fermeture], durée d'escale | Données horaires du MILP |
| `RouteOption` | chemin, distance, scénario | Route candidate générée (étape 3) |
| `Scenario` | KPI d'une solution | Traçabilité des décisions |

| Relation | Sens |
|---|---|
| `(Route)-[:HAS_LEG {order}]->(Leg)` | composition de la croisière |
| `(Leg)-[:DEPARTS_FROM]->(Port)`, `(Leg)-[:ARRIVES_AT]->(Port)` | extrémités d'un leg |
| `(NavPoint)-[:SEA_LANE {distance_nm}]->(NavPoint)` | couloir navigable (non orienté en pratique) |
| `(WeatherZone)-[:HAS_FORECAST]->(Forecast)` | état de mer par scénario |
| `(Regulation)-[:APPLIES_TO]->(RegZone)` | portée géographique d'une règle |
| `(Port)-[:LOCATED_IN]->(RegZone)` | calculé géométriquement |
| `(Ship)-[:SUBJECT_TO]->(Regulation)` | **dérivée** : GT ≥ seuil d'application |
| `(Ship)-[:CAN_CALL]->(Port)` | **dérivée** : tirant d'eau × 1,10 ≤ max et longueur ≤ max |
| `(Leg)-[:HAS_OPTION]->(RouteOption)-[:CROSSES {distance_nm}]->(WeatherZone|RegZone)` | écrite après le routage |
| `(Scenario)-[:SELECTS {option_id, speed_kn}]->(Leg)` | décision retenue |

**Choix de modélisation à défendre en soutenance :**
- *Règle ≠ zone.* `Regulation` et `RegZone` sont séparées : une zone peut porter plusieurs règles (l'ECA de Méditerranée porte la limite de soufre), et une règle peut viser plusieurs zones.
- *Météo ≠ zone.* `Forecast` permet d'ajouter des scénarios ou des échéances sans toucher aux zones.
- *Relations dérivées.* `SUBJECT_TO` et `CAN_CALL` sont **calculées par des règles** (`03_derive.cypher`) au lieu d'être saisies à la main : le graphe raisonne.
- *Un seul label `NavPoint` pour ports et waypoints*, ce qui permet de charger directement le graphe de navigation dans NetworkX.

### 1.3 Données
- **Provenance.** Chaque valeur porte un statut dans `data/raw/provenance.csv` : **réel** (source publique), **dérivé** (calculé à partir de valeurs réelles) ou **estimé** (hypothèse plausible faute de donnée publique). Au total : 29 réelles, 3 dérivées, 21 estimées. La fiche navire du dashboard affiche ce statut.
- **Navires** (les identifiants internes AURORA, TITAN et BREEZE sont conservés) :
  - *AURORA = MSC Musica* (réel) : 293,83 m, 32,3 m de large, 7,70 m de tirant d'eau, 92 409 GT, 2 550 passagers, propulsion 2 × 17,5 MW, 22 nd en service, 23 nd au maximum. Charge hôtelière, consommation spécifique et carburant : **estimés** ;
  - *TITAN = Oasis of the Seas* (réel) : 361,8 m, 9,3 m, 226 838 GT, 5 400 passagers, 3 nacelles Azipod de 20 MW. HFO + scrubber : **estimé** ;
  - *BREEZE* : navire d'expédition de 160 m, entièrement **estimé** (limite de houle Hs 4 m).
- **Prix (novembre 2026)** : MGO ≈ 1 245 €/t (*dérivé* de lots de LSMGO fixés à Gibraltar entre 1 299 et 1 444 $/t, à 1,10 $/€), EUA 88 €/t (*réel*), HFO 600 €/t (*estimé*).
- **10 ports** de Méditerranée occidentale, **41 waypoints**, **74 couloirs** (évitement des îles vérifié).
- **9 zones météo × 3 scénarios** : `calme`, `mistral` (golfe du Lion au large Hs 4,5 m, côtier 2 m), `libeccio` (mer Ligure 3,5 m, Tyrrhénienne nord 3 m). Ces scénarios sont **estimés** et calibrés sur des tempêtes réelles du golfe du Lion (Hs 6 m en 2012, 8 m en 2003). Source réelle à brancher : Copernicus `MEDSEA_MULTIYEAR_WAV_006_012`.
- **Limites des ports** : *réelles* pour Barcelone, Marseille (longueur), Gênes, Civitavecchia, Naples et Palma (MedCruise, autorités portuaires) ; *estimées* pour les autres.
- **Réglementation (vérifiée en 2026)** :
  - *Med SOx ECA* : 0,10 % de soufre depuis le 1er mai 2025 (MARPOL Annexe VI) ;
  - *EU ETS maritime* : 100 % des émissions intra-UE et à quai sont couvertes à partir des émissions 2026, pour les navires ≥ 5 000 GT ;
  - *PSSA de Méditerranée nord-occidentale* (MEPC.380(80), en vigueur depuis le 1er janvier 2024) : réduction **volontaire** de vitesse à 10–13 nd en présence de cétacés ;
  - *Bouches de Bonifacio* (PSSA) ;
  - *Soufre à quai* (directive (UE) 2016/802).
- **Croisière MEDW7** : Barcelone → Marseille → Gênes → Civitavecchia → Naples → (journée en mer) → Palma → Barcelone. Départ samedi 18:00, arrivées entre 07:00 et 08:00.

### 1.4 Prétraitement (`dataset.py`)
Il transforme `data/raw` en CSV de nœuds et de relations. Les distances des couloirs sont calculées par la formule de haversine et `LOCATED_IN` par un test point-dans-polygone. **Le back-end Neo4j et le back-end mémoire lisent exactement les mêmes fichiers** : c'est ce qui rend les tests valables pour Neo4j.

### 1.5 Vérifications et résultats
| Contrôle | Résultat |
|---|---|
| Intégrité : chaque `Leg` a un départ et une arrivée, chaque zone a une prévision par scénario, graphe de navigation connexe | ✅ 0 anomalie |
| Comptage : 3 `Ship`, 10 `Port`, 41 `Waypoint`, 9 `WeatherZone`, 27 `Forecast`, 3 `RegZone`, 5 `Regulation`, 2 `Route`, 11 `Leg` | ✅ |
| Distance haversine Barcelone–Marseille ≈ 185 nm ; 1° de latitude = 60 nm | ✅ |
| Partition des zones météo : somme des distances par zone = longueur de la route | ✅ |
| **102 routes candidates**, aucune ne traverse une île (Corse, Sardaigne, Majorque, Minorque, Elbe) | ✅ (le contrôle avait détecté deux défauts, corrigés : un waypoint coupant l'île d'Elbe et un polygone de Corse qui englobait le golfe d'Ajaccio) |

---

## Étape 2 – Requêtes Cypher et conformité réglementaire

### 2.1 Requêtes métier (`neo4j/04_queries.cypher`)
| # | Question | Utilisée par |
|---|---|---|
| Q1 | Fiche navire | dashboard, modèle physique |
| Q2 / Q2bis | Ports compatibles, et raison de chaque incompatibilité | filtrage, alertes |
| Q3 | Faisabilité d'un itinéraire pour un navire | alerte bloquante |
| Q4 | Legs et fenêtres horaires | paramètres du MILP |
| Q5 | Réglementations applicables et zones | conformité |
| Q6 | Graphe de navigation | NetworkX |
| Q7 | État de mer par zone pour un scénario | physique, carte |
| Q8 | Options de route traversant une mer au-delà de la limite du navire | alertes météo |
| Q9 | Règles rencontrées par chaque option de route | conformité |
| Q10 | Comparaison des scénarios enregistrés | dashboard |

Chaque requête existe deux fois : en Cypher (`Neo4jRepository`) et en parcours de graphe NetworkX (`InMemoryRepository`), avec la même sémantique. `tests/test_neo4j_parity.py` compare les deux dès qu'une base est disponible.

### 2.2 Conformité (`compliance.py`)
Le graphe dit **quelles** règles s'appliquent ; ce module dit si un plan les **respecte**, et traduit les règles en paramètres du modèle :

| Règle | Traitement | Effet dans le modèle |
|---|---|---|
| Accès au port (tirant d'eau, longueur) | contrôle bloquant | plan refusé, message explicite |
| Soufre ECA / à quai | carburant ≤ 0,10 % S, ou scrubber (méthode équivalente) | bloquant si non conforme |
| EU ETS | couverture 100 % si les deux ports sont UE/EEE, 50 % sinon | coût carbone par leg |
| PSSA cétacés 13 nd | *recommandation* (pénalité de risque) ou *stricte* (contrainte dure) au choix | risque ou colonnes interdites |
| Bonifacio | pénalité de risque par mille | objectif risque |
| Limite de houle du navire | colonnes interdites | sécurité |

### 2.3 Vérifications et résultats
| Contrôle | Résultat |
|---|---|
| Le MSC Musica n'accède pas à Portofino (293,83 m > 200 m) mais accède à Ajaccio (7,70 × 1,1 = 8,47 m ≤ 9,0 m) | ✅ |
| L'Oasis of the Seas fait tout MEDW7 (Naples réel : 388 m, 11,6 m) mais est refusé à Villefranche, Portofino, Livourne et Ajaccio : RIVIERA5 bloqué | ✅ |
| Le navire d'expédition accède aux 10 ports | ✅ |
| Le MSC Musica est soumis aux 5 règles ; tous ses legs ont une couverture ETS de 100 % | ✅ |
| Un carburant à 0,5 % S sans scrubber déclenche une alerte bloquante ; le HFO de l'Oasis avec scrubber est signalé « méthode équivalente » | ✅ |

---

## Étape 3 – Modèle physique et MILP mono-objectif

### 3.1 Modèle de performance (`physics.py`)
| Grandeur | Formule | Commentaire |
|---|---|---|
| Puissance propulsive | P = P_ref·(v/v_ref)³·(1 + c·Hs²) | loi de l'Amirauté + résistance ajoutée par les vagues |
| Vitesse atteignable | v_max(Hs) = v_ref·(P_max / (P_ref(1+c·Hs²)))^(1/3) | MSC Musica : 23,0 nd par mer calme (vitesse max réelle : 23 nd), 20,1 nd avec Hs 4,5 m |
| Consommation | (P_prop + P_hotel)·SFOC  [t/h] | MSC Musica : **190 t/j à 22 nd**, 100 t/j à 16 nd |
| Vitesse la plus économique au mille | v* = (P_hotel·v_ref³ / (2·P_ref·(1+c·Hs²)))^(1/3) | **≈ 11,6 nd** : à cause de la charge hôtelière (≈ 23 % de la puissance), ralentir davantage *augmente* la consommation au mille |
| CO₂ | carburant × Cf (3,206 MGO ; 3,114 HFO) | facteurs OMI |
| Inconfort | pax × heures × max(0, Hs − 1,5)² | proxy de l'indice MSI |
| Risque | nm × max(0, Hs − 2,5)² + pénalités réglementaires | |

### 3.2 Routage à deux niveaux (`routing.py`)
1. **NetworkX** génère pour chaque leg les *k* plus courts chemins en distance (algorithme de Yen) et le chemin le plus court en **distance pondérée météo** : nm × (1 + 0,15·max(0, Hs − 1,5)²). Les chemins quasi identiques (moins de 1 % d'écart) sont éliminés.
2. Le **MILP** choisit une route et une vitesse par leg.

Cette décomposition garde la richesse géographique du graphe tout en limitant le MILP à quelques centaines de colonnes.

### 3.3 Formulation MILP (`optimizer.py`)

- **Ensembles**
  - L : legs dans l'ordre.
  - J_l : colonnes (route r, vitesse s) **faisables** du leg l (limite de houle, vitesse atteignable, éventuelle limite PSSA stricte).
- **Paramètres** (pré-calculés) : T_j (durée), F_j (carburant), D_j (inconfort), R_j (risque) ; fenêtre [a_l, b_l] ; escale stay_l ; marge horaire m ; retard maximal Lmax.
- **Variables**
  - y_{l,r} ∈ {0,1} : route choisie.
  - x_{l,r,s} ∈ [0,1] : **fraction de la distance** parcourue à la vitesse s.
  - B_l : heure d'accostage.
  - W_l ≥ 0 : attente au mouillage.
  - Λ_l ∈ [0, Lmax] : retard.

```
(C1)  Σ_r y_{l,r} = 1                      Σ_s x_{l,r,s} = y_{l,r}
(C2)  B_1 − Σ T_j x_j − W_1 = t0           B_l − B_{l−1} − Σ T_j x_j − W_l = stay_{l−1}
(C3)  a_l ≤ B_l      B_l − Λ_l ≤ b_l − m
coût = Σ_l (prix + Cf·EUA·couverture_l)·(Σ F_j x_j + h·W_l) + pénalité·Σ Λ_l
```

**Le mélange de vitesses est le point clé.** Comme la consommation par mille est **convexe** en vitesse, l'optimum combine au plus **deux vitesses adjacentes** de la grille. Il reproduit donc exactement une vitesse continue (Fagerholt, Laporte & Norstad, 2010). Résultats :
- **19 variables binaires au lieu de 435** ;
- un artefact de la grille discrète disparaît : avec des pas de 0,5 nd, le modèle discret préférait arriver avec quelques minutes de retard plutôt qu'accélérer d'un demi-nœud.

L'attente au mouillage consomme la charge hôtelière : le modèle préfère donc **ralentir plutôt qu'attendre**. Une **marge horaire** (0,5 h par défaut) protège contre les aléas.

Solveurs : **HiGHS** via `scipy.optimize.milp` (testé) et **OR-Tools CP-SAT** (`backend="cpsat"`, temps en minutes et coefficients mis à l'échelle en entiers, mode `speed_mixing=False`). Le back-end CP-SAT est écrit mais n'a pas pu être exécuté dans l'environnement de développement (OR-Tools n'y était pas installé). Pour Gurobi, il suffit de transmettre la même matrice (A, bornes, intégralité) à `gurobipy`.

### 3.4 Vérifications et résultats
| Contrôle | Résultat |
|---|---|
| Lois physiques : loi cubique, consommation journalière plausible (150–250 t/j), minimum en v*, effet des vagues | ✅ |
| Voyage complet, 3 météos : optimal, **0 violation** (rejeu indépendant de chaque contrainte), 0 h de retard, ≈ 0,01 s | ✅ |
| Au plus deux vitesses adjacentes par leg | ✅ |
| Mélange de vitesses ≤ grille discrète : 475 757 € contre 478 477 € (mistral) | ✅ |
| **Optimalité prouvée par énumération exhaustive** : 18 cas (2 demi-croisières × 3 météos × 3 objectifs, 36 000 à 53 000 combinaisons chacun), écart relatif < 1e-10 | ✅ |

Plan à coût minimal par mistral : vitesses de 12,4 à 16,2 nd, arrivées pile dans les fenêtres, route la plus courte au large du golfe du Lion (Hs 4,5 m), 565 t de carburant au total.

---

## Étape 4 – Optimisation multi-objectif et front de Pareto

### 4.1 Méthode (`pareto.py`)
1. **Ponctualité prioritaire (lexicographique).** On calcule d'abord le retard minimal L*, puis on impose Σ retard ≤ L* partout. *Pourquoi :* sans cela, minimiser le CO₂ seul conduit à ralentir et à arriver en retard à chaque escale (constaté lors du développement). Pour une croisière, la ponctualité n'est pas un objectif « échangeable ».
2. **Table des gains** : chaque objectif est optimisé seul, avec une seconde passe pour garantir un point Pareto-optimal. On en tire le point **idéal** et le **nadir**, qui servent à normaliser.
3. **Somme pondérée normalisée** : min Σ w_k (f_k − idéal_k)/(nadir_k − idéal_k). Elle alimente les curseurs du dashboard.
4. **ε-contrainte augmentée** : min coût s.c. f₂ ≤ ε. C'est la méthode de référence en MILP car elle trouve aussi les points non convexes du front.
5. **Point coude** : le point le plus éloigné de la droite joignant les extrémités du front, proposé comme compromis par défaut.

### 4.2 Résultats (MSC Musica, mistral)
| Objectif minimisé seul | Coût mer (k€) | CO₂ (t) | Inconfort (pax·h) | Risque |
|---|---|---|---|---|
| Coût | 651,8 | 1 368 | 445 650 | 821 |
| CO₂ | 651,8 | 1 368 | 445 650 | 821 |
| Inconfort | 954,8 | 2 005 | 242 301 | 945 |
| Risque | 676,3 | 1 420 | 337 907 | 498 |

**Interprétations à mettre en avant :**
- **Coût et CO₂ ne sont pas en conflit** à type de carburant fixé : les deux sont proportionnels au carburant, et le front se réduit à **un seul point**. Un vrai arbitrage coût/CO₂ demanderait un choix de carburant (GNL, biocarburant) ou des règles comme FuelEU Maritime.
- **Coût / inconfort** : 10 points non dominés. Passer par la **route côtière du golfe du Lion** coûte **+2,6 %** et réduit l'inconfort de **25 %**. Au point coude (+6,0 %), le gain atteint **−29 %**. Au-delà, les gains sont décroissants : il faut accélérer pour réduire le temps d'exposition.
- **Coût / risque** : +3,8 % de coût suffit pour diviser le risque par 1,65.

### 4.3 Vérifications
| Contrôle | Résultat |
|---|---|
| Diagonale de la table des gains = point idéal | ✅ |
| Non-dominance mutuelle des points de chaque front ; coût croissant et inconfort décroissant | ✅ |
| Le point de la somme pondérée n'est dominé par aucun point du front | ✅ |
| Front coût / CO₂ réduit à 1 point | ✅ |

---

## Étape 5 – Tableau de bord et scénarios

### 5.0 Palette et interactions
Thème maritime (`.streamlit/config.toml`) : marine `#0B2545`, océan `#1B6CA8`, turquoise `#0E7C86`, sable `#EBDDBE` (terre), magenta `#C2187A` (sélection), corail `#E4572E` (alertes), ambre `#F2A541` (attente). Houle en dégradé de bleu, une couleur par étape.

| Clic | Effet |
|---|---|
| Météo / Stratégie (boutons en haut) | recalcul immédiat du plan |
| Bouton d'étape, barre de la chronologie, ligne du tableau | l'étape est mise en évidence sur la carte, avec sa fiche détaillée et ses alertes |
| Barre du graphique « D'où vient le coût ? » | ouvre cette étape sur la carte |
| Pastilles de catégorie d'alertes | filtrent les alertes |
| Point du front de Pareto | adopte ce plan (bouton « Revenir à la stratégie choisie » pour annuler) |
| Case de la matrice de comparaison | applique cette météo et cette stratégie |

Ces interactions sont testées sans navigateur par `tests/test_app_smoke.py` (substituts de Streamlit et Plotly qui simulent les clics).

### 5.1 Vues (`app/streamlit_app.py`)
| Vue | Contenu | Source |
|---|---|---|
| **Fiche navire** | dimensions, courbe consommation/vitesse selon Hs, ports compatibles (✅/❌), réglementations | Q1, Q2, Q5 |
| **Carte & plan** | zones météo colorées par Hs, zones PSSA/Bonifacio, routes candidates et route retenue, chronogramme (départ, arrivée, fenêtre, attente, mélange de vitesses) | Q6, Q7, MILP |
| **Indicateurs & alertes** | coût, carburant, CO₂, inconfort, risque, retard ; alertes ⛔/⚠️/ℹ️ ; table des gains | MILP, conformité |
| **Front de Pareto** | coût contre inconfort, risque ou CO₂, avec le point coude | ε-contrainte |
| **Comparaison de scénarios** | météo × stratégie (Économique, Équilibré, Confort, Sécurité, Bas carbone) | service |

La barre latérale règle le navire, la croisière, la météo, les poids et les hypothèses : prix MGO/HFO, prix de l'EUA, pénalité de retard, marge horaire, PSSA recommandée ou stricte. Le dashboard ne dépend que de `service.py`. Toute la logique est donc testable sans interface, et chaque plan calculé est **réécrit dans le graphe** (`Scenario-[:SELECTS]->Leg`).

### 5.2 Comparaison de scénarios (MSC Musica, MEDW7, coût total y compris consommation à quai)
| Météo | Stratégie | Coût (k€) | CO₂ (t) | Inconfort | Risque | Alertes |
|---|---|---|---|---|---|---|
| calme | Économique | 692,5 | 1 454 | 0 | 222 | 5 |
| calme | Sécurité | 697,4 | 1 464 | 0 | 100 | 3 |
| mistral | Économique | 739,7 | 1 553 | 445 657 | 822 | 11 |
| mistral | **Équilibré** | **763,8** | 1 603 | **338 409** | **498** | **7** |
| mistral | Confort passagers | 842,4 | 1 769 | 285 609 | 644 | 11 |
| libeccio | Économique | 733,1 | 1 539 | 336 003 | 588 | 10 |
| libeccio | Équilibré | 751,4 | 1 578 | 269 546 | 451 | 7 |

Par mistral, la stratégie **Équilibrée** coûte **+3,3 %** et réduit l'inconfort de **24 %** et le risque de **39 %**. Elle évite le large du golfe du Lion et les Bouches de Bonifacio (passage par le sud de la Sardaigne). C'est exactement le type d'arbitrage que le dashboard doit rendre visible.

### 5.3 Vérifications
| Contrôle | Résultat |
|---|---|
| Les 5 vues s'exécutent sans erreur (test de fumée avec substituts de Streamlit et Plotly) | ✅ |
| Plan infaisable correctement refusé : Oasis of the Seas à Villefranche (port), navire d'expédition par mistral (Hs 4,5 m > 4 m) | ✅ |
| Scénario enregistré dans le graphe | ✅ |
| Figures : `results/figures/` (consommation, cartes, chronogramme, fronts de Pareto) | ✅ |

> Streamlit n'était pas installé dans l'environnement de développement : l'interface a été validée par ce test de fumée, pas visuellement. Au premier `streamlit run`, vérifiez surtout le rendu de la carte Plotly.

---

## 6. Limites et pistes d'amélioration
| Limite actuelle | Amélioration proposée |
|---|---|
| Météo **stationnaire** par scénario | Prévisions horaires (Copernicus Marine, ERA5, NOAA WaveWatch III) dans des nœuds `Forecast {valid_time}` et graphe espace-temps (routage dépendant du temps) |
| Zones rectangulaires simplifiées, polygone PSSA approximatif | Coordonnées officielles (MEPC.380(80), MARPOL Annexe VI), traits de côte (Natural Earth) |
| Inconfort = proxy fonction de Hs et du temps d'exposition | Indice MSI à partir des RAO du navire et du cap relatif à la houle |
| Ordre des escales fixé | Variante TSP avec fenêtres de temps : le graphe fournit déjà les distances entre ports |
| Déterministe | Optimisation robuste ou stochastique sur un ensemble de prévisions |
| Carburant unique | Choix du carburant par leg, FuelEU Maritime, indicateur CII (OMI) |

### Hypothèses chiffrées (modifiables dans `data/raw/economics.json` ou dans le dashboard)
- Prix MGO : 1 245 €/t (dérivé, novembre 2026).
- Prix HFO : 600 €/t (estimé).
- Prix EUA : 88 €/t CO₂ (réel, novembre 2026).
- Pénalité de retard : 25 000 €/h (estimé).
- Retard maximal : 6 h.
- Marge horaire : 0,5 h.
- Vitesses : 10 à 23 nd, pas de 0,5 nd.

Ce sont des **hypothèses de travail**, pas des cotations.

## 7. Sources des données réelles (consultées le 28 novembre 2026)
Le statut de chaque valeur (réel / dérivé / estimé) est donné dans `data/raw/provenance.csv`.
- MSC Musica : https://en.wikipedia.org/wiki/MSC_Musica ; fiche technique : naviecapitani.it (tirant d'eau 7,70 m, 5 × 11 200 kW) ; site MSC Cruises.
- Oasis of the Seas : https://en.wikipedia.org/wiki/Oasis_of_the_Seas ; CruiseMapper (équipage).
- Ports : fiches « Port Facts » de MedCruise (Barcelone, Gênes, Naples, Baléares, Marseille) ; Port de Barcelone ; Ports of Genoa ; seabaycargo.com (Civitavecchia).
- Carburant : bulletins « Europe & Africa Market Update » d'ENGINE (novembre 2026) ; Ship & Bunker.
- Quota CO₂ : S&P Global Platts (6 nov. 2026) ; GMK Center / ICE (2 nov. 2026).
- Taux EUR/USD : Trading Economics (novembre 2026).
- Houle (calibrage des scénarios) : Renault et al. 2012, *J. Geophys. Res.* (Hs 6 m, golfe du Lion) ; données de la bouée de Banyuls (tempête de 2003, Hs 8 m). Source à brancher : Copernicus Marine `MEDSEA_MULTIYEAR_WAV_006_012`.
