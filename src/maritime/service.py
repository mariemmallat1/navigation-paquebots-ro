"""Étape 5 – Couche de service entre le graphe, les solveurs et le dashboard.

Le dashboard n'appelle QUE ces fonctions : il ne connaît ni Cypher ni HiGHS.
Cela permet de tester toute la logique sans interface graphique.
"""
from __future__ import annotations

import copy
import os
from datetime import datetime, timedelta

from .compliance import Alert, plan_alerts
from .optimizer import OBJ_LABELS, build_problem, solve
from .pareto import epsilon_constraint, knee_point, payoff_table, punctuality_bound, weighted_sum
from .repository import InMemoryRepository, Neo4jRepository, Repository, load_economics

T0 = datetime(2026, 5, 2, 18, 0)  # samedi 18:00 : origine des temps de l'itinéraire MEDW7

PRESETS = {
    "Économique": {"cost_eur": 1.0},
    "Équilibré": {"cost_eur": 0.5, "discomfort": 0.3, "risk": 0.2},
    "Confort passagers": {"cost_eur": 0.3, "discomfort": 0.6, "risk": 0.1},
    "Sécurité": {"cost_eur": 0.3, "discomfort": 0.2, "risk": 0.5},
    "Bas carbone": {"co2_t": 0.8, "cost_eur": 0.2},
}


def get_repository(backend: str | None = None) -> Repository:
    """backend = 'neo4j' (variables NEO4J_URI / NEO4J_USER / NEO4J_PASSWORD) ou 'memory'."""
    backend = backend or os.environ.get("MARITIME_BACKEND", "memory")
    if backend == "neo4j":
        return Neo4jRepository(os.environ.get("NEO4J_URI", "bolt://localhost:7687"),
                               os.environ.get("NEO4J_USER", "neo4j"), os.environ.get("NEO4J_PASSWORD", "password"))
    return InMemoryRepository()


def economics_with(overrides: dict | None = None) -> dict:
    e = copy.deepcopy(load_economics())
    for k, v in (overrides or {}).items():
        if k == "fuel_price_mgo":
            e["fuel"]["MGO"]["price_eur_t"] = v
        elif k == "fuel_price_hfo":
            e["fuel"]["HFO"]["price_eur_t"] = v
        else:
            e[k] = v
    return e


JOURS = ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"]


def clock(h: float) -> str:
    d = T0 + timedelta(hours=h)
    return f"{JOURS[d.weekday()]} {d:%d %H:%M}"


def _plan_fields(p, pay: dict, sol) -> dict:
    """Champs communs d'un plan optimisé (utilisés par run_scenario et pareto_plans)."""
    alerts: list[Alert] = plan_alerts(sol.to_dict(), p.ship, p.hs_by_zone, p.zone_names, p.ctx.pssa_speed)
    return {
        "status": sol.status, "kpis": sol.kpis, "legs": sol.legs, "solve_time_s": sol.solve_time_s,
        "solver": sol.solver, "alerts": [a.__dict__ for a in alerts],
        "payoff": {k: v for k, v in pay.items() if k != "solutions"},
        "berth_fuel_t": p.berth_fuel_t, "hs_by_zone": p.hs_by_zone, "zone_names": p.zone_names,
        "options": [[{k: o[k] for k in ("option_id", "label", "points", "distance_nm")} for o in opts]
                    for opts in p.options],
    }


def run_scenario(repo: Repository, ship_id: str, route_id: str, weather: str, weights: dict[str, float],
                 econ_overrides: dict | None = None, save: bool = True, label: str | None = None) -> dict:
    e = economics_with(econ_overrides)
    p = build_problem(repo, ship_id, route_id, weather, e, persist_options=save)
    out = {"ship_id": ship_id, "route_id": route_id, "weather": weather, "weights": weights,
           "blocking": [a.__dict__ for a in p.ctx.blocking], "compliance": [a.__dict__ for a in p.ctx.alerts],
           "n_columns": p.n_x, "n_binaries": p.n_y if p.speed_mixing else p.n_x, "infeasible_log": p.infeasible_log}
    if p.ctx.blocking or any("AUCUNE" in m for m in p.infeasible_log):
        out["status"] = "infaisable"
        return out
    pb = punctuality_bound(p)
    if not pb:  # aucun horaire tenable, même avec le retard maximal autorisé
        out["status"] = "infaisable"
        out["infeasible_log"] = p.infeasible_log + ["AUCUNE solution : fenêtres horaires impossibles à tenir"]
        return out
    pay = payoff_table(p, base_eps=pb)
    sol = weighted_sum(p, weights, pay)
    out.update(_plan_fields(p, pay, sol))
    if save and sol.status == "optimal":
        sid = label or f"{ship_id}_{route_id}_{weather}_{'_'.join(f'{k}{v:g}' for k, v in sorted(weights.items()))}"
        repo.save_scenario({
            "scenario_id": sid, "ship_id": ship_id, "route_id": route_id, "weather": weather,
            "objective": str(weights), "cost_eur": sol.kpis["cost_total_eur"], "fuel_t": sol.kpis["fuel_total_t"],
            "co2_t": sol.kpis["co2_total_t"], "discomfort": sol.kpis["discomfort"], "risk": sol.kpis["risk"],
            "total_lateness_h": sol.kpis["lateness_h"], "legs": sol.legs})
        out["scenario_id"] = sid
    return out


def pareto_front(repo: Repository, ship_id: str, route_id: str, weather: str, secondary: str = "discomfort",
                 n_points: int = 12, econ_overrides: dict | None = None) -> dict:
    e = economics_with(econ_overrides)
    p = build_problem(repo, ship_id, route_id, weather, e)
    pay = payoff_table(p, base_eps=punctuality_bound(p))
    front = epsilon_constraint(p, "cost_eur", secondary, pay, n_points=n_points)
    knee = knee_point(front, "cost_eur", secondary)
    return {"points": [{"cost_eur": s.kpis["cost_eur"], secondary: s.kpis[secondary], "co2_t": s.kpis["co2_t"],
                        "speeds": [l["speed_kn"] for l in s.legs], "routes": [l["route_label"] for l in s.legs],
                        "is_knee": s is knee} for s in front],
            "secondary": secondary, "label": OBJ_LABELS[secondary],
            "payoff": {k: v for k, v in pay.items() if k != "solutions"}}


def pareto_plans(repo: Repository, ship_id: str, route_id: str, weather: str, secondary: str = "discomfort",
                 n_points: int = 12, econ_overrides: dict | None = None) -> list[dict]:
    """Front de Pareto coût / secondaire, chaque point étant un plan complet (même forme que run_scenario)."""
    e = economics_with(econ_overrides)
    p = build_problem(repo, ship_id, route_id, weather, e)
    if p.ctx.blocking or any("AUCUNE" in m for m in p.infeasible_log):
        return []
    pb = punctuality_bound(p)
    if not pb:
        return []
    pay = payoff_table(p, base_eps=pb)
    front = epsilon_constraint(p, "cost_eur", secondary, pay, n_points=n_points)
    knee = knee_point(front, "cost_eur", secondary)
    out = []
    for i, s in enumerate(front):
        d = {"ship_id": ship_id, "route_id": route_id, "weather": weather, "weights": {},
             "blocking": [], "compliance": [a.__dict__ for a in p.ctx.alerts], "n_columns": p.n_x,
             "n_binaries": p.n_y if p.speed_mixing else p.n_x, "infeasible_log": p.infeasible_log,
             "pareto_index": i, "is_knee": s is knee, "secondary": secondary}
        d.update(_plan_fields(p, pay, s))
        out.append(d)
    return out


def compare(repo: Repository, ship_id: str, route_id: str, weathers: list[str], presets: list[str],
            econ_overrides: dict | None = None) -> list[dict]:
    rows = []
    for w in weathers:
        for name in presets:
            r = run_scenario(repo, ship_id, route_id, w, PRESETS[name], econ_overrides, save=False)
            if r["status"] != "optimal":
                rows.append({"météo": w, "stratégie": name, "statut": r["status"]})
                continue
            k = r["kpis"]
            rows.append({"météo": w, "stratégie": name, "statut": r["status"],
                         "coût total (k€)": round(k["cost_total_eur"] / 1000, 1),
                         "carburant (t)": round(k["fuel_total_t"], 1), "CO₂ (t)": round(k["co2_total_t"], 1),
                         "inconfort (pax·h)": round(k["discomfort"]), "risque": round(k["risk"], 1),
                         "retard (h)": round(k["lateness_h"], 2), "alertes": len(r["alerts"])})
    return rows
