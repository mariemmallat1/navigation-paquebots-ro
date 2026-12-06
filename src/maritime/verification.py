"""Vérifications indépendantes du solveur.

1. brute_force : énumère toutes les combinaisons de colonnes (une par leg) et
   simule le voyage (accostage au plus tôt, attente, retard). Sur une petite
   instance, son optimum doit égaler celui du MILP.
2. check_solution : rejoue une solution du MILP et contrôle chaque contrainte
   (une colonne par leg, enchaînement des temps, fenêtres, retard maximal).
"""
from __future__ import annotations

import itertools

import numpy as np

from .optimizer import VoyageProblem


def simulate(p: VoyageProblem, choice: list[int], weights: np.ndarray) -> float | None:
    """Coût (selon le vecteur weights) d'un choix de colonnes, ou None si infaisable.

    Politique d'accostage : au plus tôt (max(arrivée, ouverture)). Elle est
    optimale car retarder l'accostage n'ajoute que de l'attente et comprime le
    leg suivant (preuve par échange).
    """
    lmax = p.economics["max_lateness_h"]
    dep, val = p.t0, 0.0
    for l, j in enumerate(choice):
        c = p.columns[j]
        leg = p.legs[l]
        arr = dep + c.time_h
        berth = max(arr, float(leg["window_open_h"]))
        late = max(0.0, berth - p.target_h(l))
        if late > lmax + 1e-9:
            return None
        wait = berth - arr
        val += weights[j] + weights[p.idx_W(l)] * wait + weights[p.idx_L(l)] * late
        dep = berth + float(leg["stay_h"])
    return val


def brute_force(p: VoyageProblem, weights: np.ndarray) -> tuple[float, list[int], int]:
    per_leg = [[j for j, c in enumerate(p.columns) if c.leg_idx == l] for l in range(p.n_legs)]
    best, arg, n = float("inf"), [], 0
    for combo in itertools.product(*per_leg):
        n += 1
        v = simulate(p, list(combo), weights)
        if v is not None and v < best:
            best, arg = v, list(combo)
    return best, arg, n


def check_solution(p: VoyageProblem, z: np.ndarray, tol: float = 1e-6) -> list[str]:
    errs = []
    lmax = p.economics["max_lateness_h"]
    for l, leg in enumerate(p.legs):
        sel = [j for j, c in enumerate(p.columns) if c.leg_idx == l and z[j] > 1e-6]
        opts = {p.columns[j].opt_idx for j in sel}
        if len(opts) != 1:
            errs.append(f"{leg['leg_id']} : {len(opts)} routes choisies")
            continue
        if abs(sum(z[j] for j in sel) - 1.0) > 1e-6:
            errs.append(f"{leg['leg_id']} : fractions de vitesse != 1")
        if not p.speed_mixing and len(sel) != 1:
            errs.append(f"{leg['leg_id']} : plusieurs vitesses en mode discret")
        c = max((p.columns[j] for j in sel), key=lambda col: col.speed)
        travel = sum(p.columns[j].time_h * z[j] for j in sel)
        B, W, L = z[p.idx_B(l)], z[p.idx_W(l)], z[p.idx_L(l)]
        dep = p.t0 if l == 0 else z[p.idx_B(l - 1)] + float(p.legs[l - 1]["stay_h"])
        if abs(B - (dep + travel + W)) > 1e-4:
            errs.append(f"{leg['leg_id']} : enchaînement des temps violé")
        if W < -tol:
            errs.append(f"{leg['leg_id']} : attente négative")
        if B < float(leg["window_open_h"]) - tol:
            errs.append(f"{leg['leg_id']} : accostage avant ouverture")
        if B - L > p.target_h(l) + tol:
            errs.append(f"{leg['leg_id']} : retard non comptabilisé")
        if not (-tol <= L <= lmax + tol):
            errs.append(f"{leg['leg_id']} : retard hors bornes")
        if c.speed > p.perf.max_speed(max(p.hs_by_zone[zid] for zid in c.option["weather_nm"])) + 1e-6:
            errs.append(f"{leg['leg_id']} : vitesse non atteignable")
    return errs
