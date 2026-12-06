"""Étape 3 – Modèle physique et économique d'un paquebot.

Hypothèses (documentées dans le README) :

* Puissance propulsive (loi de l'Amirauté / loi cubique) avec résistance
  ajoutée par les vagues :
        P_prop(v, Hs) = P_ref · (v / v_ref)³ · (1 + c_aw · Hs²)          [MW]
* Puissance hôtelière constante P_hotel (climatisation, cuisines, éclairage…).
  Sur un paquebot elle représente 20 à 35 % de la puissance totale : c'est
  elle qui fait qu'il n'est PAS toujours rentable de ralentir au maximum.
* Consommation horaire : (P_prop + P_hotel) · SFOC                        [t/h]
  donc consommation sur une distance d :  (P_prop + P_hotel)·SFOC·d / v.
  Minimum par mille à v* = (P_hotel·v_ref³ / (2·P_ref·(1+c·Hs²)))^(1/3).
* Vitesse atteignable limitée par la puissance propulsive maximale :
        v_max(Hs) = v_ref · (P_max / (P_ref·(1+c·Hs²)))^(1/3)
* Sécurité : au-delà de Hs_limit (propre au navire), la zone est interdite.
* CO₂ = carburant × Cf (Cf = 3,206 MGO ; 3,114 HFO, facteurs OMI).
* Inconfort : passagers × heures exposées × max(0, Hs − Hs_seuil)².
  (Proxy simple de l'indice MSI d'O'Hanlon & McCauley, qui dépend de
  l'accélération verticale ; à remplacer par des RAO si disponibles.)
* Risque : nm × max(0, Hs − 2,5)²  +  pénalités réglementaires (détroits,
  excès de vitesse dans la PSSA cétacés).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ShipPerf:
    ship_id: str
    v_ref: float
    p_ref: float
    p_max: float
    p_hotel: float
    sfoc: float
    c_aw: float
    hs_limit: float
    pax: int
    fuel_type: str
    scrubber: bool
    gt: int

    @classmethod
    def from_node(cls, s: dict) -> "ShipPerf":
        return cls(ship_id=s["ship_id"], v_ref=float(s["v_ref_kn"]), p_ref=float(s["p_prop_ref_mw"]),
                   p_max=float(s["p_prop_max_mw"]), p_hotel=float(s["p_hotel_mw"]),
                   sfoc=float(s["sfoc_t_per_mwh"]), c_aw=float(s["c_added_resistance"]),
                   hs_limit=float(s["hs_limit_m"]), pax=int(s["pax"]), fuel_type=str(s["fuel_type"]),
                   scrubber=str(s["scrubber"]).lower() == "true", gt=int(s["gt"]))

    # ---- puissance et vitesse --------------------------------------------
    def weather_factor(self, hs: float) -> float:
        return 1.0 + self.c_aw * hs ** 2

    def prop_power(self, v: float, hs: float = 0.0) -> float:
        return self.p_ref * (v / self.v_ref) ** 3 * self.weather_factor(hs)

    def max_speed(self, hs: float = 0.0) -> float:
        return self.v_ref * (self.p_max / (self.p_ref * self.weather_factor(hs))) ** (1 / 3)

    def fuel_rate(self, v: float, hs: float = 0.0) -> float:
        """Consommation en tonnes par heure de mer."""
        return (self.prop_power(v, hs) + self.p_hotel) * self.sfoc

    def hotel_rate(self) -> float:
        """Consommation au mouillage / en attente (hôtel seul), t/h."""
        return self.p_hotel * self.sfoc

    def fuel_per_nm(self, v: float, hs: float = 0.0) -> float:
        return self.fuel_rate(v, hs) / v

    def most_economic_speed(self, hs: float = 0.0) -> float:
        return (self.p_hotel * self.v_ref ** 3 / (2 * self.p_ref * self.weather_factor(hs))) ** (1 / 3)


@dataclass
class LegEval:
    feasible: bool
    reason: str
    time_h: float
    fuel_t: float
    discomfort: float
    risk: float
    pssa_excess_nm: float


def evaluate(ship: ShipPerf, distance_nm: float, weather_nm: dict[str, float], hs_by_zone: dict[str, float],
             reg_nm: dict[str, float], v: float, *, comfort_thr: float = 1.5, risk_thr: float = 2.5,
             pssa_speed: float | None = 13.0, pssa_mode: str = "soft", strait_weight: float = 3.0) -> LegEval:
    """Évalue un couple (route candidate, vitesse) sur un leg."""
    # 1. Sécurité : zone dont la houle dépasse la limite du navire
    for z, nm in weather_nm.items():
        if nm > 0 and hs_by_zone[z] > ship.hs_limit:
            return LegEval(False, f"Hs {hs_by_zone[z]} m > limite {ship.hs_limit} m ({z})", 0, 0, 0, 0, 0)
    # 2. Vitesse atteignable dans chaque zone
    for z, nm in weather_nm.items():
        if nm > 0 and v > ship.max_speed(hs_by_zone[z]) + 1e-9:
            return LegEval(False, f"{v} nd > v_max {ship.max_speed(hs_by_zone[z]):.1f} nd ({z})", 0, 0, 0, 0, 0)
    pssa_nm = reg_nm.get("RZ_NWMED_PSSA", 0.0)
    if pssa_speed is not None and pssa_mode == "hard" and pssa_nm > 0 and v > pssa_speed + 1e-9:
        return LegEval(False, f"vitesse {v} nd > {pssa_speed} nd en PSSA (mode strict)", 0, 0, 0, 0, 0)

    time_h = distance_nm / v
    fuel = sum(ship.fuel_rate(v, hs_by_zone[z]) * nm / v for z, nm in weather_nm.items())
    # les éventuels milles hors zones météo (ne devrait pas arriver : WZ_OPEN couvre tout)
    covered = sum(weather_nm.values())
    if distance_nm - covered > 0.5:
        fuel += ship.fuel_rate(v, 1.0) * (distance_nm - covered) / v
    discomfort = sum(ship.pax * (nm / v) * max(0.0, hs_by_zone[z] - comfort_thr) ** 2
                     for z, nm in weather_nm.items())
    risk = sum(nm * max(0.0, hs_by_zone[z] - risk_thr) ** 2 for z, nm in weather_nm.items())
    risk += strait_weight * reg_nm.get("RZ_BONIF", 0.0)
    excess = pssa_nm if (pssa_speed is not None and v > pssa_speed) else 0.0
    risk += excess * (v - pssa_speed) / pssa_speed if excess else 0.0
    return LegEval(True, "", time_h, fuel, discomfort, risk, excess)
