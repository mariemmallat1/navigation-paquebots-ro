// =====================================================================
// Étape 1 – Chargement du graphe de connaissances depuis data/processed
// Copier les fichiers data/processed/*.csv dans le dossier "import" de Neo4j.
// Le script est idempotent (MERGE) : on peut le relancer sans doublons.
// =====================================================================

// ---------- Navires ----------
LOAD CSV WITH HEADERS FROM 'file:///nodes_ship.csv' AS r
MERGE (s:Ship {ship_id: r.ship_id})
SET s.name = r.name, s.ship_type = r.ship_type,
    s.length_m = toFloat(r.length_m), s.beam_m = toFloat(r.beam_m), s.draft_m = toFloat(r.draft_m),
    s.gt = toInteger(r.gt), s.pax = toInteger(r.pax), s.crew = toInteger(r.crew),
    s.v_ref_kn = toFloat(r.v_ref_kn), s.p_prop_ref_mw = toFloat(r.p_prop_ref_mw),
    s.p_prop_max_mw = toFloat(r.p_prop_max_mw), s.p_hotel_mw = toFloat(r.p_hotel_mw),
    s.sfoc_t_per_mwh = toFloat(r.sfoc_t_per_mwh), s.fuel_type = r.fuel_type,
    s.scrubber = toBoolean(r.scrubber), s.hs_limit_m = toFloat(r.hs_limit_m),
    s.c_added_resistance = toFloat(r.c_added_resistance);

// ---------- Ports (aussi points de navigation) ----------
LOAD CSV WITH HEADERS FROM 'file:///nodes_port.csv' AS r
MERGE (p:Port:NavPoint {port_id: r.port_id})
SET p.nav_id = r.port_id, p.name = r.name, p.country = r.country,
    p.lat = toFloat(r.lat), p.lon = toFloat(r.lon),
    p.max_draft_m = toFloat(r.max_draft_m), p.max_length_m = toFloat(r.max_length_m),
    p.berth_type = r.berth_type, p.shore_power = toBoolean(r.shore_power), p.eu = toBoolean(r.eu);

// ---------- Waypoints ----------
LOAD CSV WITH HEADERS FROM 'file:///nodes_waypoint.csv' AS r
MERGE (w:Waypoint:NavPoint {nav_id: r.wp_id})
SET w.lat = toFloat(r.lat), w.lon = toFloat(r.lon), w.description = r.description;

// ---------- Couloirs de navigation (non orientés : stockés dans un sens) ----------
LOAD CSV WITH HEADERS FROM 'file:///rels_sea_lane.csv' AS r
MATCH (a:NavPoint {nav_id: r.from_id}), (b:NavPoint {nav_id: r.to_id})
MERGE (a)-[l:SEA_LANE]->(b)
SET l.distance_nm = toFloat(r.distance_nm);

// ---------- Zones météo et prévisions ----------
LOAD CSV WITH HEADERS FROM 'file:///nodes_weather_zone.csv' AS r
MERGE (z:WeatherZone {zone_id: r.zone_id})
SET z.name = r.name, z.priority = toInteger(r.priority),
    z.lats = [x IN split(r.lats, ';') | toFloat(x)],
    z.lons = [x IN split(r.lons, ';') | toFloat(x)];

LOAD CSV WITH HEADERS FROM 'file:///nodes_forecast.csv' AS r
MATCH (z:WeatherZone {zone_id: r.zone_id})
MERGE (f:Forecast {forecast_id: r.forecast_id})
SET f.scenario = r.scenario, f.hs_m = toFloat(r.hs_m), f.wind_kn = toFloat(r.wind_kn)
MERGE (z)-[:HAS_FORECAST]->(f);

// ---------- Zones réglementaires et réglementations ----------
LOAD CSV WITH HEADERS FROM 'file:///nodes_reg_zone.csv' AS r
MERGE (z:RegZone {zone_id: r.zone_id})
SET z.name = r.name, z.type = r.type,
    z.lats = [x IN split(r.lats, ';') | toFloat(x)],
    z.lons = [x IN split(r.lons, ';') | toFloat(x)];

LOAD CSV WITH HEADERS FROM 'file:///nodes_regulation.csv' AS r
MERGE (g:Regulation {reg_id: r.reg_id})
SET g.name = r.name, g.kind = r.kind, g.source = r.source,
    g.sulphur_max_pct = toFloat(r.sulphur_max_pct), g.speed_max_kn = toFloat(r.speed_max_kn),
    g.coverage_intra_eu = toFloat(r.coverage_intra_eu), g.coverage_extra_eu = toFloat(r.coverage_extra_eu),
    g.risk_weight = toFloat(r.risk_weight), g.min_gt = toInteger(r.min_gt),
    g.mandatory = toBoolean(r.mandatory);

LOAD CSV WITH HEADERS FROM 'file:///rels_applies_to.csv' AS r
MATCH (g:Regulation {reg_id: r.reg_id}), (z:RegZone {zone_id: r.zone_id})
MERGE (g)-[:APPLIES_TO]->(z);

LOAD CSV WITH HEADERS FROM 'file:///rels_port_in_zone.csv' AS r
MATCH (p:Port {port_id: r.port_id}), (z:RegZone {zone_id: r.zone_id})
MERGE (p)-[:LOCATED_IN]->(z);

// ---------- Croisières (Route) et étapes (Leg) ----------
LOAD CSV WITH HEADERS FROM 'file:///nodes_route.csv' AS r
MERGE (rt:Route {route_id: r.route_id}) SET rt.name = r.name;

LOAD CSV WITH HEADERS FROM 'file:///nodes_leg.csv' AS r
MATCH (rt:Route {route_id: r.route_id}),
      (a:Port {port_id: r.from_port}), (b:Port {port_id: r.to_port})
MERGE (l:Leg {leg_id: r.leg_id})
SET l.leg_order = toInteger(r.leg_order), l.window_open_h = toFloat(r.window_open_h),
    l.window_close_h = toFloat(r.window_close_h), l.stay_h = toFloat(r.stay_h),
    l.gc_distance_nm = toFloat(r.gc_distance_nm)
MERGE (rt)-[:HAS_LEG {order: toInteger(r.leg_order)}]->(l)
MERGE (l)-[:DEPARTS_FROM]->(a)
MERGE (l)-[:ARRIVES_AT]->(b);
