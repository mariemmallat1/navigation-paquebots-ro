/* Moteur d'optimisation du dashboard web – portage JavaScript du modèle Python.
 * Physique : identique à src/maritime/physics.py.
 * Résolution : programmation dynamique EXACTE sur la grille de vitesses (une
 * route + une vitesse par étape). L'état est l'heure de départ du port ; la
 * politique d'accostage « au plus tôt » est optimale (voir verification.py).
 * Ponctualité prioritaire : on minimise lexicographiquement (retard, objectif).
 */
(function (root) {
  'use strict';
  const OBJ = ['cost', 'co2', 'disc', 'risk'];

  function perf(s) {
    const wf = hs => 1 + s.c_added_resistance * hs * hs;
    const prop = (v, hs) => s.p_prop_ref_mw * Math.pow(v / s.v_ref_kn, 3) * wf(hs);
    return {
      wf, prop,
      vmax: hs => s.v_ref_kn * Math.cbrt(s.p_prop_max_mw / (s.p_prop_ref_mw * wf(hs))),
      rate: (v, hs) => (prop(v, hs) + s.p_hotel_mw) * s.sfoc_t_per_mwh,
      hotel: () => s.p_hotel_mw * s.sfoc_t_per_mwh,
      perNm: (v, hs) => (prop(v, hs) + s.p_hotel_mw) * s.sfoc_t_per_mwh / v,
      vEco: hs => Math.cbrt(s.p_hotel_mw * Math.pow(s.v_ref_kn, 3) / (2 * s.p_prop_ref_mw * wf(hs || 0)))
    };
  }

  function evaluate(ship, P, opt, hs, v, cfg) {
    for (const z in opt.weather_nm) if (opt.weather_nm[z] > 0 && hs[z] > ship.hs_limit_m)
      return { ok: false, why: `Hs ${hs[z]} m > limite ${ship.hs_limit_m} m (${z})`, zone: z };
    for (const z in opt.weather_nm) if (opt.weather_nm[z] > 0 && v > P.vmax(hs[z]) + 1e-9)
      return { ok: false, why: `${v} nd > vitesse atteignable ${P.vmax(hs[z]).toFixed(1)} nd (${z})` };
    const pssaNm = opt.reg_nm.RZ_NWMED_PSSA || 0;
    if (cfg.pssaSpeed != null && cfg.pssaMode === 'hard' && pssaNm > 0 && v > cfg.pssaSpeed + 1e-9)
      return { ok: false, why: `${v} nd > ${cfg.pssaSpeed} nd en PSSA (mode strict)` };
    let fuel = 0, disc = 0, risk = 0, covered = 0;
    for (const z in opt.weather_nm) {
      const nm = opt.weather_nm[z], h = hs[z];
      covered += nm;
      fuel += P.rate(v, h) * nm / v;
      disc += ship.pax * (nm / v) * Math.pow(Math.max(0, h - cfg.comfortThr), 2);
      risk += nm * Math.pow(Math.max(0, h - cfg.riskThr), 2);
    }
    if (opt.distance_nm - covered > 0.5) fuel += P.rate(v, 1.0) * (opt.distance_nm - covered) / v;
    risk += cfg.straitWeight * (opt.reg_nm.RZ_BONIF || 0);
    if (cfg.pssaSpeed != null && v > cfg.pssaSpeed && pssaNm) risk += pssaNm * (v - cfg.pssaSpeed) / cfg.pssaSpeed;
    return { ok: true, time: opt.distance_nm / v, fuel, disc, risk };
  }

  /* Construit le problème : colonnes faisables par étape, paramètres économiques, alertes de conformité. */
  function build(D, shipId, routeId, weather, econIn) {
    const e = econIn || D.economics;
    const ship = D.ships.find(s => s.ship_id === shipId);
    const route = D.routes.find(r => r.route_id === routeId);
    const ports = Object.fromEntries(D.ports.map(p => [p.port_id, p]));
    const regs = Object.fromEntries((D.regulations[shipId] || []).map(g => [g.reg_id, g]));
    const compat = new Set(D.compatible[shipId]);
    const fuel = e.fuel[ship.fuel_type];
    const scrub = String(ship.scrubber) === 'true';
    const P = perf(ship);
    const hs = Object.fromEntries(D.weather_zones.map(z => [z.zone_id, z.hs[weather]]));
    const cfg = {
      comfortThr: e.comfort_hs_threshold_m, riskThr: e.risk_hs_threshold_m,
      pssaSpeed: regs.NWMED_PSSA_VSR ? Number(regs.NWMED_PSSA_VSR.speed_max_kn) : null,
      pssaMode: e.pssa_speed_mode || 'soft',
      straitWeight: regs.BONIF_STRAIT ? Number(regs.BONIF_STRAIT.risk_weight) : 0
    };
    const sp = e.speeds_kn, speeds = [];
    for (let i = 0; i <= Math.round((sp.max - sp.min) / sp.step); i++) speeds.push(+(sp.min + i * sp.step).toFixed(3));
    const alerts = [], log = [];
    route.legs.forEach((l, i) => {
      for (const side of (i === 0 ? ['from_port', 'to_port'] : ['to_port'])) {
        if (!compat.has(l[side])) {
          const p = ports[l[side]], why = [];
          if (p.max_draft_m < ship.draft_m * 1.1) why.push(`tirant d'eau ${ship.draft_m} m (+10 %) > ${p.max_draft_m} m`);
          if (p.max_length_m < ship.length_m) why.push(`longueur ${ship.length_m} m > ${p.max_length_m} m`);
          alerts.push({ level: 'bloquant', cat: 'port', leg: l.leg_id, msg: `${p.name} inaccessible : ${why.join(', ')}` });
        }
      }
    });
    for (const rid of ['MARPOL_VI_ECA', 'EU_BERTH_SULPHUR']) if (regs[rid]) {
      const lim = Number(regs[rid].sulphur_max_pct);
      if (fuel.sulphur_pct > lim && !scrub) alerts.push({ level: 'bloquant', cat: 'soufre', leg: '*', msg: `${regs[rid].name} : ${ship.fuel_type} à ${fuel.sulphur_pct} % S sans scrubber` });
      else if (fuel.sulphur_pct > lim) alerts.push({ level: 'info', cat: 'soufre', leg: '*', msg: `${regs[rid].name} : conforme par méthode équivalente (scrubber)` });
    }
    const legs = route.legs.map(l => {
      const ets = regs.EU_ETS_MARITIME ? Number(ports[l.from_port].eu && ports[l.to_port].eu ? regs.EU_ETS_MARITIME.coverage_intra_eu : regs.EU_ETS_MARITIME.coverage_extra_eu) : 0;
      const unit = fuel.price_eur_t + fuel.co2_factor * e.eua_price_eur_t * ets;
      const opts = D.options[`${l.leg_id}|${weather}`] || [];
      const cols = [];
      opts.forEach((o, oi) => speeds.forEach(v => {
        const ev = evaluate(ship, P, o, hs, v, cfg);
        if (ev.ok) cols.push({ oi, v, time: ev.time, fuel: ev.fuel, disc: ev.disc, risk: ev.risk, cost: ev.fuel * unit, co2: ev.fuel * fuel.co2_factor });
        else if (v === speeds[0]) log.push({ leg: l.leg_id, label: o.label, why: ev.why });
      }));
      if (!cols.length) alerts.push({ level: 'bloquant', cat: 'sécurité', leg: l.leg_id, msg: `Aucune route sûre : ${(log.filter(x => x.leg === l.leg_id)[0] || {}).why || 'aucune vitesse possible'}` });
      return { ...l, open: +l.window_open_h, target: +l.window_close_h - (e.schedule_buffer_h || 0), stay: +l.stay_h, unit, opts, cols };
    });
    let berthFuel = 0, berthCost = 0;
    route.legs.forEach(l => {
      if (+l.stay_h > 0 && !ports[l.to_port].shore_power) {
        const f = P.hotel() * l.stay_h; berthFuel += f; berthCost += f * (fuel.price_eur_t + fuel.co2_factor * e.eua_price_eur_t);
      }
    });
    return { ship, route, weather, e, P, hs, cfg, legs, alerts, log, fuel, berthFuel, berthCost,
             blocked: alerts.some(a => a.level === 'bloquant') };
  }

  /* DP exacte. score(vec) -> [primaire, départage] (linéaires) ; le retard est toujours prioritaire. */
  /* Retard minimal L* : DP sur (heure, retard) avec dominance exacte (partir plus tôt n'augmente jamais le retard). */
  function minLateness(pb) {
    if (pb._L != null) return pb._L;
    const lmax = pb.e.max_lateness_h;
    let st = [{ t: 0, lat: 0 }];
    for (const leg of pb.legs) {
      const m = new Map();
      for (const s of st) for (const c of leg.cols) {
        const berth = Math.max(s.t + c.time, leg.open), late = Math.max(0, berth - leg.target);
        if (late > lmax + 1e-9) continue;
        const t = berth + leg.stay, lat = s.lat + late, key = Math.round(t * 1e6), cur = m.get(key);
        if (!cur || lat < cur.lat) m.set(key, { t, lat });
      }
      const arr = [...m.values()].sort((a, b) => a.t - b.t), keep = [];
      let best = Infinity;
      for (const x of arr) if (x.lat < best - 1e-9) { keep.push(x); best = x.lat; }
      st = keep;
      if (!st.length) return (pb._L = Infinity);
    }
    return (pb._L = Math.min(...st.map(x => x.lat)));
  }

  function solve(pb, w) {
    const e = pb.e, h = pb.P.hotel(), lmax = e.max_lateness_h, pen = e.lateness_penalty_eur_h;
    const Lstar = minLateness(pb);
    if (!isFinite(Lstar)) return null;
    const lin = v => { let p = 0, t = 0; for (const k in w.p) p += w.p[k] * v[k]; for (const k in (w.t || {})) t += w.t[k] * v[k]; return [p, t]; };
    let states = [{ t: 0, lat: 0, p: 0, q: 0, back: null }];
    const layers = [];
    for (const leg of pb.legs) {
      const next = new Map();
      states.forEach((s, si) => leg.cols.forEach((c, ci) => {
        const arr = s.t + c.time, berth = Math.max(arr, leg.open), late = Math.max(0, berth - leg.target);
        if (late > lmax + 1e-9 || s.lat + late > Lstar + 1e-7) return;   // ponctualité prioritaire : élagage exact
        const wait = berth - arr, wf = wait * h;
        const v = { cost: c.cost + wf * leg.unit + pen * late, co2: (c.fuel + wf) * pb.fuel.co2_factor, disc: c.disc, risk: c.risk };
        const [p, q] = lin(v);
        const cand = { t: berth + leg.stay, lat: s.lat + late, p: s.p + p, q: s.q + q, back: [si, ci, berth, wait, late, arr] };
        const key = Math.round(cand.t * 1000);
        const cur = next.get(key);
        if (!cur || better(cand, cur)) next.set(key, cand);
      }));
      layers.push(states);
      states = [...next.values()];
      if (!states.length) return null;
    }
    let best = states[0];
    for (const s of states) if (better(s, best)) best = s;
    // reconstruction
    const plan = []; let s = best;
    for (let l = pb.legs.length - 1; l >= 0; l--) {
      const [si, ci, berth, wait, late, arr] = s.back, leg = pb.legs[l], c = leg.cols[ci], o = leg.opts[c.oi];
      plan.unshift({ leg, c, o, berth, wait, late, arr, dep: layers[l][si].t });
      s = layers[l][si];
    }
    return kpis(pb, plan);
  }
  function better(a, b) {
    if (a.lat < b.lat - 1e-7) return true; if (a.lat > b.lat + 1e-7) return false;
    const tol = 1e-9 * Math.max(1, Math.abs(b.p));
    if (a.p < b.p - tol) return true; if (a.p > b.p + tol) return false;
    return a.q < b.q - 1e-12;
  }

  function kpis(pb, plan) {
    const h = pb.P.hotel(), cf = pb.fuel.co2_factor, pen = pb.e.lateness_penalty_eur_h;
    const k = { cost: 0, fuel: 0, co2: 0, disc: 0, risk: 0, late: 0, sea: 0, wait: 0 };
    const legs = plan.map(x => {
      const f = x.c.fuel + x.wait * h;
      const cost = x.c.cost + x.wait * h * x.leg.unit + pen * x.late;
      k.cost += cost; k.fuel += f; k.co2 += f * cf; k.disc += x.c.disc; k.risk += x.c.risk; k.late += x.late; k.sea += x.c.time; k.wait += x.wait;
      return { id: x.leg.leg_id, from: x.leg.from_port, to: x.leg.to_port, label: x.o.label, path: x.o.path, dist: x.o.distance_nm,
               wnm: x.o.weather_nm, rnm: x.o.reg_nm, v: x.c.v, dep: x.dep, arr: x.arr, berth: x.berth, wait: x.wait, late: x.late,
               open: +x.leg.window_open_h, close: +x.leg.window_close_h, stay: x.leg.stay, sea: x.c.time, fuel: f, cost, disc: x.c.disc, risk: x.c.risk };
    });
    k.fuelTotal = k.fuel + pb.berthFuel; k.co2Total = k.fuelTotal * cf; k.costTotal = k.cost + pb.berthCost;
    return { k, legs };
  }

  const pick = r => ({ cost: r.k.cost, co2: r.k.co2, disc: r.k.disc, risk: r.k.risk });

  /* Table des gains : chaque objectif seul (départage par la somme normalisée des autres). */
  function payoff(pb) {
    const base = solve(pb, { p: { cost: 1 } });
    if (!base) return null;
    const sc = Object.fromEntries(OBJ.map(o => [o, Math.max(1, Math.abs(pick(base)[o]))]));
    const table = {}, sols = {};
    for (const o of OBJ) {
      const t = {}; OBJ.filter(x => x !== o).forEach(x => t[x] = 1 / sc[x]);
      const r = solve(pb, { p: { [o]: 1 }, t });
      sols[o] = r; table[o] = pick(r);
    }
    const ideal = {}, nadir = {};
    OBJ.forEach(o => { ideal[o] = Math.min(...OBJ.map(r => table[r][o])); nadir[o] = Math.max(...OBJ.map(r => table[r][o])); });
    return { table, ideal, nadir, sols };
  }

  function weighted(pb, pay, wts) {
    const p = {};
    for (const o of OBJ) if (wts[o] > 0) { const r = pay.nadir[o] - pay.ideal[o]; p[o] = wts[o] / (r > 1e-9 ? r : 1); }
    if (!Object.keys(p).length) p.cost = 1;
    const t = {}; OBJ.forEach(o => t[o] = 1e-6 / Math.max(1, pay.nadir[o]));
    return solve(pb, { p, t });
  }

  /* Plans supportés du front coût / objectif secondaire (somme pondérée balayée). */
  function front(pb, pay, sec, n) {
    const pts = [];
    for (let i = 0; i <= n; i++) {
      const lam = i / n, r = weighted(pb, pay, { cost: 1 - lam + 1e-4, [sec]: lam + 1e-4 });
      if (r) pts.push({ lam, r, x: r.k.cost, y: r.k[sec] });
    }
    const nd = pts.filter(a => !pts.some(b => b !== a && b.x <= a.x + 1e-6 && b.y <= a.y + 1e-6 && (b.x < a.x - 1e-6 || b.y < a.y - 1e-6)));
    const uniq = [];
    nd.sort((a, b) => a.x - b.x).forEach(a => { if (!uniq.some(u => Math.abs(u.x - a.x) < 1e-3 && Math.abs(u.y - a.y) < 1e-3)) uniq.push(a); });
    return uniq;
  }

  function knee(pts) {
    if (pts.length < 3) return pts[0] || null;
    const xs = pts.map(p => p.x), ys = pts.map(p => p.y);
    const nx = x => (x - Math.min(...xs)) / Math.max(1e-12, Math.max(...xs) - Math.min(...xs));
    const ny = y => (y - Math.min(...ys)) / Math.max(1e-12, Math.max(...ys) - Math.min(...ys));
    const a = [nx(pts[0].x), ny(pts[0].y)], b = [nx(pts.at(-1).x), ny(pts.at(-1).y)], u = [b[0] - a[0], b[1] - a[1]], L = Math.hypot(...u) || 1;
    let best = pts[0], bd = -1;
    pts.forEach(p => { const d = Math.abs(u[0] * (ny(p.y) - a[1]) - u[1] * (nx(p.x) - a[0])) / L; if (d > bd) { bd = d; best = p; } });
    return best;
  }

  const api = { perf, evaluate, build, solve, payoff, weighted, front, knee, OBJ };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.Engine = api;
})(typeof window !== 'undefined' ? window : globalThis);
