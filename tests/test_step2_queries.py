"""Étape 2 – requêtes métier et conformité."""
from maritime.compliance import build_context


def test_compatible_ports(repo):
    ids = lambda s: {p["port_id"] for p in repo.compatible_ports(s)}  # noqa: E731
    assert "ITPFO" not in ids("AURORA")          # MSC Musica : 293,83 m > 200 m
    assert "FRAJA" in ids("AURORA")              # tirant d'eau réel 7,70 m × 1,1 = 8,47 m ≤ 9,0 m
    assert "ITNAP" in ids("TITAN")               # Naples réel : 388 m et 11,6 m ≥ 9,3 × 1,1
    assert {"FRVLF", "ITPFO", "FRAJA", "ITLIV"}.isdisjoint(ids("TITAN"))   # Oasis : 361,8 m > 330 m
    assert len(ids("BREEZE")) == 10


def test_itinerary_feasibility(repo):
    feas = repo.itinerary_feasibility("MEDW7", "TITAN")
    assert all(l["to_ok"] for l in feas)          # avec les limites réelles, l'Oasis fait tout MEDW7
    feas = repo.itinerary_feasibility("RIVIERA5", "TITAN")
    assert [l["to_ok"] for l in feas] == [False, False, False, False, True]


def test_regulations_by_tonnage(repo):
    regs = {g["reg_id"] for g in repo.regulations_for_ship("AURORA")}
    assert {"MARPOL_VI_ECA", "EU_ETS_MARITIME", "NWMED_PSSA_VSR", "BONIF_STRAIT", "EU_BERTH_SULPHUR"} == regs


def test_all_ports_in_med_eca(repo):
    for z in repo.reg_zones():
        if z["zone_id"] == "RZ_MED_ECA":
            assert any(r["reg_id"] == "MARPOL_VI_ECA" for r in z["regulations"])


def test_compliance_context(repo, econ):
    ctx = build_context(repo, "AURORA", "MEDW7", econ)
    assert not ctx.blocking
    assert all(v == 1.0 for v in ctx.ets_coverage.values())    # tous les ports sont dans l'UE
    assert ctx.pssa_speed == 13.0
    titan = build_context(repo, "TITAN", "MEDW7", econ)
    assert not titan.blocking
    riviera = build_context(repo, "TITAN", "RIVIERA5", econ)
    assert riviera.blocking and any("Villefranche" in a.message for a in riviera.blocking)
    assert any(a.category == "soufre" and "scrubber" in a.message for a in titan.alerts)


def test_sulphur_violation_without_scrubber(repo, econ):
    import copy
    e = copy.deepcopy(econ)
    e["fuel"]["MGO"]["sulphur_pct"] = 0.5          # carburant non conforme
    ctx = build_context(repo, "AURORA", "MEDW7", e)
    assert any(a.category == "soufre" and a.level == "bloquant" for a in ctx.alerts)
