"""Étapes 1-2 – Accès au graphe de connaissances.

Deux implémentations d'une même interface :
  * Neo4jRepository   : production, requêtes Cypher sur une base Neo4j 5.x ;
  * InMemoryRepository: graphe NetworkX construit à partir des mêmes CSV,
                        utilisé pour les tests et quand Neo4j n'est pas lancé.

Chaque méthode de InMemoryRepository reproduit la sémantique de la requête
Cypher homonyme (voir neo4j/04_queries.cypher) : mêmes labels, mêmes types de
relations, mêmes filtres. Les tests de cohérence comparent les deux quand une
base Neo4j est disponible.
"""
from __future__ import annotations

import csv
import json
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

import networkx as nx

from . import PROCESSED_DIR

DRAFT_MARGIN = 1.10  # pied de pilote : 10 % du tirant d'eau


# ---------------------------------------------------------------------------
# Interface commune
# ---------------------------------------------------------------------------
class Repository(ABC):
    @abstractmethod
    def ships(self) -> list[dict]: ...
    @abstractmethod
    def ship(self, ship_id: str) -> dict: ...
    @abstractmethod
    def ports(self) -> list[dict]: ...
    @abstractmethod
    def compatible_ports(self, ship_id: str) -> list[dict]: ...
    @abstractmethod
    def route_legs(self, route_id: str) -> list[dict]: ...
    @abstractmethod
    def routes(self) -> list[dict]: ...
    @abstractmethod
    def nav_graph(self) -> tuple[dict[str, tuple[float, float]], list[tuple[str, str, float]]]: ...
    @abstractmethod
    def weather_zones(self, scenario: str) -> list[dict]: ...
    @abstractmethod
    def scenarios(self) -> list[str]: ...
    @abstractmethod
    def reg_zones(self) -> list[dict]: ...
    @abstractmethod
    def regulations_for_ship(self, ship_id: str) -> list[dict]: ...
    @abstractmethod
    def save_route_options(self, leg_id: str, scenario: str, options: list[dict]) -> None: ...
    @abstractmethod
    def save_scenario(self, result: dict) -> None: ...

    # Requête composée, identique pour les deux back-ends
    def itinerary_feasibility(self, route_id: str, ship_id: str) -> list[dict]:
        ok = {p["port_id"] for p in self.compatible_ports(ship_id)}
        out = []
        for leg in self.route_legs(route_id):
            out.append({**leg, "from_ok": leg["from_port"] in ok, "to_ok": leg["to_port"] in ok})
        return out


# ---------------------------------------------------------------------------
# Implémentation en mémoire (NetworkX)
# ---------------------------------------------------------------------------
def _num(v: str) -> Any:
    if v in ("true", "false"):
        return v == "true"
    try:
        f = float(v)
        return int(f) if f.is_integer() and "." not in v else f
    except (TypeError, ValueError):
        return v


def _read(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return [{k: _num(v) for k, v in row.items()} for row in csv.DictReader(f)]


def _poly(row: dict) -> list[tuple[float, float]]:
    lats = [float(x) for x in str(row["lats"]).split(";")]
    lons = [float(x) for x in str(row["lons"]).split(";")]
    return list(zip(lats, lons))


class InMemoryRepository(Repository):
    """Graphe de propriétés étiqueté, miroir du modèle Neo4j.

    Nœud : clé "Label:id", attributs {labels: set, **propriétés}.
    Arête : MultiDiGraph, attribut "type" = type de relation Cypher.
    """

    def __init__(self, processed_dir: Path = PROCESSED_DIR):
        self.dir = Path(processed_dir)
        self.g = nx.MultiDiGraph()
        self._load()
        self._derive()

    # ---- construction (équivalent de 02_load.cypher) ----------------------
    def _add(self, label: str, key: str, labels: set[str], **props):
        node = f"{label}:{key}"
        self.g.add_node(node, labels=labels, **props)
        return node

    def _rel(self, a: str, b: str, rtype: str, **props):
        self.g.add_edge(a, b, key=rtype, type=rtype, **props)

    def _load(self):
        d = self.dir
        for r in _read(d / "nodes_ship.csv"):
            self._add("Ship", r["ship_id"], {"Ship"}, **r)
        for r in _read(d / "nodes_port.csv"):
            self._add("NavPoint", r["port_id"], {"Port", "NavPoint"}, nav_id=r["port_id"], **r)
        for r in _read(d / "nodes_waypoint.csv"):
            self._add("NavPoint", r["wp_id"], {"Waypoint", "NavPoint"}, nav_id=r["wp_id"], **r)
        for r in _read(d / "rels_sea_lane.csv"):
            self._rel(f"NavPoint:{r['from_id']}", f"NavPoint:{r['to_id']}", "SEA_LANE",
                      distance_nm=float(r["distance_nm"]))
        for r in _read(d / "nodes_weather_zone.csv"):
            self._add("WeatherZone", r["zone_id"], {"WeatherZone"}, zone_id=r["zone_id"], name=r["name"],
                      priority=int(r["priority"]), polygon=_poly(r))
        for r in _read(d / "nodes_forecast.csv"):
            f = self._add("Forecast", r["forecast_id"], {"Forecast"}, **r)
            self._rel(f"WeatherZone:{r['zone_id']}", f, "HAS_FORECAST")
        for r in _read(d / "nodes_reg_zone.csv"):
            self._add("RegZone", r["zone_id"], {"RegZone"}, zone_id=r["zone_id"], name=r["name"],
                      type=r["type"], polygon=_poly(r))
        for r in _read(d / "nodes_regulation.csv"):
            r = {k: (None if v == "" else v) for k, v in r.items()}
            self._add("Regulation", r["reg_id"], {"Regulation"}, **r)
        for r in _read(d / "rels_applies_to.csv"):
            self._rel(f"Regulation:{r['reg_id']}", f"RegZone:{r['zone_id']}", "APPLIES_TO")
        for r in _read(d / "rels_port_in_zone.csv"):
            self._rel(f"NavPoint:{r['port_id']}", f"RegZone:{r['zone_id']}", "LOCATED_IN")
        for r in _read(d / "nodes_route.csv"):
            self._add("Route", r["route_id"], {"Route"}, **r)
        for r in _read(d / "nodes_leg.csv"):
            leg = self._add("Leg", r["leg_id"], {"Leg"}, **r)
            self._rel(f"Route:{r['route_id']}", leg, "HAS_LEG", order=int(r["leg_order"]))
            self._rel(leg, f"NavPoint:{r['from_port']}", "DEPARTS_FROM")
            self._rel(leg, f"NavPoint:{r['to_port']}", "ARRIVES_AT")

    # ---- relations dérivées (équivalent de 03_derive.cypher) --------------
    def _derive(self):
        ships = self._nodes("Ship")
        regs = self._nodes("Regulation")
        ports = self._nodes("Port")
        for s, sp in ships:
            for g, gp in regs:
                if sp["gt"] >= (gp.get("min_gt") or 0):
                    self._rel(s, g, "SUBJECT_TO")
            for p, pp in ports:
                if pp["max_draft_m"] >= sp["draft_m"] * DRAFT_MARGIN and pp["max_length_m"] >= sp["length_m"]:
                    self._rel(s, p, "CAN_CALL", mode=pp["berth_type"])

    # ---- utilitaires -------------------------------------------------------
    def _nodes(self, label: str):
        return [(n, d) for n, d in self.g.nodes(data=True) if label in d["labels"]]

    def _out(self, node: str, rtype: str):
        return [(v, d) for _, v, d in self.g.out_edges(node, data=True) if d["type"] == rtype]

    def _in(self, node: str, rtype: str):
        return [(u, d) for u, _, d in self.g.in_edges(node, data=True) if d["type"] == rtype]

    @staticmethod
    def _props(d: dict) -> dict:
        return {k: v for k, v in d.items() if k != "labels"}

    # ---- requêtes ------------------------------------------------------------
    def ships(self):
        return sorted((self._props(d) for _, d in self._nodes("Ship")), key=lambda x: x["ship_id"])

    def ship(self, ship_id):
        return self._props(self.g.nodes[f"Ship:{ship_id}"])

    def ports(self):
        return sorted((self._props(d) for _, d in self._nodes("Port")), key=lambda x: x["port_id"])

    def compatible_ports(self, ship_id):
        return sorted((self._props(self.g.nodes[p]) for p, _ in self._out(f"Ship:{ship_id}", "CAN_CALL")),
                      key=lambda x: x["port_id"])

    def routes(self):
        return sorted((self._props(d) for _, d in self._nodes("Route")), key=lambda x: x["route_id"])

    def route_legs(self, route_id):
        legs = []
        for leg, rel in self._out(f"Route:{route_id}", "HAS_LEG"):
            p = self._props(self.g.nodes[leg])
            p["from_port"] = self._out(leg, "DEPARTS_FROM")[0][0].split(":", 1)[1]
            p["to_port"] = self._out(leg, "ARRIVES_AT")[0][0].split(":", 1)[1]
            legs.append(p)
        return sorted(legs, key=lambda x: x["leg_order"])

    def nav_graph(self):
        nodes = {d["nav_id"]: (float(d["lat"]), float(d["lon"])) for _, d in self._nodes("NavPoint")}
        edges = [(self.g.nodes[u]["nav_id"], self.g.nodes[v]["nav_id"], d["distance_nm"])
                 for u, v, d in self.g.edges(data=True) if d["type"] == "SEA_LANE"]
        return nodes, edges

    def scenarios(self):
        return sorted({d["scenario"] for _, d in self._nodes("Forecast")})

    def weather_zones(self, scenario):
        out = []
        for z, d in self._nodes("WeatherZone"):
            fc = [self.g.nodes[f] for f, _ in self._out(z, "HAS_FORECAST")
                  if self.g.nodes[f]["scenario"] == scenario]
            if not fc:
                continue
            out.append({"zone_id": d["zone_id"], "name": d["name"], "priority": d["priority"],
                        "polygon": d["polygon"], "hs_m": float(fc[0]["hs_m"]), "wind_kn": float(fc[0]["wind_kn"])})
        return sorted(out, key=lambda z: z["priority"])

    def reg_zones(self):
        out = []
        for z, d in self._nodes("RegZone"):
            regs = [self._props(self.g.nodes[g]) for g, _ in self._in(z, "APPLIES_TO")]
            out.append({"zone_id": d["zone_id"], "name": d["name"], "type": d["type"],
                        "polygon": d["polygon"], "regulations": regs})
        return sorted(out, key=lambda z: z["zone_id"])

    def regulations_for_ship(self, ship_id):
        out = []
        for g, _ in self._out(f"Ship:{ship_id}", "SUBJECT_TO"):
            p = self._props(self.g.nodes[g])
            p["zones"] = sorted(self.g.nodes[z]["zone_id"] for z, _ in self._out(g, "APPLIES_TO"))
            out.append(p)
        return sorted(out, key=lambda x: x["reg_id"])

    def save_route_options(self, leg_id, scenario, options):
        leg = f"Leg:{leg_id}"
        for o in options:
            n = self._add("RouteOption", o["option_id"], {"RouteOption"}, option_id=o["option_id"],
                          scenario=scenario, distance_nm=o["distance_nm"], path=o["path"])
            self._rel(leg, n, "HAS_OPTION")
            for zid, nm in o["weather_nm"].items():
                self._rel(n, f"WeatherZone:{zid}", "CROSSES", distance_nm=nm)
            for zid, nm in o["reg_nm"].items():
                self._rel(n, f"RegZone:{zid}", "CROSSES", distance_nm=nm)

    def save_scenario(self, result):
        n = self._add("Scenario", result["scenario_id"], {"Scenario"},
                      **{k: v for k, v in result.items() if not isinstance(v, (list, dict))})
        self._rel(n, f"Ship:{result['ship_id']}", "FOR_SHIP")
        self._rel(n, f"Route:{result['route_id']}", "FOR_ROUTE")
        for leg in result.get("legs", []):
            self._rel(n, f"Leg:{leg['leg_id']}", "SELECTS", option_id=leg["option_id"], speed_kn=leg["speed_kn"])

    # ---- contrôle d'intégrité ---------------------------------------------
    def integrity_report(self) -> dict:
        issues = []
        for leg, _ in self._nodes("Leg"):
            if len(self._out(leg, "DEPARTS_FROM")) != 1 or len(self._out(leg, "ARRIVES_AT")) != 1:
                issues.append(f"{leg} : DEPARTS_FROM/ARRIVES_AT manquant ou multiple")
            if not self._in(leg, "HAS_LEG"):
                issues.append(f"{leg} : orphelin (aucune Route)")
        for z, _ in self._nodes("WeatherZone"):
            scen = {self.g.nodes[f]["scenario"] for f, _ in self._out(z, "HAS_FORECAST")}
            if scen != set(self.scenarios()):
                issues.append(f"{z} : prévisions manquantes {set(self.scenarios()) - scen}")
        und = nx.Graph()
        nodes, edges = self.nav_graph()
        und.add_nodes_from(nodes)
        und.add_edges_from((a, b) for a, b, _ in edges)
        if not nx.is_connected(und):
            issues.append(f"Graphe de navigation non connexe : {nx.number_connected_components(und)} composantes")
        counts = {lab: len(self._nodes(lab)) for lab in
                  ["Ship", "Port", "Waypoint", "WeatherZone", "Forecast", "RegZone", "Regulation", "Route", "Leg"]}
        rels: dict[str, int] = {}
        for _, _, d in self.g.edges(data=True):
            rels[d["type"]] = rels.get(d["type"], 0) + 1
        return {"nodes": counts, "relationships": rels, "issues": issues}


# ---------------------------------------------------------------------------
# Implémentation Neo4j (driver officiel). Non exécutée dans les tests si aucune
# base n'est joignable : voir tests/test_neo4j_parity.py.
# ---------------------------------------------------------------------------
class Neo4jRepository(Repository):
    def __init__(self, uri: str = "bolt://localhost:7687", user: str = "neo4j", password: str = "password",
                 database: str = "neo4j"):
        from neo4j import GraphDatabase  # import paresseux : dépendance optionnelle
        self.driver = GraphDatabase.driver(uri, auth=(user, password))
        self.database = database

    def close(self):
        self.driver.close()

    def _q(self, cypher: str, **params) -> list[dict]:
        records, _, _ = self.driver.execute_query(cypher, params, database_=self.database)
        return [r.data() for r in records]

    def ships(self):
        return [r["s"] for r in self._q("MATCH (s:Ship) RETURN properties(s) AS s ORDER BY s.ship_id")]

    def ship(self, ship_id):
        return self._q("MATCH (s:Ship {ship_id:$id}) RETURN properties(s) AS s", id=ship_id)[0]["s"]

    def ports(self):
        return [r["p"] for r in self._q("MATCH (p:Port) RETURN properties(p) AS p ORDER BY p.port_id")]

    def compatible_ports(self, ship_id):
        return [r["p"] for r in self._q(
            "MATCH (:Ship {ship_id:$id})-[:CAN_CALL]->(p:Port) RETURN properties(p) AS p ORDER BY p.port_id",
            id=ship_id)]

    def routes(self):
        return [r["r"] for r in self._q("MATCH (r:Route) RETURN properties(r) AS r ORDER BY r.route_id")]

    def route_legs(self, route_id):
        return [r["leg"] for r in self._q(
            """MATCH (:Route {route_id:$id})-[:HAS_LEG]->(l:Leg)-[:DEPARTS_FROM]->(a:Port),
                     (l)-[:ARRIVES_AT]->(b:Port)
               RETURN properties(l){.*, route_id:$id, from_port:a.port_id, to_port:b.port_id} AS leg
               ORDER BY l.leg_order""", id=route_id)]

    def nav_graph(self):
        nodes = {r["id"]: (r["lat"], r["lon"]) for r in self._q(
            "MATCH (n:NavPoint) RETURN n.nav_id AS id, n.lat AS lat, n.lon AS lon")}
        edges = [(r["a"], r["b"], r["d"]) for r in self._q(
            "MATCH (a:NavPoint)-[l:SEA_LANE]->(b:NavPoint) RETURN a.nav_id AS a, b.nav_id AS b, l.distance_nm AS d")]
        return nodes, edges

    def scenarios(self):
        return [r["s"] for r in self._q("MATCH (f:Forecast) RETURN DISTINCT f.scenario AS s ORDER BY s")]

    def weather_zones(self, scenario):
        rows = self._q(
            """MATCH (z:WeatherZone)-[:HAS_FORECAST]->(f:Forecast {scenario:$s})
               RETURN z.zone_id AS zone_id, z.name AS name, z.priority AS priority,
                      z.lats AS lats, z.lons AS lons, f.hs_m AS hs_m, f.wind_kn AS wind_kn
               ORDER BY z.priority""", s=scenario)
        for r in rows:
            r["polygon"] = list(zip(r.pop("lats"), r.pop("lons")))
        return rows

    def reg_zones(self):
        rows = self._q(
            """MATCH (z:RegZone) OPTIONAL MATCH (g:Regulation)-[:APPLIES_TO]->(z)
               RETURN z.zone_id AS zone_id, z.name AS name, z.type AS type, z.lats AS lats, z.lons AS lons,
                      [x IN collect(properties(g)) WHERE x IS NOT NULL] AS regulations
               ORDER BY zone_id""")
        for r in rows:
            r["polygon"] = list(zip(r.pop("lats"), r.pop("lons")))
        return rows

    def regulations_for_ship(self, ship_id):
        return [r["g"] for r in self._q(
            """MATCH (:Ship {ship_id:$id})-[:SUBJECT_TO]->(g:Regulation)
               OPTIONAL MATCH (g)-[:APPLIES_TO]->(z:RegZone)
               WITH g, collect(z.zone_id) AS zones
               RETURN properties(g){.*, zones: zones} AS g ORDER BY g.reg_id""", id=ship_id)]

    def save_route_options(self, leg_id, scenario, options):
        self._q(
            """UNWIND $opts AS o
               MATCH (l:Leg {leg_id:$leg})
               MERGE (r:RouteOption {option_id:o.option_id})
               SET r.scenario=$scen, r.distance_nm=o.distance_nm, r.path=o.path
               MERGE (l)-[:HAS_OPTION]->(r)
               WITH r, o
               UNWIND keys(o.weather_nm) AS zid
               MATCH (z:WeatherZone {zone_id:zid})
               MERGE (r)-[c:CROSSES]->(z) SET c.distance_nm = o.weather_nm[zid]""",
            leg=leg_id, scen=scenario,
            opts=[{"option_id": o["option_id"], "distance_nm": o["distance_nm"], "path": o["path"],
                   "weather_nm": o["weather_nm"]} for o in options])
        self._q(
            """UNWIND $opts AS o
               MATCH (r:RouteOption {option_id:o.option_id})
               UNWIND keys(o.reg_nm) AS zid
               MATCH (z:RegZone {zone_id:zid})
               MERGE (r)-[c:CROSSES]->(z) SET c.distance_nm = o.reg_nm[zid]""",
            opts=[{"option_id": o["option_id"], "reg_nm": o["reg_nm"]} for o in options])

    def save_scenario(self, result):
        scalars = {k: v for k, v in result.items() if not isinstance(v, (list, dict))}
        self._q(
            """MATCH (s:Ship {ship_id:$ship}), (rt:Route {route_id:$route})
               MERGE (sc:Scenario {scenario_id:$props.scenario_id}) SET sc += $props
               MERGE (sc)-[:FOR_SHIP]->(s) MERGE (sc)-[:FOR_ROUTE]->(rt)
               WITH sc UNWIND $legs AS lg
               MATCH (l:Leg {leg_id:lg.leg_id})
               MERGE (sc)-[x:SELECTS]->(l) SET x.option_id = lg.option_id, x.speed_kn = lg.speed_kn""",
            ship=result["ship_id"], route=result["route_id"], props=scalars,
            legs=[{"leg_id": l["leg_id"], "option_id": l["option_id"], "speed_kn": l["speed_kn"]}
                  for l in result.get("legs", [])])


def load_economics(processed_dir: Path = PROCESSED_DIR) -> dict:
    return json.loads((Path(processed_dir) / "economics.json").read_text(encoding="utf-8"))


def load_land(processed_dir: Path = PROCESSED_DIR) -> dict:
    data = json.loads((Path(processed_dir) / "land_check.json").read_text(encoding="utf-8"))
    return {k: [tuple(p) for p in v] for k, v in data.items() if not k.startswith("_")}
