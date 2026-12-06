"""Étape 4 – Optimisation multi-objectif.

Trois outils complémentaires :

1. Table des gains (payoff table) : on optimise chaque objectif seul
   (lexicographiquement, pour obtenir un point Pareto-optimal) ; on en déduit
   le point idéal (meilleure valeur de chaque objectif) et une estimation du
   nadir (pire valeur observée dans la table). Ils servent à NORMALISER.
2. Somme pondérée normalisée : min Σ w_k (f_k − idéal_k)/(nadir_k − idéal_k).
   Simple et parlante pour le dashboard (curseurs), mais elle ne trouve que les
   points de l'enveloppe convexe du front.
Ponctualité prioritaire (punctuality_bound) : pour une croisière, le retard
   n'est pas un objectif « échangeable » comme les autres (excursions,
   pilotes, créneaux de quai). On calcule d'abord le retard minimal L* puis on
   impose Σ retard ≤ L* dans toutes les optimisations multi-objectif
   (approche lexicographique). Sans cela, minimiser le CO₂ seul conduit à
   ralentir et à arriver en retard partout.
3. ε-contrainte (augmentée par une 2e passe lexicographique) :
   min f_1  s.c.  f_2 ≤ ε,  ε parcourant [idéal_2, nadir_2].
   Elle trouve AUSSI les points non convexes du front : c'est la méthode de
   référence pour tracer un front de Pareto en MILP.
"""
from __future__ import annotations

import numpy as np

from .optimizer import OBJECTIVES, Solution, VoyageProblem, solve

DEFAULT_OBJS = ["cost_eur", "co2_t", "discomfort", "risk"]


def lexicographic(p: VoyageProblem, primary: str, secondary: list[str], ranges: dict[str, float] | None = None,
                  eps: dict[str, float] | None = None, tol: float = 1e-6, **kw) -> Solution:
    vecs = p.objective_vectors()
    s1 = solve(p, vecs[primary], eps, **kw)
    if s1.status != "optimal":
        return s1
    bound = dict(eps or {})
    bound[primary] = s1.kpis[primary] + tol * max(1.0, abs(s1.kpis[primary]))
    ranges = ranges or {k: max(1.0, abs(s1.kpis[k])) for k in secondary}
    c2 = sum(vecs[k] / max(ranges[k], 1e-9) for k in secondary)
    s2 = solve(p, c2, bound, **kw)
    return s2 if s2.status == "optimal" else s1


def punctuality_bound(p: VoyageProblem, **kw) -> dict[str, float]:
    s = solve(p, p.objective_vectors()["lateness_h"], **kw)
    if s.status != "optimal":
        return {}
    return {"lateness_h": s.kpis["lateness_h"] + 1e-6}


def payoff_table(p: VoyageProblem, objs: list[str] = DEFAULT_OBJS, base_eps: dict | None = None, **kw) -> dict:
    table, sols = {}, {}
    for k in objs:
        s = lexicographic(p, k, [o for o in objs if o != k], eps=base_eps, **kw)
        sols[k] = s
        table[k] = {o: s.kpis[o] for o in objs}
    ideal = {o: min(table[k][o] for k in objs) for o in objs}
    nadir = {o: max(table[k][o] for k in objs) for o in objs}
    return {"table": table, "ideal": ideal, "nadir": nadir, "solutions": sols, "base_eps": dict(base_eps or {})}


def weighted_sum(p: VoyageProblem, weights: dict[str, float], payoff: dict, **kw) -> Solution:
    vecs = p.objective_vectors()
    c = np.zeros(p.n_var)
    for k, w in weights.items():
        if w <= 0:
            continue
        rng = payoff["nadir"][k] - payoff["ideal"][k]
        c += w * vecs[k] / (rng if rng > 1e-9 else 1.0)
    return solve(p, c, payoff.get("base_eps") or None, **kw)


def epsilon_constraint(p: VoyageProblem, primary: str, secondary: str, payoff: dict, n_points: int = 12,
                       **kw) -> list[Solution]:
    lo, hi = payoff["ideal"][secondary], payoff["nadir"][secondary]
    if hi - lo < 1e-9:
        return [payoff["solutions"][primary]]
    pts = []
    for eps in np.linspace(hi, lo, n_points):
        bound = dict(payoff.get("base_eps", {}))
        bound[secondary] = float(eps) + 1e-6 * max(1, abs(eps))
        s = lexicographic(p, primary, [secondary], eps=bound, **kw)
        if s.status == "optimal":
            pts.append(s)
    return non_dominated(pts, [primary, secondary])


def dominates(a: dict, b: dict, objs: list[str], tol: float = 1e-6) -> bool:
    le = all(a[o] <= b[o] + tol * max(1, abs(b[o])) for o in objs)
    lt = any(a[o] < b[o] - tol * max(1, abs(b[o])) for o in objs)
    return le and lt


def non_dominated(sols: list[Solution], objs: list[str]) -> list[Solution]:
    keep = []
    for s in sols:
        if any(dominates(o.kpis, s.kpis, objs) for o in sols if o is not s):
            continue
        if any(all(abs(s.kpis[o] - k.kpis[o]) <= 1e-6 * max(1, abs(k.kpis[o])) for o in objs) for k in keep):
            continue  # doublon
        keep.append(s)
    return sorted(keep, key=lambda s: s.kpis[objs[0]])


def correlation(sols: list[Solution], a: str, b: str) -> float:
    xa = np.array([s.kpis[a] for s in sols])
    xb = np.array([s.kpis[b] for s in sols])
    if xa.std() < 1e-12 or xb.std() < 1e-12:
        return float("nan")
    return float(np.corrcoef(xa, xb)[0, 1])


__all__ = ["payoff_table", "weighted_sum", "epsilon_constraint", "non_dominated", "dominates", "lexicographic",
           "correlation", "punctuality_bound", "knee_point", "OBJECTIVES", "DEFAULT_OBJS"]


def knee_point(front: list[Solution], a: str, b: str) -> Solution | None:
    """Point « coude » : le plus éloigné (en coordonnées normalisées) de la droite
    joignant les deux extrémités du front. C'est souvent le meilleur compromis
    à proposer en premier au décideur."""
    if len(front) < 3:
        return front[0] if front else None
    xa = np.array([s.kpis[a] for s in front]); xb = np.array([s.kpis[b] for s in front])
    na = (xa - xa.min()) / max(np.ptp(xa), 1e-12); nb = (xb - xb.min()) / max(np.ptp(xb), 1e-12)
    p1, p2 = np.array([na[0], nb[0]]), np.array([na[-1], nb[-1]])
    u = p2 - p1
    d = np.abs(u[0] * (nb - p1[1]) - u[1] * (na - p1[0])) / max(np.linalg.norm(u), 1e-12)
    return front[int(np.argmax(d))]
