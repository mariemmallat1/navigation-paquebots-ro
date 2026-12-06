"""Exécute les 5 étapes de bout en bout et produit un rapport de vérification chiffré.

    python scripts/run_pipeline.py

Sorties : results/verification_report.md, results/*.json, results/figures/*.png
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import pandas as pd  # noqa: E402

from maritime import RESULTS_DIR  # noqa: E402
from maritime.dataset import build_processed  # noqa: E402
from maritime.optimizer import build_problem, solve  # noqa: E402
from maritime.pareto import (dominates, epsilon_constraint, payoff_table,  # noqa: E402
                             punctuality_bound)
from maritime.reporting import plot_fuel_curve, plot_map, plot_pareto, plot_timeline  # noqa: E402
from maritime.repository import InMemoryRepository, load_economics, load_land  # noqa: E402
from maritime.routing import annotate_weather, build_nav_graph, candidate_routes, land_violations  # noqa: E402
from maritime.service import PRESETS, clock, compare, pareto_front, run_scenario  # noqa: E402
from maritime.verification import brute_force, check_solution  # noqa: E402

FIG = RESULTS_DIR / "figures"
FIG.mkdir(parents=True, exist_ok=True)
report: list[str] = ["# Rapport de vérification – pipeline complet", ""]
status: dict[str, bool] = {}


def section(t):
    report.extend(["", f"## {t}", ""]); print(f"\n=== {t}")


def line(t=""):
    report.append(t); print(t)


def table(df: pd.DataFrame):
    report.append(df.to_markdown(index=False)); report.append(""); print(df.to_string(index=False))


def check(name, ok):
    status[name] = bool(ok); line(f"- {'✅' if ok else '❌'} {name}")


# ============================================================ ÉTAPE 1
section("Étape 1 – Données et graphe de connaissances")
counts = build_processed()
repo = InMemoryRepository()
econ = load_economics()
integ = repo.integrity_report()
table(pd.DataFrame([{"label": k, "nœuds": v} for k, v in integ["nodes"].items()]))
table(pd.DataFrame([{"relation": k, "nombre": v} for k, v in integ["relationships"].items()]))
check("Intégrité du graphe (legs complets, prévisions par scénario, graphe de navigation connexe)",
      not integ["issues"])
land = load_land()
nodes, edges = repo.nav_graph()
g = build_nav_graph(nodes, edges)
n_opt = n_bad = 0
for scen in repo.scenarios():
    wz = repo.weather_zones(scen); annotate_weather(g, wz)
    for r in repo.routes():
        for leg in repo.route_legs(r["route_id"]):
            for o in candidate_routes(g, leg, wz, repo.reg_zones(), scen, econ["k_candidate_routes"]):
                n_opt += 1; n_bad += bool(land_violations(o["points"], land))
line(f"{n_opt} routes candidates générées (3 scénarios × 2 croisières).")
check("Aucune route candidate ne traverse une île (contrôle géométrique)", n_bad == 0)

# ============================================================ ÉTAPE 2
section("Étape 2 – Requêtes sur le graphe et conformité")
rows = []
for s in repo.ships():
    ok = {p["port_id"] for p in repo.compatible_ports(s["ship_id"])}
    rows.append({"navire": s["name"], "ports compatibles": len(ok),
                 "incompatibles": ", ".join(p["port_id"] for p in repo.ports() if p["port_id"] not in ok) or "—"})
table(pd.DataFrame(rows))
feas = repo.itinerary_feasibility("RIVIERA5", "TITAN")
check("Q3 : l'Oasis of the Seas (361,8 m) est refusé à Villefranche, Portofino, Livourne et Ajaccio (≤ 330 m)",
      [l["to_ok"] for l in feas] == [False, False, False, False, True])
check("Q2 : le navire d'expédition (160 m) accède aux 10 ports, Portofino refusé au MSC Musica (293,83 m > 200 m)",
      len(repo.compatible_ports("BREEZE")) == 10 and "ITPFO" not in {p["port_id"] for p in repo.compatible_ports("AURORA")})
regs = {g["reg_id"] for g in repo.regulations_for_ship("AURORA")}
check("Q5 : le MSC Musica (92 409 GT) est soumise à l'ECA, à l'EU ETS et à la PSSA",
      {"MARPOL_VI_ECA", "EU_ETS_MARITIME", "NWMED_PSSA_VSR"} <= regs)

# ============================================================ ÉTAPE 3
section("Étape 3 – Modèle MILP mono-objectif (coût minimal)")
sols = {}
rows = []
for scen in repo.scenarios():
    p = build_problem(repo, "AURORA", "MEDW7", scen, econ)
    s = solve(p, p.objective_vectors()["cost_eur"])
    sols[scen] = (p, s)
    errs = check_solution(p, s.z)
    rows.append({"météo": scen, "statut": s.status, "colonnes": p.n_x, "binaires": p.n_y,
                 "temps (s)": round(s.solve_time_s, 2), "coût mer (k€)": round(s.kpis["cost_eur"] / 1000, 1),
                 "carburant total (t)": round(s.kpis["fuel_total_t"], 1), "retard (h)": round(s.kpis["lateness_h"], 3),
                 "violations": len(errs)})
table(pd.DataFrame(rows))
check("Les 3 scénarios sont résolus à l'optimum sans violation de contrainte",
      all(r["statut"] == "optimal" and r["violations"] == 0 for r in rows))

line("")
line("Détail du plan à coût minimal, météo « mistral » :")
p, s = sols["mistral"]
table(pd.DataFrame([{"étape": l["leg_id"], "route": l["route_label"], "nm": l["distance_nm"],
                     "vitesse (nd)": round(l["speed_kn"], 2),
                     "mélange": ", ".join(f"{v} nd {f:.0%}" for v, f in l["speed_mix"].items()),
                     "départ": clock(l["departure_h"]), "arrivée": clock(l["arrival_h"]),
                     "attente (h)": l["wait_h"], "carburant (t)": l["fuel_t"]} for l in s.legs]))
adj = all(len(l["speed_mix"]) <= 2 and (len(l["speed_mix"]) < 2 or
          abs(float(list(l["speed_mix"])[1]) - float(list(l["speed_mix"])[0]) - econ["speeds_kn"]["step"]) < 1e-9)
          for l in s.legs)
check("Propriété théorique : au plus deux vitesses adjacentes par étape (convexité)", adj)

# discret vs mélange
pd_ = build_problem(repo, "AURORA", "MEDW7", "mistral", econ, speed_mixing=False)
sd = solve(pd_, pd_.objective_vectors()["cost_eur"])
line(f"Formulation discrète : {pd_.n_x} binaires, coût {sd.kpis['cost_eur']:.0f} €, retard {sd.kpis['lateness_h']:.3f} h ; "
     f"mélange de vitesses : {p.n_y} binaires, coût {s.kpis['cost_eur']:.0f} €, retard {s.kpis['lateness_h']:.3f} h.")
check("Le mélange de vitesses (relaxation exacte) est au moins aussi bon que la grille discrète",
      s.objective <= sd.objective + 1e-6)

line("")
line("Vérification d'optimalité par énumération exhaustive (grille 1 nd, mode discret) :")
rows = []
speeds = [float(v) for v in range(10, 24)]
for sl, t0 in [(slice(0, 3), 0.0), (slice(3, 6), 72.0)]:
    for scen in repo.scenarios():
        pp = build_problem(repo, "AURORA", "MEDW7", scen, econ, leg_slice=sl, t0=t0, speeds=speeds, speed_mixing=False)
        for obj in ["cost_eur", "discomfort", "risk"]:
            c = pp.objective_vectors()[obj]
            ms = solve(pp, c); t = time.perf_counter(); bf, _, n = brute_force(pp, c); t = time.perf_counter() - t
            rows.append({"legs": f"{sl.start + 1}-{sl.stop}", "météo": scen, "objectif": obj,
                         "MILP": round(ms.objective, 3), "énumération": round(bf, 3), "combinaisons": n,
                         "écart relatif": abs(ms.objective - bf) / max(1, abs(bf))})
bf_df = pd.DataFrame(rows)
table(bf_df)
check("MILP = énumération exhaustive sur les 18 cas (écart relatif < 1e-6)", (bf_df["écart relatif"] < 1e-6).all())

# ============================================================ ÉTAPE 4
section("Étape 4 – Multi-objectif (météo « mistral »)")
p = sols["mistral"][0]
pb = punctuality_bound(p)
pay = payoff_table(p, base_eps=pb)
line(f"Retard minimal atteignable L* = {pb['lateness_h']:.6f} h (imposé dans toutes les optimisations suivantes).")
table(pd.DataFrame(pay["table"]).T.round(1).reset_index().rename(columns={"index": "objectif minimisé"}))
fronts = {}
for sec in ["discomfort", "risk", "co2_t"]:
    fr = pareto_front(repo, "AURORA", "MEDW7", "mistral", sec, n_points=15)
    fronts[sec] = fr
    pts = fr["points"]
    nd = all(not dominates(a, b, ["cost_eur", sec]) for a in pts for b in pts if a is not b)
    line(f"Front coût / {fr['label']} : {len(pts)} points non dominés.")
    check(f"Non-dominance mutuelle des points du front coût / {sec}", nd)
fd = fronts["discomfort"]["points"]
k = next(p for p in fd if p["is_knee"])
line(f"Coût minimal : {fd[0]['cost_eur']:.0f} € pour {fd[0]['discomfort']:.0f} pax·h d'inconfort ; "
     f"compromis (coude) : {k['cost_eur']:.0f} € (+{100 * (k['cost_eur'] / fd[0]['cost_eur'] - 1):.1f} %) pour "
     f"{k['discomfort']:.0f} pax·h ({100 * (k['discomfort'] / fd[0]['discomfort'] - 1):.0f} %).")
check("Coût et CO₂ ne sont pas en conflit à carburant fixé (front réduit à 1 point)", len(fronts["co2_t"]["points"]) == 1)
table(pd.DataFrame([{"coût (k€)": round(p_["cost_eur"] / 1000, 1), "inconfort (pax·h)": round(p_["discomfort"]),
                     "route L1": p_["routes"][0], "vitesses (nd)": ", ".join(f"{v:.1f}" for v in p_["speeds"]),
                     "coude": "◀" if p_["is_knee"] else ""} for p_ in fd]))

# ============================================================ ÉTAPE 5
section("Étape 5 – Scénarios comparés (service du dashboard)")
cmp_rows = compare(repo, "AURORA", "MEDW7", repo.scenarios(), list(PRESETS))
table(pd.DataFrame(cmp_rows))
blocked = run_scenario(repo, "TITAN", "RIVIERA5", "calme", PRESETS["Économique"], save=False)
check("Le service refuse un plan infaisable (Oasis of the Seas à Villefranche, 361,8 m > 330 m) avec une alerte bloquante",
      blocked["status"] == "infaisable" and blocked["blocking"])
br = run_scenario(repo, "BREEZE", "MEDW7", "mistral", PRESETS["Économique"], save=False)
check("Sécurité : le navire d'expédition (limite Hs 4 m) ne peut pas traverser le golfe du Lion par mistral (Hs 4,5 m)",
      br["status"] == "infaisable")
best = run_scenario(repo, "AURORA", "MEDW7", "mistral", PRESETS["Équilibré"], save=True)
check("Le scénario est enregistré dans le graphe (Scenario-[:SELECTS]->Leg)",
      repo.integrity_report()["relationships"].get("SELECTS", 0) >= 6)

plot_fuel_curve(repo.ship("AURORA"), FIG / "1_consommation_aurora.png")
plot_map(repo, run_scenario(repo, "AURORA", "MEDW7", "mistral", PRESETS["Économique"], save=False),
         FIG / "2a_carte_mistral_economique.png", "MSC Musica – mistral – stratégie Économique")
plot_map(repo, best, FIG / "2b_carte_mistral_equilibre.png", "MSC Musica – mistral – stratégie Équilibrée")
plot_timeline(best, FIG / "3_chronogramme_mistral_equilibre.png")
plot_pareto(fronts["discomfort"], FIG / "4_pareto_cout_inconfort.png", "Front de Pareto coût / inconfort – mistral")
plot_pareto(fronts["risk"], FIG / "5_pareto_cout_risque.png", "Front de Pareto coût / risque – mistral")
line("Figures écrites dans results/figures/.")

section("Synthèse")
line(f"{sum(status.values())} / {len(status)} vérifications réussies.")
(RESULTS_DIR / "verification_report.md").write_text("\n".join(report), encoding="utf-8")
(RESULTS_DIR / "scenario_mistral_equilibre.json").write_text(
    json.dumps({k: v for k, v in best.items() if k not in ("options",)}, ensure_ascii=False, indent=1, default=str),
    encoding="utf-8")
(RESULTS_DIR / "pareto_mistral.json").write_text(json.dumps(fronts, ensure_ascii=False, indent=1, default=str),
                                                 encoding="utf-8")
sys.exit(0 if all(status.values()) else 1)
