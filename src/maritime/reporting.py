"""Figures de validation (matplotlib) : carte, front de Pareto, profil de vitesse, courbe de consommation."""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Polygon as MplPolygon  # noqa: E402

from .physics import ShipPerf  # noqa: E402


def _hs_color(hs: float):
    cmap = plt.get_cmap("YlOrRd")
    return cmap(min(1.0, max(0.0, (hs - 0.5) / 4.5)))


def plot_map(repo, result: dict, path, title: str = ""):
    fig, ax = plt.subplots(figsize=(11, 7))
    wz = repo.weather_zones(result["weather"])
    for z in sorted(wz, key=lambda z: -z["priority"]):
        if z["zone_id"] == "WZ_OPEN":
            continue
        poly = [(lon, lat) for lat, lon in z["polygon"]]
        ax.add_patch(MplPolygon(poly, closed=True, facecolor=_hs_color(z["hs_m"]), alpha=0.35, edgecolor="grey", lw=0.5))
        cx = sum(p[0] for p in poly) / len(poly); cy = sum(p[1] for p in poly) / len(poly)
        ax.text(cx, cy, f"{z['hs_m']} m", fontsize=8, ha="center", color="#5a2a00")
    for z in repo.reg_zones():
        if z["type"] == "ECA":
            continue
        poly = [(lon, lat) for lat, lon in z["polygon"]]
        ax.add_patch(MplPolygon(poly, closed=True, fill=False, edgecolor="#2b6cb0", lw=1.2, ls="--"))
    nodes, edges = repo.nav_graph()
    for a, b, _ in edges:
        ax.plot([nodes[a][1], nodes[b][1]], [nodes[a][0], nodes[b][0]], color="#bbbbbb", lw=0.6, zorder=1)
    for opts in result.get("options", []):
        for o in opts:
            ax.plot([p[1] for p in o["points"]], [p[0] for p in o["points"]], color="#7f8c8d", lw=1, ls=":", zorder=2)
    for leg in result["legs"]:
        pts = leg["points"]
        ax.plot([p[1] for p in pts], [p[0] for p in pts], color="#0b5394", lw=2.4, zorder=3)
        mid = pts[len(pts) // 2]
        ax.text(mid[1], mid[0] + 0.12, f"{leg['speed_kn']:.1f} nd", fontsize=8, color="#0b5394", zorder=4)
    for p in repo.ports():
        ax.scatter(p["lon"], p["lat"], s=30, color="black", zorder=5)
        ax.text(p["lon"] + 0.08, p["lat"] + 0.08, p["name"], fontsize=8, zorder=5)
    ax.set_xlim(0.5, 15.5); ax.set_ylim(37.8, 45.0); ax.set_aspect(1.3)
    ax.set_xlabel("Longitude"); ax.set_ylabel("Latitude")
    ax.set_title(title or f"{result['ship_id']} – {result['route_id']} – météo {result['weather']}")
    ax.plot([], [], color="#0b5394", lw=2.4, label="route optimisée")
    ax.plot([], [], color="#7f8c8d", lw=1, ls=":", label="routes candidates")
    ax.plot([], [], color="#2b6cb0", lw=1.2, ls="--", label="zones réglementaires (PSSA, Bonifacio)")
    ax.legend(loc="lower left", fontsize=8)
    fig.tight_layout(); fig.savefig(path, dpi=220); plt.close(fig)


def plot_pareto(front: dict, path, title: str = ""):
    sec = front["secondary"]
    pts = front["points"]
    fig, ax = plt.subplots(figsize=(7, 5))
    xs = [p["cost_eur"] / 1000 for p in pts]; ys = [p[sec] for p in pts]
    ax.plot(xs, ys, "-o", color="#0b5394")
    for p in pts:
        if p["is_knee"]:
            ax.scatter(p["cost_eur"] / 1000, p[sec], s=160, facecolor="none", edgecolor="#c0392b", lw=2,
                       label="point coude (compromis)")
    ax.set_xlabel("Coût de mer (k€, carburant + EU ETS)"); ax.set_ylabel(front["label"])
    ax.set_title(title or f"Front de Pareto coût / {front['label']}")
    ax.grid(alpha=0.3); ax.legend()
    fig.tight_layout(); fig.savefig(path, dpi=220); plt.close(fig)


def plot_timeline(result: dict, path, clock=None):
    fig, ax = plt.subplots(figsize=(11, 3.6))
    for i, leg in enumerate(result["legs"]):
        ax.barh(i, leg["sea_time_h"], left=leg["departure_h"], color="#0b5394")
        if leg["wait_h"] > 0.01:
            ax.barh(i, leg["wait_h"], left=leg["arrival_h"], color="#f1c40f")
        stay = leg.get("stay_h", 0)
        o, c = leg["window"]
        ax.plot([o, c], [i, i], color="#27ae60", lw=6, alpha=0.5)
        if stay:
            ax.barh(i, stay, left=leg["berth_h"], color="#cccccc")
        ax.text(leg["berth_h"] + stay + 0.5, i, f"{leg['to_port']}  {leg['speed_kn']:.1f} nd", va="center", fontsize=8)
    ax.set_yticks(range(len(result["legs"]))); ax.set_yticklabels([l["leg_id"] for l in result["legs"]])
    ax.invert_yaxis(); ax.set_xlabel("Heures depuis le départ (t0 = samedi 18:00)")
    ax.set_title("Chronogramme : navigation (bleu), attente (jaune), fenêtre d'arrivée (vert), escale (gris)")
    ax.grid(axis="x", alpha=0.3)
    fig.tight_layout(); fig.savefig(path, dpi=220); plt.close(fig)


def plot_fuel_curve(ship: dict, path):
    perf = ShipPerf.from_node(ship)
    vs = [v / 4 for v in range(32, 4 * int(perf.max_speed()) + 1)]
    fig, ax1 = plt.subplots(figsize=(7, 4.5))
    for hs, col in [(0.0, "#27ae60"), (2.5, "#f39c12"), (4.5, "#c0392b")]:
        ok = [v for v in vs if v <= perf.max_speed(hs)]
        ax1.plot(ok, [perf.fuel_per_nm(v, hs) for v in ok], color=col, label=f"Hs = {hs} m")
    ax1.axvline(perf.most_economic_speed(), color="grey", ls="--", lw=1)
    ax1.text(perf.most_economic_speed() + 0.2, ax1.get_ylim()[1] * 0.95, "v* (min t/nm)", fontsize=8)
    ax1.set_xlabel("Vitesse (nœuds)"); ax1.set_ylabel("Carburant par mille (t/nm)")
    ax1.set_title(f"{ship['name']} : consommation par mille (propulsion + hôtel)")
    ax1.grid(alpha=0.3); ax1.legend()
    fig.tight_layout(); fig.savefig(path, dpi=220); plt.close(fig)
