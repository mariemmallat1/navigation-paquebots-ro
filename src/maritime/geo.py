"""Outils géographiques : distances orthodromiques, échantillonnage de routes,
appartenance point-polygone et calcul des distances parcourues par zone.

Convention : toutes les coordonnées sont des couples (lat, lon) en degrés décimaux.
"""
from __future__ import annotations

import math
from typing import Iterable, Sequence

EARTH_RADIUS_NM = 3440.065  # rayon terrestre moyen en milles nautiques

LatLon = tuple[float, float]


def haversine_nm(a: LatLon, b: LatLon) -> float:
    """Distance orthodromique (grand cercle) entre deux points, en milles nautiques."""
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_NM * math.asin(math.sqrt(h))


def path_length_nm(points: Sequence[LatLon]) -> float:
    return sum(haversine_nm(points[i], points[i + 1]) for i in range(len(points) - 1))


def point_in_polygon(pt: LatLon, polygon: Sequence[LatLon]) -> bool:
    """Test du lancer de rayon (ray casting). Suffisant pour des polygones de
    quelques degrés où la projection équirectangulaire locale est acceptable."""
    lat, lon = pt
    inside = False
    n = len(polygon)
    for i in range(n):
        lat1, lon1 = polygon[i]
        lat2, lon2 = polygon[(i + 1) % n]
        if (lat1 > lat) != (lat2 > lat):
            lon_cross = lon1 + (lat - lat1) * (lon2 - lon1) / (lat2 - lat1)
            if lon < lon_cross:
                inside = not inside
    return inside


def sample_path(points: Sequence[LatLon], step_nm: float = 1.0) -> list[tuple[LatLon, float]]:
    """Découpe une polyligne en petits tronçons de longueur <= step_nm.

    Retourne une liste de (point milieu du tronçon, longueur du tronçon en nm).
    L'interpolation linéaire en (lat, lon) est une approximation correcte pour
    des segments de quelques centaines de milles en Méditerranée.
    """
    out: list[tuple[LatLon, float]] = []
    for i in range(len(points) - 1):
        a, b = points[i], points[i + 1]
        seg = haversine_nm(a, b)
        if seg == 0:
            continue
        n = max(1, math.ceil(seg / step_nm))
        for k in range(n):
            f = (k + 0.5) / n
            mid = (a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1]))
            out.append((mid, seg / n))
    return out


def zone_crossings(points: Sequence[LatLon], zones: Iterable[dict], step_nm: float = 1.0,
                   exclusive: bool = True) -> dict[str, float]:
    """Distance (nm) parcourue dans chaque zone.

    exclusive=True : les zones forment une partition par ordre de priorité
    (zones météo). exclusive=False : une même portion peut appartenir à
    plusieurs zones (zones réglementaires superposées).
    """
    zones = sorted(zones, key=lambda z: z.get("priority", 0))
    result: dict[str, float] = {}
    for mid, length in sample_path(points, step_nm):
        for z in zones:
            if point_in_polygon(mid, z["polygon"]):
                result[z["zone_id"]] = result.get(z["zone_id"], 0.0) + length
                if exclusive:
                    break
    return {k: round(v, 3) for k, v in result.items()}
