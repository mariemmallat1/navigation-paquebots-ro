# Rapport de vérification – pipeline complet


## Étape 1 – Données et graphe de connaissances

| label       |   nœuds |
|:------------|--------:|
| Ship        |       3 |
| Port        |      10 |
| Waypoint    |      41 |
| WeatherZone |       9 |
| Forecast    |      27 |
| RegZone     |       3 |
| Regulation  |       5 |
| Route       |       2 |
| Leg         |      11 |

| relation     |   nombre |
|:-------------|---------:|
| SUBJECT_TO   |       15 |
| CAN_CALL     |       25 |
| SEA_LANE     |       74 |
| LOCATED_IN   |       17 |
| HAS_FORECAST |       27 |
| APPLIES_TO   |        3 |
| HAS_LEG      |       11 |
| DEPARTS_FROM |       11 |
| ARRIVES_AT   |       11 |

- ✅ Intégrité du graphe (legs complets, prévisions par scénario, graphe de navigation connexe)
102 routes candidates générées (3 scénarios × 2 croisières).
- ✅ Aucune route candidate ne traverse une île (contrôle géométrique)

## Étape 2 – Requêtes sur le graphe et conformité

| navire                       |   ports compatibles | incompatibles              |
|:-----------------------------|--------------------:|:---------------------------|
| MSC Musica (réel)            |                   9 | ITPFO                      |
| Navire d'expédition (estimé) |                  10 | —                          |
| Oasis of the Seas (réel)     |                   6 | FRAJA, FRVLF, ITLIV, ITPFO |

- ✅ Q3 : l'Oasis of the Seas (361,8 m) est refusé à Villefranche, Portofino, Livourne et Ajaccio (≤ 330 m)
- ✅ Q2 : le navire d'expédition (160 m) accède aux 10 ports, Portofino refusé au MSC Musica (293,83 m > 200 m)
- ✅ Q5 : le MSC Musica (92 409 GT) est soumise à l'ECA, à l'EU ETS et à la PSSA

## Étape 3 – Modèle MILP mono-objectif (coût minimal)

| météo    | statut   |   colonnes |   binaires |   temps (s) |   coût mer (k€) |   carburant total (t) |   retard (h) |   violations |
|:---------|:---------|-----------:|-----------:|------------:|----------------:|----------------------:|-------------:|-------------:|
| calme    | optimal  |        468 |         18 |        0.01 |           604.6 |                 453.5 |            0 |            0 |
| libeccio | optimal  |        434 |         18 |        0.01 |           645.1 |                 480   |            0 |            0 |
| mistral  | optimal  |        447 |         19 |        0.01 |           651.8 |                 484.4 |            0 |            0 |

- ✅ Les 3 scénarios sont résolus à l'optimum sans violation de contrainte

Détail du plan à coût minimal, météo « mistral » :
| étape    | route                        |     nm |   vitesse (nd) | mélange                | départ       | arrivée      |   attente (h) |   carburant (t) |
|:---------|:-----------------------------|-------:|---------------:|:-----------------------|:-------------|:-------------|--------------:|----------------:|
| MEDW7_L1 | plus courte                  | 195.04 |          15    | 15 nd 100%             | sam 02 18:00 | dim 03 07:00 |             0 |          55.351 |
| MEDW7_L2 | plus courte + optimale météo | 222.25 |          15.33 | 15 nd 33%, 15.5 nd 67% | dim 03 17:00 | lun 04 07:30 |             0 |          60.58  |
| MEDW7_L3 | plus courte + optimale météo | 212.51 |          15.18 | 15 nd 63%, 15.5 nd 37% | lun 04 17:30 | mar 05 07:30 |             0 |          56.091 |
| MEDW7_L4 | plus courte + optimale météo | 164.07 |          13.13 | 13 nd 74%, 13.5 nd 26% | mar 05 18:30 | mer 06 07:00 |             0 |          39.509 |
| MEDW7_L5 | plus courte + optimale météo | 608.99 |          16.24 | 16 nd 51%, 16.5 nd 49% | mer 06 18:00 | ven 08 07:30 |             0 |         177.614 |
| MEDW7_L6 | plus courte + optimale météo | 148.59 |          12.38 | 12 nd 23%, 12.5 nd 77% | ven 08 19:30 | sam 09 07:30 |             0 |          37.656 |

- ✅ Propriété théorique : au plus deux vitesses adjacentes par étape (convexité)
Formulation discrète : 447 binaires, coût 655051 €, retard 0.009 h ; mélange de vitesses : 19 binaires, coût 651778 €, retard 0.000 h.
- ✅ Le mélange de vitesses (relaxation exacte) est au moins aussi bon que la grille discrète

Vérification d'optimalité par énumération exhaustive (grille 1 nd, mode discret) :
| legs   | météo    | objectif   |       MILP |   énumération |   combinaisons |   écart relatif |
|:-------|:---------|:-----------|-----------:|--------------:|---------------:|----------------:|
| 1-3    | calme    | cost_eur   | 245836     |    245836     |          52728 |     2.75599e-11 |
| 1-3    | calme    | discomfort |      0     |         0     |          52728 |     0           |
| 1-3    | calme    | risk       |     13.815 |        13.815 |          52728 |     0           |
| 1-3    | libeccio | cost_eur   | 269650     |    269650     |          44928 |     3.01777e-11 |
| 1-3    | libeccio | discomfort | 162918     |    162918     |          44928 |     0           |
| 1-3    | libeccio | risk       |    336.61  |       336.61  |          44928 |     0           |
| 1-3    | mistral  | cost_eur   | 265303     |    265303     |          57024 |     5.48502e-15 |
| 1-3    | mistral  | discomfort |  48906.2   |     48906.2   |          57024 |     0           |
| 1-3    | mistral  | risk       |     55.721 |        55.721 |          57024 |     1.27518e-16 |
| 4-6    | calme    | cost_eur   | 373495     |    373495     |          52728 |     3.58446e-15 |
| 4-6    | calme    | discomfort |      0     |         0     |          52728 |     0           |
| 4-6    | calme    | risk       |      0     |         0     |          52728 |     0           |
| 4-6    | libeccio | cost_eur   | 390280     |    390280     |          46800 |     2.3863e-15  |
| 4-6    | libeccio | discomfort |  39985.2   |     39985.2   |          46800 |     0           |
| 4-6    | libeccio | risk       |     20.032 |        20.032 |          46800 |     0           |
| 4-6    | mistral  | cost_eur   | 401401     |    401401     |          42432 |     0           |
| 4-6    | mistral  | discomfort | 195129     |    195129     |          42432 |     0           |
| 4-6    | mistral  | risk       |    343.297 |       343.297 |          42432 |     0           |

- ✅ MILP = énumération exhaustive sur les 18 cas (écart relatif < 1e-6)

## Étape 4 – Multi-objectif (météo « mistral »)

Retard minimal atteignable L* = 0.000001 h (imposé dans toutes les optimisations suivantes).
| objectif minimisé   |   cost_eur |   co2_t |   discomfort |   risk |
|:--------------------|-----------:|--------:|-------------:|-------:|
| cost_eur            |     651779 |  1368.3 |       445650 |  821.5 |
| co2_t               |     651779 |  1368.3 |       445650 |  821.5 |
| discomfort          |     954806 |  2004.5 |       242301 |  945   |
| risk                |     676272 |  1419.7 |       337907 |  498.4 |

Front coût / Inconfort (pax·h) : 10 points non dominés.
- ✅ Non-dominance mutuelle des points du front coût / discomfort
Front coût / Risque (indice) : 4 points non dominés.
- ✅ Non-dominance mutuelle des points du front coût / risk
Front coût / CO₂ (t) : 1 points non dominés.
- ✅ Non-dominance mutuelle des points du front coût / co2_t
Coût minimal : 651780 € pour 445644 pax·h d'inconfort ; compromis (coude) : 691162 € (+6.0 %) pour 314925 pax·h (-29 %).
- ✅ Coût et CO₂ ne sont pas en conflit à carburant fixé (front réduit à 1 point)
|   coût (k€) |   inconfort (pax·h) | route L1       | vitesses (nd)                      | coude   |
|------------:|--------------------:|:---------------|:-----------------------------------|:--------|
|       651.8 |              445644 | plus courte    | 15.0, 15.3, 15.2, 13.1, 16.2, 12.4 |         |
|       662.5 |              431125 | plus courte    | 16.0, 15.5, 15.0, 13.0, 16.3, 13.5 |         |
|       668.6 |              336231 | optimale météo | 16.7, 15.9, 15.2, 13.1, 16.2, 12.4 |         |
|       672.8 |              329450 | optimale météo | 16.7, 15.9, 15.2, 12.9, 16.3, 13.5 |         |
|       691.2 |              314925 | optimale météo | 16.7, 16.0, 15.1, 12.6, 16.5, 16.8 | ◀       |
|       719.2 |              300400 | optimale météo | 16.7, 16.1, 15.0, 12.6, 17.5, 17.9 |         |
|       752.9 |              285875 | optimale météo | 16.7, 16.5, 15.0, 12.3, 18.6, 19.0 |         |
|       791.3 |              271351 | optimale météo | 16.7, 16.5, 16.1, 12.6, 19.5, 19.6 |         |
|       838.2 |              256826 | optimale météo | 16.7, 16.5, 16.1, 12.6, 21.0, 21.0 |         |
|       954.8 |              242301 | optimale météo | 20.0, 21.5, 21.5, 12.2, 21.0, 21.5 |         |


## Étape 5 – Scénarios comparés (service du dashboard)

| météo    | stratégie         | statut   |   coût total (k€) |   carburant (t) |   CO₂ (t) |   inconfort (pax·h) |   risque |   retard (h) |   alertes |
|:---------|:------------------|:---------|------------------:|----------------:|----------:|--------------------:|---------:|-------------:|----------:|
| calme    | Économique        | optimal  |             692.5 |           453.5 |    1453.9 |                   0 |    221.6 |            0 |         5 |
| calme    | Équilibré         | optimal  |             692.5 |           453.5 |    1453.9 |                   0 |    221.2 |            0 |         5 |
| calme    | Confort passagers | optimal  |             692.5 |           453.5 |    1453.9 |                   0 |    221.2 |            0 |         5 |
| calme    | Sécurité          | optimal  |             697.4 |           456.7 |    1464.1 |                   0 |    100.1 |            0 |         3 |
| calme    | Bas carbone       | optimal  |             692.5 |           453.5 |    1453.9 |                   0 |    221.6 |            0 |         5 |
| libeccio | Économique        | optimal  |             733.1 |           480   |    1539   |              336003 |    587.8 |            0 |        10 |
| libeccio | Équilibré         | optimal  |             751.4 |           492   |    1577.5 |              269546 |    450.6 |            0 |         7 |
| libeccio | Confort passagers | optimal  |             832   |           544.8 |    1746.7 |              225694 |    547.4 |            0 |         7 |
| libeccio | Sécurité          | optimal  |             751   |           491.8 |    1576.6 |              270962 |    449.3 |            0 |         7 |
| libeccio | Bas carbone       | optimal  |             733.1 |           480   |    1539   |              336003 |    587.8 |            0 |        10 |
| mistral  | Économique        | optimal  |             739.7 |           484.4 |    1553   |              445657 |    821.5 |            0 |        11 |
| mistral  | Équilibré         | optimal  |             763.8 |           500.1 |    1603.4 |              338409 |    498.4 |            0 |         7 |
| mistral  | Confort passagers | optimal  |             842.4 |           551.6 |    1768.5 |              285609 |    643.7 |            0 |        11 |
| mistral  | Sécurité          | optimal  |             764.2 |           500.4 |    1604.4 |              337907 |    498.4 |            0 |         7 |
| mistral  | Bas carbone       | optimal  |             739.7 |           484.4 |    1553   |              445657 |    821.5 |            0 |        11 |

- ✅ Le service refuse un plan infaisable (Oasis of the Seas à Villefranche, 361,8 m > 330 m) avec une alerte bloquante
- ✅ Sécurité : le navire d'expédition (limite Hs 4 m) ne peut pas traverser le golfe du Lion par mistral (Hs 4,5 m)
- ✅ Le scénario est enregistré dans le graphe (Scenario-[:SELECTS]->Leg)
Figures écrites dans results/figures/.

## Synthèse

16 / 16 vérifications réussies.