"""Test de fumée du dashboard Streamlit sans Streamlit ni Plotly installés.

On remplace `streamlit` et `plotly.graph_objects` par des substituts : chaque widget renvoie la valeur
de st.session_state (comme le vrai Streamlit), st.rerun relance le script, et on peut injecter des
« clics » (sélections sur un graphique ou un tableau). On vérifie ainsi toutes les vues et les
interactions : adoption d'un point du front de Pareto, clic dans la matrice, clic sur la chronologie.
"""
import runpy
import sys
import types
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py"


class _Stop(Exception):
    pass


class _Rerun(Exception):
    pass


class _Any:
    def __init__(self, *a, **k): pass
    def __getattr__(self, name): return _Any()
    def __call__(self, *a, **k): return _Any()
    def __enter__(self): return self
    def __exit__(self, *a): return False


class SessionState(dict):
    def __getattr__(self, k):
        try:
            return self[k]
        except KeyError as e:
            raise AttributeError(k) from e

    def __setattr__(self, k, v):
        self[k] = v


def make_streamlit(events: dict):
    st = types.ModuleType("streamlit")
    ss = SessionState()
    st.session_state = ss

    def cache(*a, **k):
        if a and callable(a[0]):
            return a[0]
        return lambda f: f
    st.cache_resource = cache
    st.cache_data = cache

    def widget(default_from_options=True):
        def f(label, options=None, *a, key=None, default=None, format_func=str, **k):
            opts = list(options) if options is not None and not isinstance(options, (int, float)) else None
            if opts:
                for o in opts:
                    format_func(o)
            if key is not None:
                if key not in ss:
                    ss[key] = default if default is not None else (opts[0] if opts and default_from_options else None)
                return ss[key]
            return default if default is not None else (opts[0] if opts else None)
        return f
    st.selectbox = widget()
    st.radio = widget()
    st.segmented_control = widget()
    st.pills = widget()

    def numeric(label, *a, key=None, value=None, **k):
        if key is not None:
            return ss.setdefault(key, value if value is not None else (a[0] if a else 0))
        return value
    st.slider = numeric
    st.number_input = numeric
    st.button = lambda *a, on_click=None, **k: False

    def plotly_chart(fig, *a, key=None, **k):
        return {"selection": {"points": events.get(key, []), "box": [], "lasso": []}}
    st.plotly_chart = plotly_chart

    def dataframe(df, *a, key=None, **k):
        if hasattr(df, "to_html"):
            df.to_html()          # force le formatage (Styler)
        else:
            len(df)
        return {"selection": {"rows": events.get(key, []), "columns": []}}
    st.dataframe = dataframe

    def columns(spec, **k):
        n = spec if isinstance(spec, int) else len(spec)
        return [Ctx() for _ in range(n)]

    class Ctx:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def __getattr__(self, name): return getattr(st, name)
    st.columns = columns
    st.sidebar = Ctx()
    st.expander = lambda *a, **k: Ctx()
    st.container = lambda *a, **k: Ctx()

    def stop():
        raise _Stop()

    def rerun():
        raise _Rerun()
    st.stop = stop
    st.rerun = rerun
    for name in ["set_page_config", "markdown", "caption", "subheader", "divider", "info", "error", "success",
                 "write", "toast", "title", "header"]:
        setattr(st, name, lambda *a, **k: None)
    return st


def run_app(monkeypatch, state: dict | None = None, events: dict | None = None, max_reruns: int = 6):
    st = make_streamlit(events or {})
    st.session_state.update(state or {})
    plotly = types.ModuleType("plotly")
    go = types.ModuleType("plotly.graph_objects")
    for n in ["Figure", "Scatter", "Scattergeo", "Bar"]:
        setattr(go, n, _Any)
    plotly.graph_objects = go
    monkeypatch.setitem(sys.modules, "streamlit", st)
    monkeypatch.setitem(sys.modules, "plotly", plotly)
    monkeypatch.setitem(sys.modules, "plotly.graph_objects", go)
    for _ in range(max_reruns):
        try:
            runpy.run_path(str(APP), run_name="__main__")
            break
        except _Stop:
            break
        except _Rerun:
            continue
    else:
        raise AssertionError("boucle de relances")
    return st.session_state


VIEWS = ["🗺️ Carte & plan", "📊 Indicateurs & alertes", "🎯 Front de Pareto", "🧮 Comparaison", "🚢 Fiche navire"]


@pytest.mark.parametrize("view", VIEWS)
def test_each_view_runs(monkeypatch, view):
    run_app(monkeypatch, {"view": view})


@pytest.mark.parametrize("view", VIEWS)
def test_blocked_ship_every_view(monkeypatch, view):
    run_app(monkeypatch, {"view": view, "ship": "TITAN"})


def test_custom_weights(monkeypatch):
    run_app(monkeypatch, {"preset": "Personnalisé", "w_cost": 20, "w_co2": 0, "w_disc": 80, "w_risk": 0})


def test_click_pareto_point_adopts_plan(monkeypatch):
    ss = run_app(monkeypatch, {"view": VIEWS[2]}, {"pareto": [{"curve_number": 1, "customdata": 2}]})
    assert ss["adopted"]["idx"] == 2 and ss["view"] == VIEWS[0]


def test_click_matrix_applies_scenario(monkeypatch):
    ss = run_app(monkeypatch, {"view": VIEWS[3]}, {"matrix": [{"customdata": ["calme", "Sécurité"]}]})
    assert ss["weather"] == "calme" and ss["preset"] == "Sécurité" and ss["view"] == VIEWS[0]


def test_click_timeline_selects_leg(monkeypatch):
    ss = run_app(monkeypatch, {"view": VIEWS[0]}, {"timeline": [{"customdata": 3}]})
    assert ss["leg"] == 3


def test_click_table_row_selects_leg(monkeypatch):
    ss = run_app(monkeypatch, {"view": VIEWS[0]}, {"legtable": [4]})
    assert ss["leg"] == 4


def test_click_cost_bar_opens_leg_on_map(monkeypatch):
    ss = run_app(monkeypatch, {"view": VIEWS[1]}, {"costbars": [{"customdata": 1}]})
    assert ss["leg"] == 1 and ss["view"] == VIEWS[0]


def test_selected_leg_detail(monkeypatch):
    run_app(monkeypatch, {"view": VIEWS[0], "leg": 2})
