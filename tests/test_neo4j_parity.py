"""Parité Neo4j / mémoire : s'exécute seulement si une base Neo4j chargée est joignable.

    NEO4J_URI=bolt://localhost:7687 NEO4J_PASSWORD=... pytest tests/test_neo4j_parity.py
"""
import os

import pytest

neo4j = pytest.importorskip("neo4j")


@pytest.fixture(scope="module")
def neo():
    if "NEO4J_URI" not in os.environ:
        pytest.skip("NEO4J_URI non défini")
    from maritime.repository import Neo4jRepository
    r = Neo4jRepository(os.environ["NEO4J_URI"], os.environ.get("NEO4J_USER", "neo4j"),
                        os.environ.get("NEO4J_PASSWORD", "password"))
    yield r
    r.close()


def test_same_compatible_ports(repo, neo):
    for s in repo.ships():
        a = [p["port_id"] for p in repo.compatible_ports(s["ship_id"])]
        b = [p["port_id"] for p in neo.compatible_ports(s["ship_id"])]
        assert a == b


def test_same_legs_and_weather(repo, neo):
    assert [l["leg_id"] for l in repo.route_legs("MEDW7")] == [l["leg_id"] for l in neo.route_legs("MEDW7")]
    a = {z["zone_id"]: z["hs_m"] for z in repo.weather_zones("mistral")}
    b = {z["zone_id"]: z["hs_m"] for z in neo.weather_zones("mistral")}
    assert a == b


def test_same_regulations(repo, neo):
    a = {(g["reg_id"], tuple(g["zones"])) for g in repo.regulations_for_ship("AURORA")}
    b = {(g["reg_id"], tuple(sorted(g["zones"]))) for g in neo.regulations_for_ship("AURORA")}
    assert a == b
