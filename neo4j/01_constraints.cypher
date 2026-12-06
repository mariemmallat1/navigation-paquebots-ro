// =====================================================================
// Étape 1 – Contraintes d'unicité et index (Neo4j 5.x)
// À exécuter une seule fois, avant le chargement.
// =====================================================================
CREATE CONSTRAINT ship_id      IF NOT EXISTS FOR (n:Ship)        REQUIRE n.ship_id IS UNIQUE;
CREATE CONSTRAINT port_id      IF NOT EXISTS FOR (n:Port)        REQUIRE n.port_id IS UNIQUE;
CREATE CONSTRAINT nav_id       IF NOT EXISTS FOR (n:NavPoint)    REQUIRE n.nav_id IS UNIQUE;
CREATE CONSTRAINT wzone_id     IF NOT EXISTS FOR (n:WeatherZone) REQUIRE n.zone_id IS UNIQUE;
CREATE CONSTRAINT rzone_id     IF NOT EXISTS FOR (n:RegZone)     REQUIRE n.zone_id IS UNIQUE;
CREATE CONSTRAINT forecast_id  IF NOT EXISTS FOR (n:Forecast)    REQUIRE n.forecast_id IS UNIQUE;
CREATE CONSTRAINT reg_id       IF NOT EXISTS FOR (n:Regulation)  REQUIRE n.reg_id IS UNIQUE;
CREATE CONSTRAINT route_id     IF NOT EXISTS FOR (n:Route)       REQUIRE n.route_id IS UNIQUE;
CREATE CONSTRAINT leg_id       IF NOT EXISTS FOR (n:Leg)         REQUIRE n.leg_id IS UNIQUE;
CREATE CONSTRAINT option_id    IF NOT EXISTS FOR (n:RouteOption) REQUIRE n.option_id IS UNIQUE;
CREATE CONSTRAINT scenario_id  IF NOT EXISTS FOR (n:Scenario)    REQUIRE n.scenario_id IS UNIQUE;
CREATE INDEX forecast_scen IF NOT EXISTS FOR (n:Forecast) ON (n.scenario);
