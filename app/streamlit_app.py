"""Étape 5 – Tableau de bord d'aide à la navigation (Streamlit), version colorée et interactive.

Lancement (depuis le dossier du projet) :   streamlit run app/streamlit_app.py
Back-end Neo4j : MARITIME_BACKEND=neo4j NEO4J_URI=bolt://localhost:7687 NEO4J_PASSWORD=... streamlit run ...

Interactions :
  * cliquer sur une barre de la chronologie, une ligne du tableau des étapes, une barre de coût
    ou un bouton d'étape  -> l'étape est mise en évidence sur la carte et détaillée ;
  * cliquer sur un point du front de Pareto -> ce plan est adopté et affiché sur la carte ;
  * cliquer sur une case de la matrice de comparaison -> cette météo et cette stratégie sont appliquées.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from maritime.optimizer import OBJ_LABELS  # noqa: E402
from maritime.physics import ShipPerf  # noqa: E402
from maritime.service import (PRESETS, clock, economics_with, get_repository,  # noqa: E402
                              pareto_plans, run_scenario)

st.set_page_config(page_title="Planificateur de traversées", page_icon="🚢", layout="wide")

# ============================================================================ palette
NAVY, OCEAN, TEAL, SAND = "#0B2545", "#1B6CA8", "#0E7C86", "#EBDDBE"
MAGENTA, CORAL, AMBER, GREEN, GREY = "#C2187A", "#E4572E", "#F2A541", "#3BA55C", "#9AA9B8"
LEG_COLORS = ["#1B6CA8", "#0E7C86", "#7B5EA7", "#E07A5F", "#C2187A", "#F2A541", "#3BA55C"]
STRAT_COLORS = {"Économique": OCEAN, "Équilibré": TEAL, "Confort passagers": "#E07A5F",
                "Sécurité": "#7B5EA7", "Bas carbone": GREEN, "Personnalisé": MAGENTA}
HS_SCALE = [(0.0, (220, 235, 247)), (0.5, (107, 164, 214)), (1.0, (11, 37, 69))]
WEATHER_LABEL = {"calme": "☀️ Mer calme", "mistral": "🌬️ Mistral", "libeccio": "🌊 Libeccio"}
VIEWS = ["🗺️ Carte & plan", "📊 Indicateurs & alertes", "🎯 Front de Pareto", "🧮 Comparaison", "🚢 Fiche navire"]
LEVEL = {"bloquant": (CORAL, "⛔ Bloquant"), "attention": (AMBER, "⚠️ Attention"), "info": (OCEAN, "ℹ️ Info")}


def fr(x: float, d: int = 0) -> str:
    """Nombre au format français : espace pour les milliers, virgule décimale."""
    return f"{x:,.{d}f}".replace(",", "\u202f").replace(".", ",")


def hs_color(hs: float, alpha: float = 0.75) -> str:
    t = max(0.0, min(1.0, (hs - 0.5) / 4.0))
    for (t0, c0), (t1, c1) in zip(HS_SCALE, HS_SCALE[1:]):
        if t <= t1:
            f = (t - t0) / (t1 - t0)
            r, g, b = (round(a + f * (b_ - a)) for a, b_ in zip(c0, c1))
            return f"rgba({r},{g},{b},{alpha})"
    return f"rgba(11,37,69,{alpha})"


st.markdown(f"""<style>
.block-container{{padding-top:1.2rem;max-width:1400px}}
.hero{{background:{NAVY};color:#fff;border-radius:16px;padding:22px 28px;margin-bottom:14px}}
.hero h1{{color:#fff;font-size:1.9rem;line-height:1.15;margin:0 0 6px}}
.hero p{{color:#CFE0F2;margin:0;font-size:1rem}}
.hero .tag{{display:inline-block;background:rgba(255,255,255,.12);border-radius:999px;padding:3px 12px;margin:8px 6px 0 0;font-size:.85rem;color:#fff}}
.kpis{{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:10px;margin:4px 0 14px}}
@media(max-width:900px){{.kpis{{grid-template-columns:repeat(2,minmax(0,1fr))}}}}
.kpi{{background:#fff;border-radius:14px;padding:12px 14px;border:1px solid #D7E3EE}}
.kpi .l{{font-size:.82rem;color:#4A5D73;display:flex;gap:6px;align-items:center}}
.kpi .dot{{width:10px;height:10px;border-radius:50%;display:inline-block}}
.kpi .v{{font-size:1.55rem;font-weight:700;color:{NAVY};white-space:nowrap}}
.chip{{display:inline-block;border-radius:999px;padding:1px 9px;font-size:.78rem;font-weight:600}}
.good{{background:#E3F4E8;color:#1E7A3C}}.bad{{background:#FCE6E0;color:#A8341A}}.neutral{{background:#EAF0F6;color:#4A5D73}}
.alert{{border-radius:12px;padding:10px 14px;margin:6px 0;background:#fff;border:1px solid #D7E3EE;display:flex;gap:12px}}
.alert b{{white-space:nowrap}}
.legcard{{background:#fff;border-radius:14px;padding:14px 16px;border:2px solid var(--c)}}
.legcard h4{{margin:0 0 6px;color:var(--c)}}
.port{{display:inline-block;border-radius:999px;padding:4px 12px;margin:3px;font-size:.88rem;border:1px solid}}
</style>""", unsafe_allow_html=True)


# ============================================================================ données en cache
@st.cache_resource
def repo():
    return get_repository()


@st.cache_data(show_spinner="Optimisation en cours…")
def cached_run(ship, route, weather, weights_items, econ_items):
    return run_scenario(repo(), ship, route, weather, dict(weights_items), dict(econ_items), save=False)


@st.cache_data(show_spinner="Calcul du front de Pareto…")
def cached_pareto(ship, route, weather, secondary, n, econ_items):
    return pareto_plans(repo(), ship, route, weather, secondary, n, dict(econ_items))


R = repo()
ships = {s["ship_id"]: s for s in R.ships()}
routes = {r["route_id"]: r for r in R.routes()}
ports = {p["port_id"]: p for p in R.ports()}
scenarios = R.scenarios()
E0 = economics_with()

# ============================================================================ état de session
ss = st.session_state
DEFAULTS = {"ship": "AURORA", "route": "MEDW7", "weather": "mistral" if "mistral" in scenarios else scenarios[0],
            "preset": "Équilibré", "view": VIEWS[0], "leg": None, "sec": "discomfort", "npts": 12,
            "w_cost": 50, "w_co2": 0, "w_disc": 30, "w_risk": 20, "adopted": None,
            "mgo": float(E0["fuel"]["MGO"]["price_eur_t"]), "hfo": float(E0["fuel"]["HFO"]["price_eur_t"]),
            "eua": float(E0["eua_price_eur_t"]), "pen": float(E0["lateness_penalty_eur_h"]),
            "buf": float(E0["schedule_buffer_h"]), "pssa": E0.get("pssa_speed_mode", "soft")}
for k, v in DEFAULTS.items():
    ss.setdefault(k, v)
for k, v in ss.pop("_pending", {}).items():   # valeurs posées par un clic au passage précédent
    ss[k] = v
toast = ss.pop("_toast", None)
if toast:
    st.toast(toast, icon="✅")


def apply(msg: str | None = None, **kw):
    """Change des réglages suite à un clic, puis relance l'application."""
    ss["_pending"] = kw
    if msg:
        ss["_toast"] = msg
    st.rerun()


def new_event(name: str, sig) -> bool:
    """Vrai si la sélection d'un graphique/tableau a changé depuis le dernier passage."""
    key = f"_ev_{name}"
    if sig and sig != ss.get(key):
        ss[key] = sig
        return True
    if not sig:
        ss[key] = None
    return False


def keep(key: str, fallback):
    """Un contrôle segmenté qu'on « dé-clique » revient à sa dernière valeur."""
    if ss.get(key) is None:
        ss[key] = ss.get(f"_last_{key}", fallback)
    ss[f"_last_{key}"] = ss[key]


def reset():
    for k, v in DEFAULTS.items():
        ss[k] = v


def points_of(ev) -> list:
    try:
        return list(ev["selection"]["points"])
    except Exception:
        return []


def rows_of(ev) -> list:
    try:
        return list(ev["selection"]["rows"])
    except Exception:
        return []


# ============================================================================ barre latérale
with st.sidebar:
    st.markdown(f"<h2 style='color:{NAVY};margin-bottom:0'>🚢 Planificateur</h2>"
                "<p style='color:#4A5D73;margin-top:2px'>Graphe de connaissances + optimisation</p>",
                unsafe_allow_html=True)
    st.selectbox("Navire", list(ships), key="ship",
                 format_func=lambda k: f"{ships[k]['name']} · {ships[k]['length_m']} m")
    st.selectbox("Croisière", list(routes), key="route", format_func=lambda k: routes[k]["name"].split(" (")[0])
    with st.expander("💶 Hypothèses économiques et réglementaires"):
        st.number_input("Prix MGO (€/t)", 200.0, 2000.0, step=10.0, key="mgo")
        st.number_input("Prix HFO (€/t)", 200.0, 2000.0, step=10.0, key="hfo")
        st.number_input("Prix du quota CO₂ (€/t)", 0.0, 300.0, step=5.0, key="eua")
        st.number_input("Pénalité de retard (€/h)", 0.0, 200000.0, step=1000.0, key="pen")
        st.slider("Marge horaire de sécurité (h)", 0.0, 2.0, step=0.25, key="buf")
        st.radio("Zone cétacés (13 nœuds)", ["soft", "hard"], key="pssa", horizontal=True,
                 format_func=lambda m: "Recommandation" if m == "soft" else "Obligatoire")
    st.button("↺ Revenir aux valeurs par défaut", on_click=reset)
    st.caption("Navires réels (MSC Musica, Oasis of the Seas) + 1 navire estimé ; prix de novembre 2026 ; "
               "météo estimée (scénarios). Règles réelles : ECA soufre, EU ETS maritime, PSSA cétacés (MEPC.380(80)).")

# ============================================================================ barre de scénario
keep("weather", DEFAULTS["weather"])
keep("preset", DEFAULTS["preset"])
keep("view", VIEWS[0])
c1, c2 = st.columns([2, 5])
with c1:
    st.segmented_control("Météo", scenarios, key="weather", format_func=lambda w: WEATHER_LABEL.get(w, w))
with c2:
    st.segmented_control("Stratégie", list(PRESETS) + ["Personnalisé"], key="preset")
if ss.preset == "Personnalisé":
    cc = st.columns(4)
    for col, (k, lab) in zip(cc, [("w_cost", "💶 Coût"), ("w_co2", "🌿 CO₂"), ("w_disc", "🛋️ Confort"),
                                  ("w_risk", "🛟 Sécurité")]):
        col.slider(lab, 0, 100, step=5, key=k)
    weights = {"cost_eur": ss.w_cost, "co2_t": ss.w_co2, "discomfort": ss.w_disc, "risk": ss.w_risk}
    if sum(weights.values()) == 0:
        weights = {"cost_eur": 1}
else:
    weights = PRESETS[ss.preset]

econ = {"fuel_price_mgo": ss.mgo, "fuel_price_hfo": ss.hfo, "eua_price_eur_t": ss.eua,
        "lateness_penalty_eur_h": ss.pen, "schedule_buffer_h": ss.buf, "pssa_speed_mode": ss.pssa}
econ_items = tuple(sorted(econ.items()))
scen_key = (ss.ship, ss.route, ss.weather, econ_items)

res = cached_run(ss.ship, ss.route, ss.weather, tuple(sorted(weights.items())), econ_items)
base = cached_run(ss.ship, ss.route, ss.weather, (("cost_eur", 1),), econ_items)
plan_label = f"stratégie {ss.preset.lower()}"
if ss.adopted and ss.adopted["key"] == scen_key:
    plans = cached_pareto(ss.ship, ss.route, ss.weather, ss.adopted["sec"], ss.adopted["n"], econ_items)
    if ss.adopted["idx"] < len(plans):
        res = plans[ss.adopted["idx"]]
        plan_label = f"plan n°{ss.adopted['idx'] + 1} du front de Pareto"
elif ss.adopted:
    ss.adopted = None

ship, route = ships[ss.ship], routes[ss.route]
ok = res["status"] == "optimal"

# ============================================================================ bandeau
if not ok:
    msg = (res["blocking"][0]["message"] if res["blocking"] else
           next((m for m in res["infeasible_log"] if "AUCUNE" in m), "aucun plan faisable"))
    finding = f"Croisière impossible : {msg}"
else:
    k, b = res["kpis"], base["kpis"]
    pct = lambda a, c: (a - c) / abs(c) * 100 if c else 0.0  # noqa: E731
    dc = pct(k["cost_total_eur"], b["cost_total_eur"])
    gains = [f"{lab} de {-pct(k[m], b[m]):.0f} %" for m, lab in
             [("discomfort", "l'inconfort"), ("risk", "le risque"), ("co2_t", "le CO₂")] if pct(k[m], b[m]) < -1]
    w = WEATHER_LABEL[ss.weather].split(" ", 1)[1].lower()
    sign = "+" if dc >= 0 else "−"
    if abs(dc) < 0.05:
        finding = f"Par {w}, le plan le moins cher coûte {fr(k['cost_total_eur'] / 1000)} k€ et respecte toutes les escales"
    elif gains:
        finding = f"Par {w}, ce plan coûte {sign}{fr(abs(dc), 1)} % et réduit {' et '.join(gains)}"
    else:
        finding = f"Par {w}, ce plan coûte {sign}{fr(abs(dc), 1)} % sans gain notable sur les autres critères"
st.markdown(f"""<div class="hero"><h1>{finding}</h1>
<p>{ship['name']} · {route['name'].split(' (')[0]} · {plan_label}</p>
<span class="tag">{WEATHER_LABEL[ss.weather]}</span><span class="tag">{ship['fuel_type']}{' + scrubber' if str(ship['scrubber']).lower() == 'true' else ''}</span>
<span class="tag">Zone cétacés : {'obligatoire' if ss.pssa == 'hard' else 'recommandation'}</span></div>""",
            unsafe_allow_html=True)

if ss.adopted and ss.adopted["key"] == scen_key:
    if st.button("↩ Revenir à la stratégie choisie", type="primary"):
        apply("Retour à la stratégie", adopted=None)

# ============================================================================ indicateurs
KPI_DEF = [("cost_total_eur", "Coût total", OCEAN, lambda v: f"{fr(v / 1000)} k€"),
           ("fuel_total_t", "Carburant", TEAL, lambda v: f"{fr(v)} t"),
           ("co2_total_t", "CO₂", GREEN, lambda v: f"{fr(v)} t"),
           ("discomfort", "Inconfort", "#E07A5F", lambda v: f"{fr(v / 1000)} k pax·h"),
           ("risk", "Risque", "#7B5EA7", lambda v: fr(v)),
           ("lateness_h", "Retard", CORAL, lambda v: f"{fr(v, 1)} h")]
cards = []
for key, lab, col, fmt in KPI_DEF:
    if not ok:
        cards.append(f'<div class="kpi"><div class="l"><span class="dot" style="background:{col}"></span>{lab}</div>'
                     f'<div class="v">—</div></div>')
        continue
    v, b_ = res["kpis"][key], base["kpis"][key]
    d = (v - b_) / abs(b_) * 100 if b_ else 0
    chip = ('<span class="chip neutral">= plan économique</span>' if abs(d) < 0.5 or key == "lateness_h"
            else f'<span class="chip {"bad" if d > 0 else "good"}">{d:+.0f} % vs économique</span>')
    cards.append(f'<div class="kpi"><div class="l"><span class="dot" style="background:{col}"></span>{lab}</div>'
                 f'<div class="v">{fmt(v)}</div>{chip}</div>')
st.markdown('<div class="kpis">' + "".join(cards) + "</div>", unsafe_allow_html=True)

st.segmented_control("Vue", VIEWS, key="view", label_visibility="collapsed")
st.divider()


# ============================================================================ outils de dessin
def leg_label(i: int, leg: dict) -> str:
    return f"{i + 1}. {ports[leg['from_port']]['name']} → {ports[leg['to_port']]['name']}"


def draw_map(res: dict, sel: int | None, height: int = 600) -> go.Figure:
    fig = go.Figure()
    for z in R.weather_zones(ss.weather):
        if z["zone_id"] == "WZ_OPEN":
            continue
        lats = [p[0] for p in z["polygon"]] + [z["polygon"][0][0]]
        lons = [p[1] for p in z["polygon"]] + [z["polygon"][0][1]]
        fig.add_trace(go.Scattergeo(lat=lats, lon=lons, mode="lines", fill="toself", fillcolor=hs_color(z["hs_m"], .55),
                                    line=dict(width=0.6, color="rgba(11,37,69,.25)"), hoverinfo="skip", showlegend=False))
        fig.add_trace(go.Scattergeo(lat=[sum(lats[:-1]) / (len(lats) - 1)], lon=[sum(lons[:-1]) / (len(lons) - 1)],
                                    mode="markers", marker=dict(size=14, color="rgba(0,0,0,0)"), showlegend=False,
                                    hovertemplate=f"<b>{z['name']}</b><br>Houle {z['hs_m']} m · vent {z['wind_kn']:.0f} nd<extra></extra>"))
    for z in R.reg_zones():
        if z["type"] == "ECA":
            continue
        lats = [p[0] for p in z["polygon"]] + [z["polygon"][0][0]]
        lons = [p[1] for p in z["polygon"]] + [z["polygon"][0][1]]
        fig.add_trace(go.Scattergeo(lat=lats, lon=lons, mode="lines", name=z["name"].split(" (")[0],
                                    line=dict(width=1.8, color=NAVY, dash="dash"), hoverinfo="name"))
    for opts in res.get("options", []):
        for o in opts:
            fig.add_trace(go.Scattergeo(lat=[p[0] for p in o["points"]], lon=[p[1] for p in o["points"]], mode="lines",
                                        line=dict(width=1, color=GREY, dash="dot"), showlegend=False,
                                        hovertemplate=f"Candidate : {o['label']} · {o['distance_nm']:.0f} nm<extra></extra>"))
    for i, leg in enumerate(res.get("legs", [])):
        col = LEG_COLORS[i % len(LEG_COLORS)]
        faded = sel is not None and sel != i
        pts = leg["points"]
        fig.add_trace(go.Scattergeo(
            lat=[p[0] for p in pts], lon=[p[1] for p in pts], mode="lines", name=leg_label(i, leg),
            line=dict(width=7 if sel == i else 4, color=col), opacity=0.3 if faded else 1,
            hovertemplate=(f"<b>{leg_label(i, leg)}</b><br>{leg['route_label']} · {leg['distance_nm']:.0f} nm"
                           f"<br>{leg['speed_kn']:.1f} nœuds · {leg['fuel_t']:.0f} t<extra></extra>")))
        mid = pts[len(pts) // 2]
        fig.add_trace(go.Scattergeo(lat=[mid[0]], lon=[mid[1]], mode="text", text=[f"<b>{leg['speed_kn']:.1f} nd</b>"],
                                    textfont=dict(color=col, size=13), showlegend=False, hoverinfo="skip",
                                    opacity=0.3 if faded else 1))
    route_legs = R.route_legs(ss.route)
    on_route = {l["from_port"] for l in route_legs} | {l["to_port"] for l in route_legs}
    compat = {p["port_id"] for p in R.compatible_ports(ss.ship)}
    pl = list(ports.values())
    fig.add_trace(go.Scattergeo(
        lat=[p["lat"] for p in pl], lon=[p["lon"] for p in pl], mode="markers+text", name="Ports",
        text=[p["name"] if p["port_id"] in on_route else "" for p in pl], textposition="top right",
        textfont=dict(color=NAVY, size=12),
        marker=dict(size=[11 if p["port_id"] in on_route else 7 for p in pl],
                    color=[NAVY if p["port_id"] in compat else CORAL for p in pl],
                    symbol=["circle" if p["port_id"] in compat else "x" for p in pl], line=dict(width=1.5, color="white")),
        hovertemplate="<b>%{customdata[0]}</b><br>%{customdata[1]}<extra></extra>",
        customdata=[[p["name"], "accessible" if p["port_id"] in compat else "inaccessible à ce navire"] for p in pl]))
    fig.update_geos(projection_type="mercator", lataxis_range=[37.6, 45.2], lonaxis_range=[0.3, 15.8],
                    showland=True, landcolor=SAND, showocean=True, oceancolor="#EEF5FB", showcountries=True,
                    countrycolor="#C9B98F", coastlinecolor="#B8A57A", resolution=50, showlakes=False)
    fig.update_layout(height=height, margin=dict(l=0, r=0, t=0, b=0), paper_bgcolor="rgba(0,0,0,0)",
                      legend=dict(orientation="h", y=-0.02, x=0, font=dict(size=11), bgcolor="rgba(255,255,255,.8)"))
    return fig


def leg_card(i: int, leg: dict):
    col = LEG_COLORS[i % len(LEG_COLORS)]
    worst = max(((z, res["hs_by_zone"][z]) for z, nm in leg["weather_nm"].items() if nm >= 1), key=lambda x: x[1],
                default=(None, 0))
    mix = ", ".join(f"{v} nd : {f:.0%}" for v, f in leg["speed_mix"].items())
    leg_alerts = [a for a in res["alerts"] if a["leg_id"] == leg["leg_id"]]
    st.markdown(f"""<div class="legcard" style="--c:{col}"><h4>{leg_label(i, leg)}</h4>
<b>{leg['route_label']}</b> · {leg['distance_nm']:.0f} nm<br>
Vitesse moyenne <b>{leg['speed_kn']:.1f} nœuds</b> ({mix})<br>
Départ <b>{clock(leg['departure_h'])}</b> · arrivée <b>{clock(leg['arrival_h'])}</b><br>
Fenêtre {clock(leg['window'][0])} – {clock(leg['window'][1])[4:]} · attente {leg['wait_h']:.1f} h · retard {leg['lateness_h']:.1f} h<br>
Carburant <b>{leg['fuel_t']:.0f} t</b> · houle max {worst[1]:.1f} m{f" ({res['zone_names'].get(worst[0], worst[0])})" if worst[0] else ''}
</div>""", unsafe_allow_html=True)
    for a in leg_alerts:
        c, lab = LEVEL[a["level"]]
        st.markdown(f'<div class="alert" style="border-color:{c}"><b style="color:{c}">{lab}</b><span>{a["message"]}</span></div>',
                    unsafe_allow_html=True)


def show_blocked():
    st.error("Aucun plan faisable pour ce navire, cette croisière et cette météo.")
    for a in res["blocking"]:
        st.markdown(f'<div class="alert" style="border-color:{CORAL}"><b style="color:{CORAL}">⛔ {a["leg_id"]}</b>'
                    f'<span>{a["message"]}</span></div>', unsafe_allow_html=True)
    for m in res["infeasible_log"][:8]:
        st.write("• " + m)
    st.info("Essayez un autre navire (le navire d'expédition accède à tous les ports) ou une autre météo.")


# ============================================================================ vue : carte & plan
view = ss.view
if view == VIEWS[0]:
    if not ok:
        show_blocked()
        st.plotly_chart(draw_map({"options": [], "legs": []}, None, 520), width="stretch")
        st.stop()
    legs = res["legs"]
    if ss.leg is not None and ss.leg >= len(legs):
        ss.leg = None
    left, right = st.columns([3, 2])
    with left:
        st.plotly_chart(draw_map(res, ss.leg), width="stretch", key="map")
    with right:
        st.markdown("**Cliquez sur une étape**")
        choice = st.pills("Étape", ["Vue d'ensemble"] + [f"{i + 1}" for i in range(len(legs))],
                          default="Vue d'ensemble" if ss.leg is None else f"{ss.leg + 1}",
                          key=f"legpills_{ss.leg}", label_visibility="collapsed")
        wanted = None if choice in (None, "Vue d'ensemble") else int(choice) - 1
        if wanted != ss.leg:
            apply(None, leg=wanted)
        if ss.leg is None:
            for i, leg in enumerate(legs):
                col = LEG_COLORS[i % len(LEG_COLORS)]
                st.markdown(f"<span style='color:{col};font-weight:700'>●</span> {leg_label(i, leg)} — "
                            f"{leg['speed_kn']:.1f} nd, {leg['fuel_t']:.0f} t", unsafe_allow_html=True)
            st.caption("Couleurs de la mer : plus le bleu est foncé, plus la houle est forte. "
                       "Croix corail : port inaccessible à ce navire.")
        else:
            leg_card(ss.leg, legs[ss.leg])

    st.subheader("Chronologie — cliquez sur une barre")
    tl = go.Figure()
    ys = [leg_label(i, l) for i, l in enumerate(legs)]
    tl.add_trace(go.Bar(y=ys, x=[l["window"][1] - l["window"][0] for l in legs], base=[l["window"][0] for l in legs],
                        orientation="h", name="Fenêtre d'arrivée", marker=dict(color="rgba(59,165,92,.25)",
                        line=dict(color=GREEN, width=2)), width=0.9, hoverinfo="skip"))
    tl.add_trace(go.Bar(y=ys, x=[l["sea_time_h"] for l in legs], base=[l["departure_h"] for l in legs], orientation="h",
                        name="Navigation", width=0.55,
                        marker=dict(color=[LEG_COLORS[i % len(LEG_COLORS)] for i in range(len(legs))],
                                    line=dict(color=[MAGENTA if ss.leg == i else "white" for i in range(len(legs))],
                                              width=[3 if ss.leg == i else 0 for i in range(len(legs))])),
                        customdata=list(range(len(legs))),
                        hovertext=[f"Départ {clock(l['departure_h'])} · arrivée {clock(l['arrival_h'])} · {fr(l['sea_time_h'], 1)} h de mer"
                                   for l in legs],
                        hovertemplate="%{y}<br>%{hovertext}<extra></extra>"))
    tl.add_trace(go.Bar(y=ys, x=[l["wait_h"] for l in legs], base=[l["arrival_h"] for l in legs], orientation="h",
                        name="Attente", marker_color=AMBER, width=0.55, customdata=list(range(len(legs))),
                        hovertemplate="Attente %{x:.1f} h<extra></extra>"))
    tl.add_trace(go.Bar(y=ys, x=[l["stay_h"] for l in legs], base=[l["berth_h"] for l in legs], orientation="h",
                        name="Escale", marker_color="#C9D6E3", width=0.55, customdata=list(range(len(legs))),
                        hovertemplate="Escale %{x:.0f} h<extra></extra>"))
    for d in range(0, 8):
        h = 6 + 24 * d
        tl.add_vline(x=h, line=dict(color="#D7E3EE", width=1))
    tl.update_layout(barmode="overlay", height=300, margin=dict(l=0, r=10, t=10, b=30), clickmode="event+select",
                     xaxis=dict(title="heures depuis le départ (samedi 18:00)", gridcolor="#EEF3F8"),
                     yaxis=dict(autorange="reversed"), plot_bgcolor="white", paper_bgcolor="rgba(0,0,0,0)",
                     legend=dict(orientation="h", y=1.12))
    ev = st.plotly_chart(tl, width="stretch", key="timeline", on_select="rerun", selection_mode="points")
    pts = [p for p in points_of(ev) if p.get("customdata") is not None]
    if new_event("timeline", tuple(p["customdata"] for p in pts)) and pts:
        apply(f"Étape {pts[0]['customdata'] + 1} sélectionnée", leg=int(pts[0]["customdata"]))

    st.subheader("Étapes — cliquez sur une ligne")
    df = pd.DataFrame([{"Étape": leg_label(i, l), "Route": l["route_label"], "Distance (nm)": round(l["distance_nm"]),
                        "Vitesse (nd)": round(l["speed_kn"], 1), "Départ": clock(l["departure_h"]),
                        "Arrivée": clock(l["arrival_h"]), "Attente (h)": round(l["wait_h"], 1),
                        "Retard (h)": round(l["lateness_h"], 1), "Carburant (t)": round(l["fuel_t"], 1)}
                       for i, l in enumerate(legs)])
    ev = st.dataframe(df, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                      key="legtable")
    rows = rows_of(ev)
    if new_event("legtable", tuple(rows)) and rows:
        apply(f"Étape {rows[0] + 1} sélectionnée", leg=int(rows[0]))

# ============================================================================ vue : indicateurs & alertes
elif view == VIEWS[1]:
    if not ok:
        show_blocked()
        st.stop()
    e = economics_with(dict(econ))
    fuel = e["fuel"][ship["fuel_type"]]
    legs = res["legs"]
    left, right = st.columns([3, 2])
    with left:
        st.subheader("D'où vient le coût ? — cliquez sur une étape")
        fuel_cost = [l["fuel_t"] * fuel["price_eur_t"] / 1000 for l in legs]
        ets_cost = [l["fuel_t"] * fuel["co2_factor"] * e["eua_price_eur_t"] * l["ets_coverage"] / 1000 for l in legs]
        late_cost = [l["lateness_h"] * e["lateness_penalty_eur_h"] / 1000 for l in legs]
        xs = [f"{i + 1}. {l['from_port'][2:]}→{l['to_port'][2:]}" for i, l in enumerate(legs)]
        cf = go.Figure()
        for name, vals, col in [("Carburant", fuel_cost, OCEAN), ("Quotas CO₂ (EU ETS)", ets_cost, GREEN),
                                ("Pénalité de retard", late_cost, CORAL)]:
            cf.add_trace(go.Bar(x=xs, y=vals, name=name, marker_color=col, customdata=list(range(len(legs))),
                                hovertemplate="%{x}<br>" + name + " : %{y:.1f} k€<extra></extra>"))
        cf.update_layout(barmode="stack", height=380, yaxis_title="k€", plot_bgcolor="white",
                         margin=dict(l=0, r=0, t=10, b=0), legend=dict(orientation="h", y=1.1),
                         paper_bgcolor="rgba(0,0,0,0)", clickmode="event+select")
        ev = st.plotly_chart(cf, width="stretch", key="costbars", on_select="rerun", selection_mode="points")
        pts = [p for p in points_of(ev) if p.get("customdata") is not None]
        if new_event("costbars", tuple(p["customdata"] for p in pts)) and pts:
            apply(f"Étape {pts[0]['customdata'] + 1} affichée sur la carte", leg=int(pts[0]["customdata"]),
                  view=VIEWS[0])
        st.caption(f"Consommation à quai (hors décision) : {res['berth_fuel_t']:.0f} t. "
                   f"Solveur {res['solver']} · {res['n_binaries']} variables binaires · {res['solve_time_s']:.2f} s.")
    with right:
        st.subheader("Alertes")
        allal = res["compliance"] + res["alerts"]
        cats = sorted({a["category"] for a in allal})
        picked = st.pills("Filtrer", cats, selection_mode="multi", default=cats, key="alertcats_" + "_".join(cats))
        shown = [a for a in allal if a["category"] in (picked or [])]
        order = {"bloquant": 0, "attention": 1, "info": 2}
        if not shown:
            st.success("Aucune alerte pour ce filtre.")
        for a in sorted(shown, key=lambda a: order[a["level"]]):
            c, lab = LEVEL[a["level"]]
            leg = "" if a["leg_id"] == "*" else f"Étape {a['leg_id'].split('_L')[-1]} · "
            st.markdown(f'<div class="alert" style="border-color:{c}"><b style="color:{c}">{lab}</b>'
                        f'<span>{leg}{a["message"]}</span></div>', unsafe_allow_html=True)
    st.subheader("Table des gains — chaque critère optimisé seul")
    pay = pd.DataFrame(res["payoff"]["table"]).T
    pay.index = [OBJ_LABELS[i] for i in pay.index]
    pay.columns = [OBJ_LABELS[c] for c in pay.columns]
    st.dataframe(pay.style.format("{:,.0f}").background_gradient(cmap="YlGnBu", axis=0), width="stretch")
    st.caption("Lecture : chaque ligne est le meilleur plan pour un seul critère. Les lignes « coût » et « CO₂ » "
               "sont identiques : à carburant fixé, ces deux objectifs ne s'opposent pas.")

# ============================================================================ vue : Pareto
elif view == VIEWS[2]:
    if not ok:
        show_blocked()
        st.stop()
    c1, c2 = st.columns([3, 2])
    with c1:
        keep("sec", "discomfort")
        st.segmented_control("Critère mis en balance avec le coût", ["discomfort", "risk", "co2_t"], key="sec",
                             format_func=lambda x: {"discomfort": "🛋️ Inconfort", "risk": "🛟 Risque",
                                                    "co2_t": "🌿 CO₂"}[x])
    with c2:
        st.slider("Nombre de points", 5, 25, key="npts")
    plans = cached_pareto(ss.ship, ss.route, ss.weather, ss.sec, ss.npts, econ_items)
    xs = [p["kpis"]["cost_eur"] / 1000 for p in plans]
    ys = [p["kpis"][ss.sec] for p in plans]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(color="#B9CBDD", width=3), hoverinfo="skip",
                             showlegend=False))
    fig.add_trace(go.Scatter(
        x=xs, y=ys, mode="markers", name="Plans optimaux", customdata=list(range(len(plans))),
        marker=dict(size=18, color=ys, colorscale=[[0, TEAL], [0.5, AMBER], [1, CORAL]], line=dict(color="white", width=2),
                    colorbar=dict(title=dict(text=OBJ_LABELS[ss.sec]), thickness=12)),
        hovertemplate="<b>Plan %{customdata}</b><br>%{x:.1f} k€ · %{y:,.0f}<br>Cliquer pour l'adopter<extra></extra>"))
    kn = [i for i, p in enumerate(plans) if p["is_knee"]]
    if kn and len(plans) > 2:
        fig.add_trace(go.Scatter(x=[xs[kn[0]]], y=[ys[kn[0]]], mode="markers", name="Meilleur compromis",
                                 marker=dict(size=30, symbol="star-open", color=GREEN, line=dict(width=3)),
                                 hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=[res["kpis"]["cost_eur"] / 1000], y=[res["kpis"][ss.sec]], mode="markers",
                             name="Plan affiché", marker=dict(size=22, symbol="diamond-open", color=MAGENTA,
                                                              line=dict(width=4)), hoverinfo="skip"))
    fig.update_layout(height=480, xaxis_title="Coût de mer (k€)", yaxis_title=OBJ_LABELS[ss.sec], plot_bgcolor="white",
                      paper_bgcolor="rgba(0,0,0,0)", margin=dict(l=0, r=0, t=10, b=0), clickmode="event+select",
                      legend=dict(orientation="h", y=1.08), xaxis=dict(gridcolor="#EEF3F8"), yaxis=dict(gridcolor="#EEF3F8"))
    st.markdown("**Cliquez sur un point pour adopter ce plan** : il s'affiche aussitôt sur la carte.")
    ev = st.plotly_chart(fig, width="stretch", key="pareto", on_select="rerun", selection_mode="points")
    pts = [p for p in points_of(ev) if p.get("curve_number") == 1 and p.get("customdata") is not None]
    if new_event("pareto", tuple(p["customdata"] for p in pts)) and pts:
        i = int(pts[0]["customdata"])
        apply(f"Plan n°{i + 1} adopté", adopted={"key": scen_key, "idx": i, "sec": ss.sec, "n": ss.npts},
              view=VIEWS[0], leg=None)
    if len(plans) == 1:
        st.info("Un seul point : ce critère et le coût ne sont pas en conflit ici (le CO₂ suit le carburant).")
    st.dataframe(pd.DataFrame([{"Plan": i + 1, "Coût (k€)": round(x, 1), OBJ_LABELS[ss.sec]: round(y),
                                "Compromis": "⭐" if p["is_knee"] else "",
                                "Vitesses (nd)": ", ".join(f"{l['speed_kn']:.1f}" for l in p["legs"]),
                                "Route étape 1": p["legs"][0]["route_label"]}
                               for i, (x, y, p) in enumerate(zip(xs, ys, plans))]), hide_index=True, width="stretch")

# ============================================================================ vue : comparaison
elif view == VIEWS[3]:
    names = list(PRESETS)
    cells = []
    for w in scenarios:
        b_ = cached_run(ss.ship, ss.route, w, (("cost_eur", 1),), econ_items)
        for n in names:
            r = cached_run(ss.ship, ss.route, w, tuple(sorted(PRESETS[n].items())), econ_items)
            if r["status"] != "optimal":
                cells.append({"w": w, "n": n, "ok": False})
                continue
            k, kb = r["kpis"], b_["kpis"]
            cells.append({"w": w, "n": n, "ok": True, "cost": k["cost_total_eur"] / 1000,
                          "dc": (k["cost_total_eur"] / kb["cost_total_eur"] - 1) * 100,
                          "dd": (k["discomfort"] / kb["discomfort"] - 1) * 100 if kb["discomfort"] else 0.0,
                          "dr": (k["risk"] / kb["risk"] - 1) * 100 if kb["risk"] else 0.0,
                          "disc": k["discomfort"], "risk": k["risk"]})
    st.subheader("Matrice des scénarios — cliquez sur une case pour l'afficher")
    good = [c for c in cells if c["ok"]]
    mx = go.Figure()
    if good:
        mx.add_trace(go.Scatter(
            x=[WEATHER_LABEL[c["w"]] for c in good], y=[c["n"] for c in good], mode="markers+text",
            marker=dict(symbol="square", size=86, color=[c["dc"] for c in good],
                        colorscale=[[0, "#DFF3EF"], [0.5, AMBER], [1, CORAL]], cmin=0,
                        line=dict(color=[MAGENTA if (c["w"], c["n"]) == (ss.weather, ss.preset) else "white" for c in good],
                                  width=[5 if (c["w"], c["n"]) == (ss.weather, ss.preset) else 2 for c in good]),
                        colorbar=dict(title=dict(text="surcoût %"), thickness=12)),
            text=[f"<b>{c['cost']:.0f} k€</b><br>{c['dc']:+.1f} %" for c in good], textfont=dict(color=NAVY, size=12),
            customdata=[[c["w"], c["n"]] for c in good],
            hovertemplate=("<b>%{y} · %{x}</b><br>%{text}<br>Cliquer pour afficher<extra></extra>")))
    bad = [c for c in cells if not c["ok"]]
    if bad:
        mx.add_trace(go.Scatter(x=[WEATHER_LABEL[c["w"]] for c in bad], y=[c["n"] for c in bad], mode="markers+text",
                                marker=dict(symbol="square", size=86, color="#F1F3F5"), text=["impossible"] * len(bad),
                                hoverinfo="skip", showlegend=False))
    mx.update_layout(height=520, plot_bgcolor="white", paper_bgcolor="rgba(0,0,0,0)", margin=dict(l=0, r=0, t=10, b=0),
                     xaxis=dict(side="top", showgrid=False), yaxis=dict(autorange="reversed", showgrid=False),
                     showlegend=False, clickmode="event+select")
    ev = st.plotly_chart(mx, width="stretch", key="matrix", on_select="rerun", selection_mode="points")
    pts = [p for p in points_of(ev) if p.get("customdata")]
    if new_event("matrix", tuple(tuple(p["customdata"]) for p in pts)) and pts:
        w, n = pts[0]["customdata"]
        apply(f"{n} · {WEATHER_LABEL[w]} appliqué", weather=w, preset=n, view=VIEWS[0], leg=None, adopted=None)
    if good:
        st.subheader("Ce que chaque stratégie apporte (par rapport à l'économique)")
        gb = go.Figure()
        for metric, lab in [("dd", "Inconfort"), ("dr", "Risque")]:
            gb.add_trace(go.Bar(x=[f"{c['n']}<br>{WEATHER_LABEL[c['w']]}" for c in good if c["n"] != "Économique"],
                                y=[c[metric] for c in good if c["n"] != "Économique"], name=lab,
                                marker_color="#E07A5F" if metric == "dd" else "#7B5EA7"))
        gb.add_trace(go.Scatter(x=[f"{c['n']}<br>{WEATHER_LABEL[c['w']]}" for c in good if c["n"] != "Économique"],
                                y=[c["dc"] for c in good if c["n"] != "Économique"], name="Surcoût", mode="markers",
                                marker=dict(size=12, color=OCEAN, symbol="diamond")))
        gb.update_layout(barmode="group", height=380, yaxis_title="variation (%)", plot_bgcolor="white",
                         paper_bgcolor="rgba(0,0,0,0)", margin=dict(l=0, r=0, t=10, b=0),
                         legend=dict(orientation="h", y=1.1))
        st.plotly_chart(gb, width="stretch", key="gains")

# ============================================================================ vue : fiche navire
elif view == VIEWS[4]:
    perf = ShipPerf.from_node(ship)
    st.subheader(ship["name"])
    specs = [("Longueur", f"{ship['length_m']} m", OCEAN), ("Tirant d'eau", f"{ship['draft_m']} m", TEAL),
             ("Jauge", f"{ship['gt']:,} GT".replace(",", " "), "#7B5EA7"), ("Passagers", f"{ship['pax']:,}".replace(",", " "), "#E07A5F"),
             ("Vitesse de service", f"{ship['v_ref_kn']} nd", GREEN), ("Houle max admise", f"{perf.hs_limit} m", CORAL)]
    st.markdown('<div class="kpis">' + "".join(
        f'<div class="kpi"><div class="l"><span class="dot" style="background:{c}"></span>{l}</div><div class="v">{v}</div></div>'
        for l, v, c in specs) + "</div>", unsafe_allow_html=True)
    left, right = st.columns([3, 2])
    with left:
        st.markdown("**Consommation par mille selon la vitesse et la houle** (survolez la courbe)")
        fg = go.Figure()
        for hs, col in [(0.0, TEAL), (2.5, AMBER), (4.5, CORAL)]:
            if hs > perf.hs_limit:
                continue
            vs = [v / 4 for v in range(32, int(4 * perf.max_speed(hs)) + 1)]
            fg.add_trace(go.Scatter(x=vs, y=[perf.fuel_per_nm(v, hs) for v in vs], name=f"Houle {hs} m",
                                    line=dict(color=col, width=3),
                                    hovertemplate="%{x:.2f} nd → %{y:.3f} t/mille<extra>Houle " + str(hs) + " m</extra>"))
        ve = perf.most_economic_speed()
        fg.add_vline(x=ve, line=dict(color=NAVY, dash="dash"), annotation_text=f"plus économique : {ve:.1f} nd")
        fg.update_layout(height=380, xaxis_title="vitesse (nœuds)", yaxis_title="t / mille", plot_bgcolor="white",
                         paper_bgcolor="rgba(0,0,0,0)", margin=dict(l=0, r=0, t=30, b=0), hovermode="x unified",
                         legend=dict(orientation="h", y=1.12))
        st.plotly_chart(fg, width="stretch", key="fuel")
        st.caption(f"À {ship['v_ref_kn']} nœuds : {perf.fuel_rate(ship['v_ref_kn']) * 24:.0f} t par jour. "
                   f"Sous {ve:.1f} nœuds, chaque mille coûte plus cher : la charge hôtelière ({ship['p_hotel_mw']} MW) tourne plus longtemps.")
    with right:
        st.markdown("**Ports** (déduits du graphe : relation CAN_CALL)")
        compat = {p["port_id"] for p in R.compatible_ports(ss.ship)}
        chips = []
        for p in ports.values():
            okp = p["port_id"] in compat
            why = "" if okp else (" · trop long" if p["max_length_m"] < ship["length_m"] else " · tirant d'eau")
            chips.append(f'<span class="port" style="border-color:{TEAL if okp else CORAL};color:{TEAL if okp else CORAL}">'
                         f'{"✓" if okp else "✗"} {p["name"]}{why}</span>')
        st.markdown("".join(chips), unsafe_allow_html=True)
        st.markdown("**Réglementations applicables**")
        for g in R.regulations_for_ship(ss.ship):
            col = CORAL if g["mandatory"] else OCEAN
            st.markdown(f'<div class="alert" style="border-color:{col}"><b style="color:{col}">'
                        f'{"Obligatoire" if g["mandatory"] else "Recommandé"}</b><span>{g["name"]}'
                        f'<br><small style="color:#4A5D73">{g["source"]}</small></span></div>', unsafe_allow_html=True)

    # ---- provenance des données (réel / dérivé / estimé) -----------------------------------------
    prov_path = Path(__file__).resolve().parents[1] / "data" / "raw" / "provenance.csv"
    if prov_path.exists():
        import pandas as _pd
        prov = _pd.read_csv(prov_path)
        rows = prov[(prov["fichier"] == "ships.csv") & (prov["entite"].isin([ss.ship, "*"]))]
        st.markdown("**D'où viennent ces chiffres ?**")
        badge = {"réel": GREEN, "dérivé": OCEAN, "estimé": AMBER}
        counts = rows["statut"].value_counts().to_dict()
        st.markdown(" ".join(f'<span class="port" style="border-color:{badge[k]};color:{badge[k]}">'
                             f'{k} : {counts.get(k, 0)}</span>' for k in badge), unsafe_allow_html=True)
        with st.expander("Voir la source de chaque valeur"):
            st.dataframe(rows[["champ", "valeur", "statut", "source_ou_justification"]]
                         .rename(columns={"source_ou_justification": "source / justification"}),
                         hide_index=True, width="stretch")
