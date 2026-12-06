"""Étapes 4 et 5 – multi-objectif et service du dashboard."""
import pytest

from maritime.optimizer import build_problem
from maritime.pareto import dominates, epsilon_constraint, payoff_table, punctuality_bound, weighted_sum
from maritime.service import PRESETS, compare, pareto_front, run_scenario


@pytest.fixture(scope="module")
def mistral(repo, econ):
    p = build_problem(repo, "AURORA", "MEDW7", "mistral", econ)
    pay = payoff_table(p, base_eps=punctuality_bound(p))
    return p, pay


def test_payoff_diagonal_is_ideal(mistral):
    _, pay = mistral
    for k in pay["table"]:
        assert pay["table"][k][k] == pytest.approx(pay["ideal"][k], rel=1e-6)


def test_epsilon_front_is_non_dominated_and_monotone(mistral):
    p, pay = mistral
    front = epsilon_constraint(p, "cost_eur", "discomfort", pay, n_points=10)
    assert len(front) >= 3
    for a in front:
        for b in front:
            if a is not b:
                assert not dominates(a.kpis, b.kpis, ["cost_eur", "discomfort"])
    costs = [s.kpis["cost_eur"] for s in front]
    disc = [s.kpis["discomfort"] for s in front]
    assert costs == sorted(costs) and disc == sorted(disc, reverse=True)


def test_weighted_sum_point_is_not_dominated_by_front(mistral):
    p, pay = mistral
    w = weighted_sum(p, {"cost_eur": 0.5, "discomfort": 0.5}, pay)
    front = epsilon_constraint(p, "cost_eur", "discomfort", pay, n_points=10)
    assert not any(dominates(f.kpis, w.kpis, ["cost_eur", "discomfort"]) for f in front)


def test_cost_and_co2_not_in_conflict(repo):
    fr = pareto_front(repo, "AURORA", "MEDW7", "mistral", "co2_t", n_points=6)
    assert len(fr["points"]) == 1


def test_service_runs_and_saves(repo):
    r = run_scenario(repo, "AURORA", "MEDW7", "libeccio", PRESETS["Équilibré"], save=True, label="TEST_SCEN")
    assert r["status"] == "optimal"
    assert r["kpis"]["cost_total_eur"] > r["kpis"]["cost_eur"]          # consommation à quai incluse
    assert "Scenario:TEST_SCEN" in repo.g


def test_service_blocks_infeasible(repo):
    assert run_scenario(repo, "TITAN", "RIVIERA5", "calme", PRESETS["Économique"], save=False)["status"] == "infaisable"
    assert run_scenario(repo, "BREEZE", "MEDW7", "mistral", PRESETS["Économique"], save=False)["status"] == "infaisable"


def test_compare_table(repo):
    rows = compare(repo, "AURORA", "MEDW7", ["calme", "mistral"], ["Économique", "Équilibré"])
    assert len(rows) == 4 and all(r["statut"] == "optimal" for r in rows)
    eco = next(r for r in rows if r["météo"] == "mistral" and r["stratégie"] == "Économique")
    eq = next(r for r in rows if r["météo"] == "mistral" and r["stratégie"] == "Équilibré")
    assert eq["coût total (k€)"] >= eco["coût total (k€)"] and eq["inconfort (pax·h)"] <= eco["inconfort (pax·h)"]


def test_impossible_schedule_is_reported_not_crashing(repo):
    # vitesses plafonnées à 12 nœuds et aucun retard toléré : les escales ne peuvent pas être tenues
    over = {"speeds_kn": {"min": 10.0, "max": 12.0, "step": 0.5}, "max_lateness_h": 0.0}
    r = run_scenario(repo, "AURORA", "MEDW7", "calme", PRESETS["Équilibré"], over, save=False)
    assert r["status"] == "infaisable"
    assert any("AUCUNE" in m for m in r["infeasible_log"])
