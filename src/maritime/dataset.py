"""Étape 1 – Préparation des données.

Transforme les données brutes (data/raw) en fichiers nœuds / relations
(data/processed) directement chargeables :
  * dans Neo4j via LOAD CSV (neo4j/02_load.cypher) ;
  * dans le graphe en mémoire NetworkX (repository.InMemoryRepository).

Les deux back-ends lisent EXACTEMENT les mêmes fichiers : c'est ce qui garantit
que les tests exécutés en mémoire valent aussi pour Neo4j.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from . import PROCESSED_DIR, RAW_DIR
from .geo import haversine_nm, point_in_polygon


def _read_csv(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})


def _poly_cols(polygon: list[list[float]]) -> dict:
    return {"lats": ";".join(str(p[0]) for p in polygon),
            "lons": ";".join(str(p[1]) for p in polygon)}


def build_processed(raw_dir: Path = RAW_DIR, out_dir: Path = PROCESSED_DIR) -> dict[str, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    ships = _read_csv(raw_dir / "ships.csv")
    ports = _read_csv(raw_dir / "ports.csv")
    wps = _read_csv(raw_dir / "waypoints.csv")
    lanes = _read_csv(raw_dir / "sea_lanes.csv")
    itins = _read_csv(raw_dir / "itineraries.csv")
    zones = json.loads((raw_dir / "zones.json").read_text(encoding="utf-8"))

    # --- Nœuds Ship / Port / Waypoint ------------------------------------
    _write_csv(out_dir / "nodes_ship.csv", ships, list(ships[0].keys()))
    _write_csv(out_dir / "nodes_port.csv", ports, list(ports[0].keys()))
    _write_csv(out_dir / "nodes_waypoint.csv", wps, list(wps[0].keys()))

    # --- Relations SEA_LANE (graphe de navigation) -------------------------
    coords = {p["port_id"]: (float(p["lat"]), float(p["lon"])) for p in ports}
    coords.update({w["wp_id"]: (float(w["lat"]), float(w["lon"])) for w in wps})
    lane_rows = []
    for ln in lanes:
        a, b = ln["from_id"], ln["to_id"]
        if a not in coords or b not in coords:
            raise ValueError(f"SEA_LANE vers un nœud inconnu : {a} -> {b}")
        lane_rows.append({"from_id": a, "to_id": b,
                          "distance_nm": round(haversine_nm(coords[a], coords[b]), 3)})
    _write_csv(out_dir / "rels_sea_lane.csv", lane_rows, ["from_id", "to_id", "distance_nm"])

    # --- Zones météo + prévisions par scénario ----------------------------
    wz_rows, fc_rows = [], []
    for z in zones["weather_zones"]:
        wz_rows.append({"zone_id": z["zone_id"], "name": z["name"], "priority": z["priority"],
                        **_poly_cols(z["polygon"])})
        for scen, fc in z["forecasts"].items():
            fc_rows.append({"forecast_id": f"{z['zone_id']}__{scen}", "zone_id": z["zone_id"],
                            "scenario": scen, "hs_m": fc["hs_m"], "wind_kn": fc["wind_kn"]})
    _write_csv(out_dir / "nodes_weather_zone.csv", wz_rows, ["zone_id", "name", "priority", "lats", "lons"])
    _write_csv(out_dir / "nodes_forecast.csv", fc_rows,
               ["forecast_id", "zone_id", "scenario", "hs_m", "wind_kn"])

    # --- Zones réglementaires, réglementations, APPLIES_TO -----------------
    rz_rows = [{"zone_id": z["zone_id"], "name": z["name"], "type": z["type"], **_poly_cols(z["polygon"])}
               for z in zones["reg_zones"]]
    _write_csv(out_dir / "nodes_reg_zone.csv", rz_rows, ["zone_id", "name", "type", "lats", "lons"])
    reg_fields = ["reg_id", "name", "kind", "sulphur_max_pct", "speed_max_kn", "coverage_intra_eu",
                  "coverage_extra_eu", "risk_weight", "min_gt", "mandatory", "source"]
    reg_rows, app_rows = [], []
    for r in zones["regulations"]:
        reg_rows.append({k: (str(r[k]).lower() if isinstance(r.get(k), bool) else r.get(k, ""))
                         for k in reg_fields})
        app_rows += [{"reg_id": r["reg_id"], "zone_id": zid} for zid in r["zones"]]
    _write_csv(out_dir / "nodes_regulation.csv", reg_rows, reg_fields)
    _write_csv(out_dir / "rels_applies_to.csv", app_rows, ["reg_id", "zone_id"])

    # --- Port LOCATED_IN zone réglementaire (calcul géométrique) ----------
    loc_rows = []
    for p in ports:
        for z in zones["reg_zones"]:
            if point_in_polygon((float(p["lat"]), float(p["lon"])), z["polygon"]):
                loc_rows.append({"port_id": p["port_id"], "zone_id": z["zone_id"]})
    _write_csv(out_dir / "rels_port_in_zone.csv", loc_rows, ["port_id", "zone_id"])

    # --- Route (croisière) et Leg ------------------------------------------
    routes = {}
    leg_rows = []
    for it in itins:
        routes[it["itinerary_id"]] = {"route_id": it["itinerary_id"], "name": it["name"]}
        leg_rows.append({
            "leg_id": f"{it['itinerary_id']}_L{it['leg_order']}", "route_id": it["itinerary_id"],
            "leg_order": it["leg_order"], "from_port": it["from_port"], "to_port": it["to_port"],
            "window_open_h": it["window_open_h"], "window_close_h": it["window_close_h"],
            "stay_h": it["stay_h"],
            "gc_distance_nm": round(haversine_nm(coords[it["from_port"]], coords[it["to_port"]]), 3),
        })
    _write_csv(out_dir / "nodes_route.csv", list(routes.values()), ["route_id", "name"])
    _write_csv(out_dir / "nodes_leg.csv", leg_rows, list(leg_rows[0].keys()))

    # Copie des paramètres économiques et du contrôle terre (non chargés dans le graphe)
    (out_dir / "economics.json").write_text((raw_dir / "economics.json").read_text(encoding="utf-8"),
                                            encoding="utf-8")
    (out_dir / "land_check.json").write_text(json.dumps(zones["land_check"], ensure_ascii=False, indent=1),
                                             encoding="utf-8")
    return {"ships": len(ships), "ports": len(ports), "waypoints": len(wps), "sea_lanes": len(lane_rows),
            "weather_zones": len(wz_rows), "forecasts": len(fc_rows), "reg_zones": len(rz_rows),
            "regulations": len(reg_rows), "applies_to": len(app_rows), "port_in_zone": len(loc_rows),
            "routes": len(routes), "legs": len(leg_rows)}


if __name__ == "__main__":
    print(build_processed())
