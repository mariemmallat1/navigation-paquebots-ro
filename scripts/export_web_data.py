"""Exporte les données du graphe (et les routes candidates NetworkX) pour le dashboard web autonome.

    python scripts/export_web_data.py   ->  results/web_data.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from maritime import RESULTS_DIR  # noqa: E402
from maritime.repository import InMemoryRepository, load_economics, load_land  # noqa: E402
from maritime.routing import annotate_weather, build_nav_graph, candidate_routes  # noqa: E402


def r4(x):
    return round(float(x), 4)


def main() -> dict:
    repo = InMemoryRepository()
    econ = load_economics()
    nodes, edges = repo.nav_graph()
    g = build_nav_graph(nodes, edges)
    rz = repo.reg_zones()
    out = {
        "economics": econ,
        "ships": repo.ships(),
        "ports": repo.ports(),
        "compatible": {s["ship_id"]: [p["port_id"] for p in repo.compatible_ports(s["ship_id"])] for s in repo.ships()},
        "regulations": {s["ship_id"]: repo.regulations_for_ship(s["ship_id"]) for s in repo.ships()},
        "routes": [{**r, "legs": repo.route_legs(r["route_id"])} for r in repo.routes()],
        "scenarios": repo.scenarios(),
        "weather_zones": [],
        "reg_zones": [{"zone_id": z["zone_id"], "name": z["name"], "type": z["type"],
                       "polygon": [[r4(a), r4(b)] for a, b in z["polygon"]]} for z in rz],
        "nav": {"nodes": {k: [r4(v[0]), r4(v[1])] for k, v in nodes.items()},
                "edges": [[a, b, r4(d)] for a, b, d in edges]},
        "land": {k: [[r4(a), r4(b)] for a, b in v] for k, v in load_land().items()},
        "options": {},
    }
    zones_by_id = {}
    for scen in out["scenarios"]:
        for z in repo.weather_zones(scen):
            e = zones_by_id.setdefault(z["zone_id"], {"zone_id": z["zone_id"], "name": z["name"],
                                                     "priority": z["priority"],
                                                     "polygon": [[r4(a), r4(b)] for a, b in z["polygon"]],
                                                     "hs": {}, "wind": {}})
            e["hs"][scen] = z["hs_m"]
            e["wind"][scen] = z["wind_kn"]
    out["weather_zones"] = sorted(zones_by_id.values(), key=lambda z: z["priority"])
    for scen in out["scenarios"]:
        wz = repo.weather_zones(scen)
        annotate_weather(g, wz)
        for r in out["routes"]:
            for leg in r["legs"]:
                opts = candidate_routes(g, leg, wz, rz, scen, econ["k_candidate_routes"])
                out["options"][f"{leg['leg_id']}|{scen}"] = [
                    {"option_id": o["option_id"], "label": o["label"], "path": o["path"],
                     "distance_nm": o["distance_nm"],
                     "weather_nm": {k: r4(v) for k, v in o["weather_nm"].items()},
                     "reg_nm": {k: r4(v) for k, v in o["reg_nm"].items()}} for o in opts]
    return out


if __name__ == "__main__":
    data = main()
    path = RESULTS_DIR / "web_data.json"
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(path, path.stat().st_size, "octets")
