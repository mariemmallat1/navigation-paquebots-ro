// =====================================================================
// Étape 2 – Requêtes métier (paramètres préfixés par $)
// Chaque requête est reprise à l'identique dans repository.Neo4jRepository
// et reproduite en mémoire dans repository.InMemoryRepository.
// =====================================================================

// Q1 – Fiche navire
MATCH (s:Ship {ship_id: $ship}) RETURN properties(s) AS ship;

// Q2 – Ports compatibles avec les caractéristiques du navire
//      (tirant d'eau + 10 % de pied de pilote, longueur hors-tout)
MATCH (:Ship {ship_id: $ship})-[c:CAN_CALL]->(p:Port)
RETURN p.port_id, p.name, p.berth_type, p.shore_power
ORDER BY p.port_id;

// Q2bis – Ports INCOMPATIBLES et raison (utile pour les alertes)
MATCH (s:Ship {ship_id: $ship}), (p:Port)
WHERE NOT EXISTS { (s)-[:CAN_CALL]->(p) }
RETURN p.port_id, p.name,
       CASE WHEN p.max_draft_m < s.draft_m * 1.10 THEN 'tirant d''eau' ELSE '' END AS raison_tirant_eau,
       CASE WHEN p.max_length_m < s.length_m THEN 'longueur' ELSE '' END AS raison_longueur;

// Q3 – Faisabilité d'un itinéraire pour un navire (chaque escale est-elle accessible ?)
MATCH (s:Ship {ship_id: $ship}), (:Route {route_id: $route})-[:HAS_LEG]->(l:Leg)-[:ARRIVES_AT]->(p:Port)
RETURN l.leg_order, l.leg_id, p.port_id, EXISTS { (s)-[:CAN_CALL]->(p) } AS accessible
ORDER BY l.leg_order;

// Q4 – Étapes d'une croisière avec fenêtres horaires (entrée du modèle d'optimisation)
MATCH (:Route {route_id: $route})-[:HAS_LEG]->(l:Leg)-[:DEPARTS_FROM]->(a:Port),
      (l)-[:ARRIVES_AT]->(b:Port)
RETURN l.leg_order, l.leg_id, a.port_id AS depart, b.port_id AS arrivee,
       l.window_open_h, l.window_close_h, l.stay_h, l.gc_distance_nm
ORDER BY l.leg_order;

// Q5 – Réglementations applicables au navire et zones concernées
MATCH (:Ship {ship_id: $ship})-[:SUBJECT_TO]->(g:Regulation)
OPTIONAL MATCH (g)-[:APPLIES_TO]->(z:RegZone)
RETURN g.reg_id, g.name, g.kind, g.mandatory, collect(z.name) AS zones;

// Q6 – Graphe de navigation pour NetworkX
MATCH (a:NavPoint)-[l:SEA_LANE]->(b:NavPoint)
RETURN a.nav_id, a.lat, a.lon, b.nav_id, b.lat, b.lon, l.distance_nm;

// Q7 – État de la mer par zone pour un scénario météo
MATCH (z:WeatherZone)-[:HAS_FORECAST]->(f:Forecast {scenario: $scenario})
RETURN z.zone_id, z.name, f.hs_m, f.wind_kn ORDER BY f.hs_m DESC;

// Q8 – Alertes météo : options de route d'un leg traversant une zone où Hs dépasse la limite du navire
MATCH (s:Ship {ship_id: $ship}), (l:Leg {leg_id: $leg})-[:HAS_OPTION]->(o:RouteOption {scenario: $scenario}),
      (o)-[c:CROSSES]->(z:WeatherZone)-[:HAS_FORECAST]->(f:Forecast {scenario: $scenario})
WHERE f.hs_m > s.hs_limit_m
RETURN o.option_id, z.name, f.hs_m, c.distance_nm;

// Q9 – Contraintes réglementaires rencontrées par chaque option de route d'un leg
MATCH (s:Ship {ship_id: $ship})-[:SUBJECT_TO]->(g:Regulation)-[:APPLIES_TO]->(z:RegZone),
      (:Leg {leg_id: $leg})-[:HAS_OPTION]->(o:RouteOption)-[c:CROSSES]->(z)
RETURN o.option_id, g.reg_id, g.kind, g.speed_max_kn, g.mandatory, z.name, c.distance_nm
ORDER BY o.option_id;

// Q10 – Comparaison des scénarios enregistrés pour une croisière
MATCH (sc:Scenario)-[:FOR_ROUTE]->(:Route {route_id: $route})
RETURN sc.scenario_id, sc.ship_id, sc.weather, sc.objective, sc.cost_eur, sc.fuel_t, sc.co2_t,
       sc.discomfort, sc.risk, sc.total_lateness_h
ORDER BY sc.cost_eur;
