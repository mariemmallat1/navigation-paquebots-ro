"""Étape 1 – données, géométrie et graphe."""
import pytest

from maritime.geo import haversine_nm, point_in_polygon, zone_crossings
from maritime.repository import load_land
from maritime.routing import annotate_weather, build_nav_graph, candidate_routes, land_violations


def test_haversine_reference():
    # Barcelone – Marseille : environ 185 nm à vol d'oiseau
    assert 180 < haversine_nm((41.345, 2.165), (43.33, 5.34)) < 195
    # 1° de latitude = 60 nm
    assert haversine_nm((40, 5), (41, 5)) == pytest.approx(60.0, rel=2e-3)


def test_point_in_polygon():
    sq = [(0, 0), (0, 1), (1, 1), (1, 0)]
    assert point_in_polygon((0.5, 0.5), sq)
    assert not point_in_polygon((1.5, 0.5), sq)


def test_zone_crossings_partition_sums_to_length(repo):
    wz = repo.weather_zones("calme")
    pts = [(41.345, 2.165), (43.33, 5.34)]
    cross = zone_crossings(pts, wz, exclusive=True)
    assert sum(cross.values()) == pytest.approx(haversine_nm(*pts), rel=1e-3)


def test_integrity(repo):
    rep = repo.integrity_report()
    assert rep["issues"] == []
    assert rep["nodes"]["Leg"] == 11 and rep["nodes"]["Ship"] == 3
    assert rep["relationships"]["DEPARTS_FROM"] == rep["relationships"]["ARRIVES_AT"] == 11


def test_every_weather_zone_has_every_scenario(repo):
    for scen in repo.scenarios():
        assert len(repo.weather_zones(scen)) == 9


@pytest.mark.parametrize("scen", ["calme", "mistral", "libeccio"])
def test_candidate_routes_avoid_islands(repo, econ, scen):
    land = load_land()
    nodes, edges = repo.nav_graph()
    g = build_nav_graph(nodes, edges)
    wz = repo.weather_zones(scen)
    annotate_weather(g, wz)
    for r in repo.routes():
        for leg in repo.route_legs(r["route_id"]):
            opts = candidate_routes(g, leg, wz, repo.reg_zones(), scen, econ["k_candidate_routes"])
            assert opts, leg["leg_id"]
            for o in opts:
                assert o["path"][0] == leg["from_port"] and o["path"][-1] == leg["to_port"]
                assert o["distance_nm"] >= leg["gc_distance_nm"] - 1e-6   # jamais plus court que l'orthodromie
                assert land_violations(o["points"], land) == []
