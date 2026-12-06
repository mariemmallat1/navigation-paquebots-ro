"""Étape 3 – Modèle d'optimisation (MILP) : choix d'une route et d'une vitesse par leg.

Formulation
-----------
Ensembles
    L        legs de la croisière, dans l'ordre (l = 1..n)
    J_l      colonnes du leg l = couples (route candidate r, vitesse s) FAISABLES
             (sécurité Hs, vitesse atteignable, éventuelle limite stricte PSSA)
Paramètres (pré-calculés par physics.evaluate)
    T_j      durée de traversée (h)        F_j  carburant (t)
    D_j      inconfort (pax·h pondérées)   R_j  risque (indice)
    [a_l, b_l] fenêtre d'arrivée au port d'arrivée du leg l ; stay_l escale ; Lmax retard max
Variables
    x_j ∈ {0,1}      colonne j choisie
    B_l ≥ a_l        début d'escale (accostage) au port d'arrivée du leg l
    W_l ≥ 0          attente au mouillage avant accostage
    Λ_l ∈ [0, Lmax]  retard par rapport à la fin de fenêtre
Contraintes
    (C1) Σ_{j∈J_l} x_j = 1                                   ∀ l
    (C2) B_1 − Σ_{j∈J_1} T_j x_j − W_1 = t0
         B_l − B_{l−1} − Σ_{j∈J_l} T_j x_j − W_l = stay_{l−1}  ∀ l ≥ 2
    (C3) B_l − Λ_l ≤ b_l − marge                               ∀ l   (marge horaire de sécurité)
    (Cε) f_k(x, W, Λ) ≤ ε_k  pour les objectifs bornés (méthode ε-contrainte)
Objectifs (tous linéaires)
    carburant  = Σ F_j x_j + h · Σ W_l                    (h = conso hôtel au mouillage)
    CO₂        = Cf · carburant
    coût (€)   = Σ_l (prix + Cf·EUA·cov_l)·(Σ F_j x_j + h W_l) + pénalité · Σ Λ_l
    inconfort  = Σ D_j x_j ;  risque = Σ R_j x_j ;  retard = Σ Λ_l

Option « mélange de vitesses » (speed_mixing=True, par défaut) :
    y_{l,r} ∈ {0,1} choisit la route, x_{l,r,s} ∈ [0,1] est la FRACTION de la
    distance parcourue à la vitesse s :  Σ_s x_{l,r,s} = y_{l,r},  Σ_r y_{l,r} = 1.
    Comme la consommation par mille est convexe en vitesse, l'optimum n'utilise
    que deux vitesses adjacentes : la grille discrète n'introduit plus d'erreur
    (technique classique, cf. Fagerholt, Laporte & Norstad 2010).

Le MILP est résolu par HiGHS (scipy.optimize.milp). Un back-end OR-Tools
CP-SAT (données mises à l'échelle en entiers) est fourni pour les
environnements où OR-Tools est installé.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np

from .compliance import ComplianceContext, build_context
from .physics import ShipPerf, evaluate
from .routing import annotate_weather, build_nav_graph, candidate_routes

OBJECTIVES = ["cost_eur", "fuel_t", "co2_t", "discomfort", "risk", "lateness_h", "sea_time_h"]
OBJ_LABELS = {"cost_eur": "Coût (€)", "fuel_t": "Carburant (t)", "co2_t": "CO₂ (t)",
              "discomfort": "Inconfort (pax·h)", "risk": "Risque (indice)", "lateness_h": "Retard (h)",
              "sea_time_h": "Temps en mer (h)"}


@dataclass
class Column:
    leg_idx: int
    opt_idx: int
    option: dict
    speed: float
    time_h: float
    fuel_t: float
    discomfort: float
    risk: float


@dataclass
class VoyageProblem:
    ship: dict
    perf: ShipPerf
    route_id: str
    scenario: str
    legs: list[dict]
    options: list[list[dict]]
    columns: list[Column]
    ctx: ComplianceContext
    economics: dict
    hs_by_zone: dict[str, float]
    zone_names: dict[str, str]
    t0: float = 0.0
    speed_mixing: bool = True
    infeasible_log: list[str] = field(default_factory=list)
    berth_fuel_t: float = 0.0
    berth_cost_eur: float = 0.0

    # ---- dimensions ------------------------------------------------------
    @property
    def n_x(self) -> int:
        return len(self.columns)

    @property
    def n_legs(self) -> int:
        return len(self.legs)

    @property
    def route_keys(self) -> list[tuple[int, int]]:
        """(leg, option) possédant au moins une colonne : une variable y par clé."""
        if not self.speed_mixing:
            return []
        return sorted({(c.leg_idx, c.opt_idx) for c in self.columns})

    @property
    def n_y(self) -> int:
        return len(self.route_keys)

    def idx_y(self, k): return self.n_x + k
    def idx_B(self, l): return self.n_x + self.n_y + 3 * l
    def idx_W(self, l): return self.n_x + self.n_y + 3 * l + 1
    def idx_L(self, l): return self.n_x + self.n_y + 3 * l + 2

    def target_h(self, l: int) -> float:
        """Heure cible d'arrivée = fin de fenêtre − marge de sécurité horaire."""
        return float(self.legs[l]["window_close_h"]) - float(self.economics.get("schedule_buffer_h", 0.0))

    @property
    def n_var(self) -> int:
        return self.n_x + self.n_y + 3 * self.n_legs

    # ---- vecteurs objectifs --------------------------------------------------
    def objective_vectors(self) -> dict[str, np.ndarray]:
        e = self.economics
        fuel = e["fuel"][self.perf.fuel_type]
        price, cf, eua = fuel["price_eur_t"], fuel["co2_factor"], e["eua_price_eur_t"]
        pen = e["lateness_penalty_eur_h"]
        h = self.perf.hotel_rate()
        v = {k: np.zeros(self.n_var) for k in OBJECTIVES}
        for j, c in enumerate(self.columns):
            cov = self.ctx.ets_coverage.get(self.legs[c.leg_idx]["leg_id"], 0.0)
            v["fuel_t"][j] = c.fuel_t
            v["co2_t"][j] = cf * c.fuel_t
            v["cost_eur"][j] = c.fuel_t * (price + cf * eua * cov)
            v["discomfort"][j] = c.discomfort
            v["risk"][j] = c.risk
            v["sea_time_h"][j] = c.time_h
        for l, leg in enumerate(self.legs):
            cov = self.ctx.ets_coverage.get(leg["leg_id"], 0.0)
            v["fuel_t"][self.idx_W(l)] = h
            v["co2_t"][self.idx_W(l)] = cf * h
            v["cost_eur"][self.idx_W(l)] = h * (price + cf * eua * cov)
            v["cost_eur"][self.idx_L(l)] = pen
            v["lateness_h"][self.idx_L(l)] = 1.0
        return v

    # ---- contraintes linéaires (forme A·z ∈ [lo, hi]) -----------------------
    def constraint_matrix(self):
        rows, lo, hi = [], [], []
        if self.speed_mixing:                                         # (C1) version route + fractions
            keys = self.route_keys
            for l in range(self.n_legs):
                r = np.zeros(self.n_var)
                for k, (kl, _) in enumerate(keys):
                    if kl == l:
                        r[self.idx_y(k)] = 1.0
                rows.append(r); lo.append(1.0); hi.append(1.0)
            for k, (kl, ko) in enumerate(keys):
                r = np.zeros(self.n_var)
                r[self.idx_y(k)] = -1.0
                for j, c in enumerate(self.columns):
                    if c.leg_idx == kl and c.opt_idx == ko:
                        r[j] = 1.0
                rows.append(r); lo.append(0.0); hi.append(0.0)
        else:
            for l in range(self.n_legs):                              # (C1)
                r = np.zeros(self.n_var)
                for j, c in enumerate(self.columns):
                    if c.leg_idx == l:
                        r[j] = 1.0
                rows.append(r); lo.append(1.0); hi.append(1.0)
        for l, leg in enumerate(self.legs):                           # (C2)
            r = np.zeros(self.n_var)
            r[self.idx_B(l)] = 1.0
            r[self.idx_W(l)] = -1.0
            for j, c in enumerate(self.columns):
                if c.leg_idx == l:
                    r[j] = -c.time_h
            if l == 0:
                rhs = self.t0
            else:
                r[self.idx_B(l - 1)] = -1.0
                rhs = float(self.legs[l - 1]["stay_h"])
            rows.append(r); lo.append(rhs); hi.append(rhs)
        for l, leg in enumerate(self.legs):                           # (C3)
            r = np.zeros(self.n_var)
            r[self.idx_B(l)] = 1.0
            r[self.idx_L(l)] = -1.0
            rows.append(r); lo.append(-np.inf); hi.append(self.target_h(l))
        return np.array(rows), np.array(lo), np.array(hi)

    def bounds(self):
        lmax = self.economics["max_lateness_h"]
        lb, ub = np.zeros(self.n_var), np.ones(self.n_var)
        for l, leg in enumerate(self.legs):
            lb[self.idx_B(l)] = float(leg["window_open_h"])
            ub[self.idx_B(l)] = float(leg["window_close_h"]) + lmax
            lb[self.idx_W(l)], ub[self.idx_W(l)] = 0.0, np.inf
            lb[self.idx_L(l)], ub[self.idx_L(l)] = 0.0, lmax
        return lb, ub


# ---------------------------------------------------------------------------
# Construction du problème à partir du graphe
# ---------------------------------------------------------------------------
def speed_grid(economics: dict) -> list[float]:
    s = economics["speeds_kn"]
    n = int(round((s["max"] - s["min"]) / s["step"]))
    return [round(s["min"] + i * s["step"], 3) for i in range(n + 1)]


def build_problem(repo, ship_id: str, route_id: str, scenario: str, economics: dict, *,
                  leg_slice: slice | None = None, t0: float = 0.0, speeds: list[float] | None = None,
                  pssa_mode: str | None = None, persist_options: bool = False,
                  speed_mixing: bool = True) -> VoyageProblem:
    ship = repo.ship(ship_id)
    perf = ShipPerf.from_node(ship)
    ctx = build_context(repo, ship_id, route_id, economics)
    legs = repo.route_legs(route_id)
    if leg_slice is not None:
        legs = legs[leg_slice]
    wz = repo.weather_zones(scenario)
    rz = repo.reg_zones()
    hs = {z["zone_id"]: z["hs_m"] for z in wz}
    names = {z["zone_id"]: z["name"] for z in wz} | {z["zone_id"]: z["name"] for z in rz}
    nodes, edges = repo.nav_graph()
    g = build_nav_graph(nodes, edges)
    annotate_weather(g, wz)
    speeds = speeds or speed_grid(economics)
    mode = pssa_mode or economics.get("pssa_speed_mode", "soft")

    options, columns, log = [], [], []
    for li, leg in enumerate(legs):
        opts = candidate_routes(g, leg, wz, rz, scenario, economics.get("k_candidate_routes", 3))
        if persist_options:
            repo.save_route_options(leg["leg_id"], scenario, opts)
        options.append(opts)
        n_before = len(columns)
        for oi, o in enumerate(opts):
            for v in speeds:
                ev = evaluate(perf, o["distance_nm"], o["weather_nm"], hs, o["reg_nm"], v,
                              comfort_thr=economics["comfort_hs_threshold_m"],
                              risk_thr=economics["risk_hs_threshold_m"],
                              pssa_speed=ctx.pssa_speed, pssa_mode=mode, strait_weight=ctx.strait_weight)
                if ev.feasible:
                    columns.append(Column(li, oi, o, v, ev.time_h, ev.fuel_t, ev.discomfort, ev.risk))
                elif v == speeds[0]:
                    log.append(f"{leg['leg_id']} / {o['label']} : {ev.reason}")
        if len(columns) == n_before:
            log.append(f"{leg['leg_id']} : AUCUNE colonne faisable")

    # Consommation à quai (constante, hors décision) : hôtel sauf si branchement électrique à quai
    ports = {p["port_id"]: p for p in repo.ports()}
    fuel = economics["fuel"][perf.fuel_type]
    berth_fuel = berth_cost = 0.0
    for leg in legs:
        if float(leg["stay_h"]) > 0 and not ports[leg["to_port"]]["shore_power"]:
            f = perf.hotel_rate() * float(leg["stay_h"])
            berth_fuel += f
            berth_cost += f * (fuel["price_eur_t"] + fuel["co2_factor"] * economics["eua_price_eur_t"])
    return VoyageProblem(ship, perf, route_id, scenario, legs, options, columns, ctx, economics, hs, names,
                         t0=t0, speed_mixing=speed_mixing, infeasible_log=log, berth_fuel_t=berth_fuel, berth_cost_eur=berth_cost)


# ---------------------------------------------------------------------------
# Résolution
# ---------------------------------------------------------------------------
@dataclass
class Solution:
    status: str
    objective: float
    kpis: dict[str, float]
    legs: list[dict]
    solve_time_s: float
    solver: str
    z: np.ndarray | None = None

    def to_dict(self) -> dict:
        return {"status": self.status, "objective": self.objective, "kpis": self.kpis, "legs": self.legs,
                "solve_time_s": self.solve_time_s, "solver": self.solver}


def _decode(p: VoyageProblem, z: np.ndarray, solver: str, t: float, obj: float) -> Solution:
    vecs = p.objective_vectors()
    kpis = {k: float(vecs[k] @ z) for k in OBJECTIVES}
    kpis["fuel_total_t"] = kpis["fuel_t"] + p.berth_fuel_t
    cf = p.economics["fuel"][p.perf.fuel_type]["co2_factor"]
    kpis["co2_total_t"] = kpis["fuel_total_t"] * cf
    kpis["cost_total_eur"] = kpis["cost_eur"] + p.berth_cost_eur
    legs, dep = [], p.t0
    for l, leg in enumerate(p.legs):
        js = [j for j, c in enumerate(p.columns) if c.leg_idx == l and z[j] > 1e-6]
        c = max((p.columns[j] for j in js), key=lambda col: z[p.columns.index(col)])
        frac = {float(p.columns[j].speed): float(z[j]) for j in js}
        sea_time = float(sum(p.columns[j].time_h * z[j] for j in js))
        fuel_sea = sum(p.columns[j].fuel_t * z[j] for j in js)
        disc = sum(p.columns[j].discomfort * z[j] for j in js)
        risk = sum(p.columns[j].risk * z[j] for j in js)
        B, W, L = float(z[p.idx_B(l)]), float(z[p.idx_W(l)]), float(z[p.idx_L(l)])
        cov = p.ctx.ets_coverage.get(leg["leg_id"], 0.0)
        legs.append({
            "leg_id": leg["leg_id"], "from_port": leg["from_port"], "to_port": leg["to_port"],
            "option_id": c.option["option_id"], "route_label": c.option["label"], "path": c.option["path"],
            "points": c.option["points"], "distance_nm": c.option["distance_nm"],
            "weather_nm": c.option["weather_nm"], "reg_nm": c.option["reg_nm"],
            "speed_kn": round(c.option["distance_nm"] / sea_time, 3),
            "speed_mix": {f"{v:g}": round(f, 4) for v, f in sorted(frac.items())},
            "max_speed_used_kn": float(max(frac)), "departure_h": round(dep, 3), "arrival_h": round(B - W, 3),
            "berth_h": round(B, 3), "wait_h": round(W, 3), "lateness_h": round(L, 3),
            "window": (float(leg["window_open_h"]), float(leg["window_close_h"])), "stay_h": float(leg["stay_h"]),
            "sea_time_h": round(sea_time, 3), "fuel_t": round(fuel_sea + W * p.perf.hotel_rate(), 3),
            "discomfort": round(disc, 2), "risk": round(risk, 3), "ets_coverage": cov,
        })
        dep = B + float(leg["stay_h"])
    return Solution("optimal", obj, kpis, legs, t, solver, z)


def solve(p: VoyageProblem, c: np.ndarray, eps: dict[str, float] | None = None, *, backend: str = "highs",
          time_limit: float = 60.0) -> Solution:
    """Minimise c·z sous les contraintes du problème et d'éventuelles bornes ε."""
    if backend == "cpsat":
        return solve_cpsat(p, c, eps, time_limit=time_limit)
    from scipy.optimize import Bounds, LinearConstraint, milp

    A, lo, hi = p.constraint_matrix()
    if eps:
        vecs = p.objective_vectors()
        extra = [vecs[k] for k in eps]
        A = np.vstack([A] + extra)
        lo = np.concatenate([lo, np.full(len(extra), -np.inf)])
        hi = np.concatenate([hi, [eps[k] for k in eps]])
    lb, ub = p.bounds()
    integrality = np.zeros(p.n_var)
    if p.speed_mixing:
        integrality[p.n_x: p.n_x + p.n_y] = 1
    else:
        integrality[: p.n_x] = 1
    t = time.perf_counter()
    res = milp(c, constraints=LinearConstraint(A, lo, hi), bounds=Bounds(lb, ub), integrality=integrality,
               options={"time_limit": time_limit, "mip_rel_gap": 1e-6})
    t = time.perf_counter() - t
    if res.status != 0 or res.x is None:
        return Solution("infaisable" if res.status == 2 else f"échec ({res.message})", float("nan"), {}, [], t,
                        "HiGHS")
    z = np.round(res.x, 9)
    if not p.speed_mixing:
        z[: p.n_x] = np.round(z[: p.n_x])
    return _decode(p, z, "HiGHS", t, float(res.fun))


def solve_cpsat(p: VoyageProblem, c: np.ndarray, eps: dict[str, float] | None = None, *,
                time_limit: float = 60.0) -> Solution:
    """Back-end OR-Tools CP-SAT. CP-SAT n'accepte que des entiers : les temps
    sont exprimés en minutes et les coefficients mis à l'échelle."""
    from ortools.sat.python import cp_model

    if p.speed_mixing:
        raise ValueError("CP-SAT ne gère que des variables entières : construire le problème avec speed_mixing=False")
    m = cp_model.CpModel()
    lmax = p.economics["max_lateness_h"]
    x = [m.NewBoolVar(f"x{j}") for j in range(p.n_x)]
    B = [m.NewIntVar(int(60 * float(l["window_open_h"])), int(60 * (float(l["window_close_h"]) + lmax)), f"B{i}")
         for i, l in enumerate(p.legs)]
    W = [m.NewIntVar(0, 60 * 24 * 14, f"W{i}") for i in range(p.n_legs)]
    L = [m.NewIntVar(0, int(60 * lmax), f"L{i}") for i in range(p.n_legs)]
    tmin = [int(round(60 * col.time_h)) for col in p.columns]
    for l in range(p.n_legs):
        js = [j for j, col in enumerate(p.columns) if col.leg_idx == l]
        m.AddExactlyOne(x[j] for j in js)
        travel = sum(tmin[j] * x[j] for j in js)
        if l == 0:
            m.Add(B[0] - travel - W[0] == int(round(60 * p.t0)))
        else:
            m.Add(B[l] - B[l - 1] - travel - W[l] == int(round(60 * float(p.legs[l - 1]["stay_h"]))))
        m.Add(B[l] - L[l] <= int(round(60 * p.target_h(l))))

    def lin(vec: np.ndarray, scale: float):
        # coefficients des variables continues : par heure → par minute
        terms = [int(round(scale * vec[j])) * x[j] for j in range(p.n_x) if vec[j] != 0]
        for l in range(p.n_legs):
            for var, idx in ((W[l], p.idx_W(l)), (L[l], p.idx_L(l))):
                if vec[idx] != 0:
                    terms.append(int(round(scale * vec[idx] / 60.0)) * var)
            if vec[p.idx_B(l)] != 0:
                terms.append(int(round(scale * vec[p.idx_B(l)] / 60.0)) * B[l])
        return sum(terms)

    scale = 1e5 / max(1e-9, float(np.max(np.abs(c))))
    if eps:
        vecs = p.objective_vectors()
        for k, ub in eps.items():
            s = 1e5 / max(1e-9, float(np.max(np.abs(vecs[k]))))
            m.Add(lin(vecs[k], s) <= int(np.floor(s * ub)))
    m.Minimize(lin(c, scale))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.num_workers = 8
    t = time.perf_counter()
    st = solver.Solve(m)
    t = time.perf_counter() - t
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return Solution("infaisable", float("nan"), {}, [], t, "CP-SAT")
    z = np.zeros(p.n_var)
    for j in range(p.n_x):
        z[j] = solver.Value(x[j])
    for l in range(p.n_legs):
        z[p.idx_B(l)] = solver.Value(B[l]) / 60.0
        z[p.idx_W(l)] = solver.Value(W[l]) / 60.0
        z[p.idx_L(l)] = solver.Value(L[l]) / 60.0
    sol = _decode(p, z, "CP-SAT", t, float(c @ z))
    sol.status = "optimal" if st == cp_model.OPTIMAL else "réalisable"
    return sol


def available_backends() -> list[str]:
    out = ["highs"]
    try:
        import ortools  # noqa: F401
        out.append("cpsat")
    except ImportError:
        pass
    return out
