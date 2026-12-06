"""Étape 3 – physique, MILP et vérification indépendante."""
import pytest

from maritime.optimizer import build_problem, solve
from maritime.physics import ShipPerf, evaluate
from maritime.verification import brute_force, check_solution


@pytest.fixture(scope="module")
def aurora(repo):
    return ShipPerf.from_node(repo.ship("AURORA"))


def test_cubic_law(aurora):
    assert aurora.prop_power(aurora.v_ref) == pytest.approx(aurora.p_ref)
    assert aurora.prop_power(2 * 10) / aurora.prop_power(10) == pytest.approx(8.0)


def test_daily_consumption_plausible(aurora):
    # Paquebot ~90 000 GT : 150 à 250 t/j à vitesse de service
    assert 150 < aurora.fuel_rate(21) * 24 < 250


def test_economic_speed_is_minimum_per_nm(aurora):
    v = aurora.most_economic_speed()
    assert aurora.fuel_per_nm(v) < aurora.fuel_per_nm(v - 0.5)
    assert aurora.fuel_per_nm(v) < aurora.fuel_per_nm(v + 0.5)


def test_waves_reduce_max_speed_and_increase_fuel(aurora):
    assert aurora.max_speed(4.5) < aurora.max_speed(0)
    assert aurora.fuel_rate(15, 3) > aurora.fuel_rate(15, 0)


def test_safety_limit_makes_column_infeasible(repo):
    breeze = ShipPerf.from_node(repo.ship("BREEZE"))
    ev = evaluate(breeze, 100, {"Z": 100}, {"Z": 4.5}, {}, 12)
    assert not ev.feasible and "limite" in ev.reason


@pytest.mark.parametrize("scen", ["calme", "mistral", "libeccio"])
def test_full_voyage_optimal_and_feasible(repo, econ, scen):
    p = build_problem(repo, "AURORA", "MEDW7", scen, econ)
    s = solve(p, p.objective_vectors()["cost_eur"])
    assert s.status == "optimal"
    assert check_solution(p, s.z) == []
    assert s.kpis["lateness_h"] < 1e-6


def test_speed_mixing_dominates_discrete(repo, econ):
    pm = build_problem(repo, "AURORA", "MEDW7", "mistral", econ, speed_mixing=True)
    pdis = build_problem(repo, "AURORA", "MEDW7", "mistral", econ, speed_mixing=False)
    sm = solve(pm, pm.objective_vectors()["cost_eur"])
    sd = solve(pdis, pdis.objective_vectors()["cost_eur"])
    assert sm.objective <= sd.objective + 1e-6
    assert pm.n_y < pdis.n_x / 10


@pytest.mark.parametrize("sl,t0", [(slice(0, 3), 0.0), (slice(3, 6), 72.0)])
@pytest.mark.parametrize("scen", ["calme", "mistral"])
@pytest.mark.parametrize("obj", ["cost_eur", "discomfort", "risk"])
def test_milp_equals_brute_force(repo, econ, sl, t0, scen, obj):
    speeds = [float(v) for v in range(10, 24)]
    p = build_problem(repo, "AURORA", "MEDW7", scen, econ, leg_slice=sl, t0=t0, speeds=speeds, speed_mixing=False)
    c = p.objective_vectors()[obj]
    s = solve(p, c)
    bf, _, _ = brute_force(p, c)
    assert s.objective == pytest.approx(bf, rel=1e-6, abs=1e-6)
