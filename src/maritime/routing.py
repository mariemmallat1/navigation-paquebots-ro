"""Étape 2/3 – Génération des routes candidates par étape (leg) avec NetworkX.

Architecture à deux niveaux (classique en routage maritime) :
  1. NetworkX génère pour chaque leg un petit ensemble de chemins candidats
     dans le graphe des couloirs de navigation (SEA_LANE) :
       - les k plus courts chemins en distance (Yen, shortest_simple_paths) ;
       - le chemin le plus court en « distance pondérée météo » pour le
         scénario courant (pénalise les zones à forte houle).
  2. Le modèle MILP (optimizer.py) choisit UNE route et UNE vitesse par leg en
     tenant compte des fenêtres horaires, de la consommation, du confort…

Cette décomposition garde le MILP petit (quelques centaines de binaires) tout
en laissant au routage la richesse géographique du graphe.
"""
from __future__ import annotations

from itertools import islice

import networkx as nx

from .geo import haversine_nm, path_length_nm, point_in_polygon, sample_path, zone_crossings


def build_nav_graph(nodes: dict[str, tuple[float, float]], edges: list[tuple[str, str, float]]) -> nx.Graph:
    g = nx.Graph()
    for nid, (lat, lon) in nodes.items():
        g.add_node(nid, lat=lat, lon=lon)
    for a, b, d in edges:
        g.add_edge(a, b, distance_nm=float(d))
    return g


def annotate_weather(g: nx.Graph, weather_zones: list[dict], alpha: float = 0.15, hs_ref: float = 1.5) -> None:
    """Ajoute à chaque arête un poids météo : nm × (1 + alpha·max(0, Hs−hs_ref)²)."""
    hs = {z["zone_id"]: z["hs_m"] for z in weather_zones}
    for a, b, d in g.edges(data=True):
        pts = [(g.nodes[a]["lat"], g.nodes[a]["lon"]), (g.nodes[b]["lat"], g.nodes[b]["lon"])]
        cross = zone_crossings(pts, weather_zones, step_nm=2.0, exclusive=True)
        d["weather_cost"] = sum(nm * (1 + alpha * max(0.0, hs[z] - hs_ref) ** 2) for z, nm in cross.items())


def _path_points(g: nx.Graph, path: list[str]) -> list[tuple[float, float]]:
    return [(g.nodes[n]["lat"], g.nodes[n]["lon"]) for n in path]


def candidate_routes(g: nx.Graph, leg: dict, weather_zones: list[dict], reg_zones: list[dict],
                     scenario: str, k: int = 3) -> list[dict]:
    src, dst = leg["from_port"], leg["to_port"]
    paths: list[tuple[str, list[str]]] = []
    for i, p in enumerate(islice(nx.shortest_simple_paths(g, src, dst, weight="distance_nm"), k)):
        paths.append(("plus courte" if i == 0 else f"alternative {i}", p))
    wpath = nx.shortest_path(g, src, dst, weight="weather_cost")
    paths.append(("optimale météo", wpath))

    seen, options = set(), []
    for label, p in paths:
        key = tuple(p)
        if key in seen:
            # même chemin trouvé par deux critères : on fusionne l'étiquette
            for o in options:
                if tuple(o["path"]) == key and label not in o["label"]:
                    o["label"] += f" + {label}"
            continue
        seen.add(key)
        pts = _path_points(g, p)
        dist = path_length_nm(pts)
        # chemin quasi identique à un candidat déjà retenu (< 1 % d'écart) : inutile pour le MILP
        if any(abs(o["distance_nm"] - dist) < 0.01 * dist and o["label"] != "optimale météo"
               and label != "optimale météo" for o in options):
            continue
        options.append({
            "option_id": f"{leg['leg_id']}_{scenario}_R{len(options) + 1}",
            "label": label,
            "path": p,
            "points": pts,
            "distance_nm": round(dist, 2),
            "weather_nm": zone_crossings(pts, weather_zones, step_nm=1.0, exclusive=True),
            "reg_nm": zone_crossings(pts, reg_zones, step_nm=1.0, exclusive=False),
        })
    return options


def land_violations(points: list[tuple[float, float]], land: dict[str, list[tuple[float, float]]],
                    skip_nm: float = 3.0) -> list[str]:
    """Contrôle de vraisemblance : un échantillon de route tombe-t-il dans une île ?
    Les skip_nm premiers et derniers milles (approches portuaires) sont ignorés."""
    samples = sample_path(points, 0.5)
    total = sum(l for _, l in samples)
    hits, run = [], 0.0
    for mid, l in samples:
        run += l
        if run < skip_nm or run > total - skip_nm:
            continue
        for name, poly in land.items():
            if point_in_polygon(mid, poly):
                hits.append(f"{name} @ {mid[0]:.2f},{mid[1]:.2f}")
    return hits


__all__ = ["build_nav_graph", "annotate_weather", "candidate_routes", "land_violations", "haversine_nm"]
