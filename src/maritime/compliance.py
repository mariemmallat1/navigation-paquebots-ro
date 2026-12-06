"""Étape 2 – Vérification de conformité réglementaire et génération d'alertes.

Le graphe dit QUELLES règles s'appliquent (Ship-[:SUBJECT_TO]->Regulation-
[:APPLIES_TO]->RegZone, Port-[:LOCATED_IN]->RegZone) ; ce module dit si un
plan de navigation les RESPECTE, et transforme les règles en paramètres du
modèle d'optimisation (couverture ETS, limites de vitesse, pénalités).
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Alert:
    level: str      # "bloquant", "attention", "info"
    category: str   # "port", "soufre", "carbone", "vitesse", "météo", "détroit"
    leg_id: str
    message: str


@dataclass
class ComplianceContext:
    ets_coverage: dict[str, float] = field(default_factory=dict)   # leg_id -> part des émissions soumises
    pssa_speed: float | None = None
    strait_weight: float = 0.0
    alerts: list[Alert] = field(default_factory=list)

    @property
    def blocking(self) -> list[Alert]:
        return [a for a in self.alerts if a.level == "bloquant"]


def build_context(repo, ship_id: str, route_id: str, economics: dict) -> ComplianceContext:
    ship = repo.ship(ship_id)
    regs = {g["reg_id"]: g for g in repo.regulations_for_ship(ship_id)}
    ports = {p["port_id"]: p for p in repo.ports()}
    fuel = economics["fuel"][ship["fuel_type"]]
    scrubber = str(ship["scrubber"]).lower() == "true"
    ctx = ComplianceContext()

    for leg in repo.itinerary_feasibility(route_id, ship_id):
        lid = leg["leg_id"]
        sides = ("from", "to") if leg["leg_order"] == 1 else ("to",)  # chaque port n'est signalé qu'une fois
        for side in sides:
            if not leg[f"{side}_ok"]:
                p = ports[leg[f"{side}_port"]]
                why = []
                if p["max_draft_m"] < ship["draft_m"] * 1.10:
                    why.append(f"tirant d'eau {ship['draft_m']} m (+10 %) > {p['max_draft_m']} m")
                if p["max_length_m"] < ship["length_m"]:
                    why.append(f"longueur {ship['length_m']} m > {p['max_length_m']} m")
                ctx.alerts.append(Alert("bloquant", "port", lid, f"{p['name']} inaccessible : {', '.join(why)}"))

        # EU ETS : 100 % si départ ET arrivée dans l'UE/EEE, 50 % sinon
        if "EU_ETS_MARITIME" in regs:
            g = regs["EU_ETS_MARITIME"]
            both_eu = ports[leg["from_port"]]["eu"] and ports[leg["to_port"]]["eu"]
            ctx.ets_coverage[lid] = float(g["coverage_intra_eu"] if both_eu else g["coverage_extra_eu"])
        else:
            ctx.ets_coverage[lid] = 0.0

    # Soufre en ECA et à quai
    for rid in ("MARPOL_VI_ECA", "EU_BERTH_SULPHUR"):
        if rid in regs:
            lim = float(regs[rid]["sulphur_max_pct"])
            if fuel["sulphur_pct"] > lim and not scrubber:
                ctx.alerts.append(Alert("bloquant", "soufre", "*",
                                        f"{regs[rid]['name']} : carburant {ship['fuel_type']} à "
                                        f"{fuel['sulphur_pct']} % S sans scrubber"))
            elif fuel["sulphur_pct"] > lim and scrubber:
                ctx.alerts.append(Alert("info", "soufre", "*",
                                        f"{regs[rid]['name']} : conformité par méthode équivalente (scrubber). "
                                        "Vérifier les interdictions locales de rejets en boucle ouverte."))
    if "NWMED_PSSA_VSR" in regs:
        ctx.pssa_speed = float(regs["NWMED_PSSA_VSR"]["speed_max_kn"])
    if "BONIF_STRAIT" in regs:
        ctx.strait_weight = float(regs["BONIF_STRAIT"]["risk_weight"])
    return ctx


def plan_alerts(solution: dict, ship: dict, hs_by_zone: dict[str, float], zone_names: dict[str, str],
                pssa_speed: float | None) -> list[Alert]:
    """Alertes portant sur un plan optimisé (route + vitesse choisies)."""
    out: list[Alert] = []
    for leg in solution["legs"]:
        for z, nm in leg["weather_nm"].items():
            hs = hs_by_zone[z]
            if nm >= 1 and hs >= 3.0:
                out.append(Alert("attention", "météo", leg["leg_id"],
                                 f"{zone_names.get(z, z)} : Hs {hs} m sur {nm:.0f} nm"))
        pssa = leg["reg_nm"].get("RZ_NWMED_PSSA", 0)
        if pssa_speed and pssa >= 1 and leg["speed_kn"] > pssa_speed:
            out.append(Alert("attention", "vitesse", leg["leg_id"],
                             f"{leg['speed_kn']} nd sur {pssa:.0f} nm de PSSA cétacés (recommandé 10-{pssa_speed:.0f} nd "
                             "si cétacés signalés)"))
        if leg["reg_nm"].get("RZ_BONIF", 0) >= 1:
            out.append(Alert("info", "détroit", leg["leg_id"], "Passage des Bouches de Bonifacio : pilotage recommandé"))
        if leg["lateness_h"] > 1e-6:
            out.append(Alert("attention", "horaire", leg["leg_id"], f"Retard de {leg['lateness_h']:.1f} h à l'arrivée"))
    return out
