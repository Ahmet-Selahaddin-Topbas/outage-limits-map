"""analysis: the v1.0 study pipeline (sweep -> cost -> knee -> decision map -> checks).
Built on ersim.py (physics) and econ.py (cost). Every function takes a config dict, so the same code runs the campus
case and the fictional 'Campus B' demonstration. All outputs are data frames; figures are drawn in figures_v1.py."""
import copy
import numpy as np
import pandas as pd
import ersim
import econ
from ersim import H, DMAX, LEVELS

E_GRID = np.array([0, 2, 4, 7, 10, 15, 20, 30, 40, 60, 80, 120]) * 1000.0     # ADDED delivered kWh_e
SOURCES = ["Fuel pooling", "New fuel tanks", "Battery", "Hydrogen chain"]
TARGET = 0.95
STEP = 3          # outage start every STEP hours in sweeps (full 8760 hourly starts are used for the baseline)

# ---------------------------------------------------------------- site derived quantities
def fleet_numbers(cfg):
    f = cfg["fleet"]; l = cfg["sources"]["generator"]["l_per_kwh"]
    tank = f["tank_litres"]["mid"]
    local_l = f["n_generators_serving_critical"] * tank
    pooled_l = f["n_generators_total"] * tank
    return dict(local_l=local_l, pooled_l=pooled_l, local_kwh=local_l / l, pooled_kwh=pooled_l / l,
                gen_kw=float(sum(f["sizes_kw"])), l_per_kwh=l)

def occupancy(cfg, which="mid"):
    out = {}
    for k, v in cfg["occupancy_persons"].items():
        out[k] = v[which] * ersim._shape(v["profile"])
    return out

def level_occ(cfg, lv, which="mid"):
    o = occupancy(cfg, which); ks = {"K1 only": ["K1"], "K1+K2": ["K1", "K2"], "K1+K2+K3": ["K1", "K2", "K3"]}[lv]
    return sum(o[k] for k in ks)

def context(cfg, seed=42):
    cf = ersim.solar_cf(seed)
    ctx = dict(cf=cf, cond={})
    for cond, heat in (("Base", False), ("Heat wave", True)):
        T, mask = ersim.temperature(cfg, heat)
        LV = ersim.levels(ersim.tier_loads(cfg, T))
        ctx["cond"][cond] = dict(L=LV, mask=(mask if heat else np.ones(H, bool)))
    return ctx

def peak_kw(ctx, lv):
    return float(max(ctx["cond"][c]["L"][lv].max() for c in ctx["cond"]))

# ---------------------------------------------------------------- options (existing sets are ALWAYS present as the base layer)
def build_opt(cfg, source, E_add, P, gens_on=True):
    fl = fleet_numbers(cfg); l = fl["l_per_kwh"]; b = cfg["sources"]["battery"]
    o = dict(gen_kw=fl["gen_kw"], fuel_kwh=fl["local_kwh"], l_per_kwh=l) if gens_on else dict(gen_kw=0.0, fuel_kwh=0.0, l_per_kwh=l)
    o["pv_kwp"] = cfg["sources"]["solar"]["kwp"]      # existing PV; counts in an outage only if cfg['pv_usable_in_outage']
    size = None; init = None
    if source in ("Fuel pooling", "New fuel tanks"):
        o["fuel_kwh"] = fl["local_kwh"] + E_add
        free = (fl["pooled_l"] - fl["local_l"]) if source == "Fuel pooling" else 0.0
        size = econ.size_generator(E_add, cfg, free_litres=free); kind = "generator"
    elif source == "Battery":
        s = econ.size_battery(E_add, P, cfg); o.update(batt_kwh=s["batt_kwh"], batt_kw=s["batt_kw"], eta=s["eta"]); size = s; kind = "battery"
        o["batt_kwh"] = max(o["batt_kwh"], 0.0)
    elif source == "Hydrogen chain":
        s = econ.size_hydrogen(E_add, P, cfg); kind = "hydrogen"; size = s
        if E_add > 0:
            o.update(h2_kwh=s["h2_kwh"], fc_kw=s["fc_kw"], eta_fc=s["eta_fc"], eta_ely=s["eta_ely"], ely_kw=s["ely_kw"],
                     batt_kwh=s["batt_kwh"], batt_kw=s["batt_kw"], eta=s["eta"])
    else:
        raise ValueError(source)
    return o, size, kind

# ---------------------------------------------------------------- one sweep
def sweep(cfg, ctx, levels=LEVELS, conds=("Base", "Heat wave"), resup=(None, 72), sources=SOURCES, e_grid=E_GRID,
          step=STEP, leak=0.0, verbose=False, gens_on=True):
    rows = []
    cf = ctx["cf"]
    for lv in levels:
        P = peak_kw(ctx, lv)
        for src in sources:
            for E in e_grid:
                o, size, kind = build_opt(cfg, src, E, P, gens_on)
                init = None
                if src == "Hydrogen chain" and E > 0:
                    st = econ.annual_h2_state(cfg, size["h2_kwh"], size["ely_kw"], size["pv_ded_kwp"], cf, size["eta_ely"], leak_per_day=leak)
                    init = {"h2": None}
                for cond in conds:
                    c = ctx["cond"][cond]; mask = c["mask"]
                    starts = np.arange(0, H, step); starts = starts[mask[starts]]
                    init = {"h2": st[starts]} if (src == "Hydrogen chain" and E > 0) else None
                    occ = level_occ(cfg, lv)
                    for rs in resup:
                        r = ersim.simulate(o, c["L"][lv], cf, cfg, DMAX, starts, rs, init=init, occ=occ)
                        row = dict(level=lv, source=src, E_add_kwh=E, cond=cond, resupply_h=("none" if rs is None else rs), kind=kind)
                        for D in econ.DUR:
                            s = r["snap"][D]
                            row[f"surv_{D}"] = float((r["aut"] >= D).mean())
                            row[f"uns_{D}"] = float(s["uns"].mean())
                            row[f"served_{D}"] = float((s["dem"] - s["uns"]).mean())
                            row[f"ph_{D}"] = float(s["ph"].mean())
                        row["aut_median"] = float(np.median(r["aut"])); row["aut_p10"] = float(np.percentile(r["aut"], 10))
                        row["_size"] = size
                        rows.append(row)
        if verbose: print("level done", lv, flush=True)
    return pd.DataFrame(rows)

# ---------------------------------------------------------------- cost on top of a sweep
def add_cost(df, cfg, n_mc=1000, seed=1):
    """For every sweep row: fixed annualised cost (mid, p05, p95) and expected total J = fixed + sum_D p_D (VoLL*unserved + refill)."""
    pm = econ.pick("mid"); pmc = econ.sample(n_mc, seed)
    out = []
    for i, r in df.iterrows():
        size = r["_size"]; kind = r["kind"]
        if r["E_add_kwh"] == 0:
            fx_mid = 0.0; fx_mc = np.zeros(n_mc)
        else:
            fx_mid = float(econ.annual_cost(kind, size, pm)); fx_mc = np.asarray(econ.annual_cost(kind, size, pmc), float)
        uns = {D: r[f"uns_{D}"] for D in econ.DUR}; srv = {D: r[f"served_{D}"] for D in econ.DUR}
        J_mid = fx_mid + float(econ.outage_cost(kind, pm, cfg, uns, srv))
        J_mc = fx_mc + np.asarray(econ.outage_cost(kind, pmc, cfg, uns, srv), float)
        out.append(dict(fixed_mid=fx_mid, fixed_p05=np.percentile(fx_mc, 5), fixed_p95=np.percentile(fx_mc, 95),
                        J_mid=J_mid, J_p05=np.percentile(J_mc, 5), J_p95=np.percentile(J_mc, 95), _Jmc=J_mc, _fxmc=fx_mc))
    return pd.concat([df.reset_index(drop=True), pd.DataFrame(out)], axis=1)

# ---------------------------------------------------------------- 'enough storage' (yeter nokta) per curve
def optimum_table(dfc, n_mc=1000):
    rows = []
    keys = ["level", "cond", "resupply_h", "source"]
    for k, g in dfc.groupby(keys, sort=False):
        g = g.sort_values("E_add_kwh").reset_index(drop=True)
        Jmc = np.stack(g["_Jmc"].to_numpy())                       # (nE, n_mc)
        best = np.argmin(Jmc, axis=0)
        Es = g["E_add_kwh"].to_numpy()
        i_mid = int(np.argmin(g["J_mid"].to_numpy()))
        # knee of fixed cost vs survival at 168 h (Kneedle: farthest from chord)
        ik = econ.knee_index(g["fixed_mid"], g["surv_168"])
        rows.append(dict(zip(keys, k), E_opt_mid_MWh=Es[i_mid] / 1000, E_opt_p10_MWh=np.percentile(Es[best], 10) / 1000,
                         E_opt_p90_MWh=np.percentile(Es[best], 90) / 1000, J_at_opt_mid=g["J_mid"].iloc[i_mid],
                         J_no_addition=g["J_mid"].iloc[0], knee_E_MWh=Es[ik] / 1000, knee_fixed_cost=g["fixed_mid"].iloc[ik],
                         knee_surv_168=g["surv_168"].iloc[ik]))
    return pd.DataFrame(rows)

# ---------------------------------------------------------------- cost to reach a continuity target (decision map)
def cost_to_reach(dfc, target=TARGET, durations=econ.DUR):
    rows = []
    keys = ["level", "cond", "resupply_h", "source"]
    for k, g in dfc.groupby(keys, sort=False):
        g = g.sort_values("E_add_kwh").reset_index(drop=True)
        for D in durations:
            ok = g[g[f"surv_{D}"] >= target]
            if len(ok):
                j = ok.index[0]; E = g["E_add_kwh"].iloc[j]
                rows.append(dict(zip(keys, k), D=D, reached=True, E_min_MWh=E / 1000, fixed_mid=g["fixed_mid"].iloc[j],
                                 fixed_p05=g["fixed_p05"].iloc[j], fixed_p95=g["fixed_p95"].iloc[j], _fxmc=g["_fxmc"].iloc[j]))
            else:
                rows.append(dict(zip(keys, k), D=D, reached=False, E_min_MWh=np.nan, fixed_mid=np.inf, fixed_p05=np.inf, fixed_p95=np.inf,
                                 _fxmc=np.full(len(g["_fxmc"].iloc[0]), np.inf)))
    return pd.DataFrame(rows)

def decision_map(ctr, srcs=SOURCES):
    """For each (level, cond, resupply, D): cheapest source (mid), and share of Monte Carlo draws in which it is cheapest."""
    rows = []
    for k, g in ctr.groupby(["level", "cond", "resupply_h", "D"], sort=False):
        g = g.set_index("source")
        M = np.stack([g.loc[s, "_fxmc"] for s in srcs if s in g.index]); names = [s for s in srcs if s in g.index]
        free = g["E_min_MWh"].eq(0).any()
        best = np.argmin(M, axis=0); share = {n: float((best == i).mean()) for i, n in enumerate(names)}
        mid = {n: g.loc[n, "fixed_mid"] for n in names}
        nm = min(mid, key=mid.get)
        rows.append(dict(level=k[0], cond=k[1], resupply_h=k[2], D=k[3], cheapest=nm if np.isfinite(mid[nm]) else "none reaches target",
                         p_cheapest=share[nm] if np.isfinite(mid[nm]) else np.nan, already_met=bool(free),
                         **{f"cost_{n}": mid[n] for n in names}, **{f"E_{n}": g.loc[n, "E_min_MWh"] for n in names},
                         **{f"p_{n}": share[n] for n in names}))
    return pd.DataFrame(rows)

# ---------------------------------------------------------------- break-even value of lost load
def voll_curve(dfc, voll_grid=np.logspace(-0.5, 2.7, 60), cfg=None):
    """Re-price the expected total J at each VoLL value (other parameters at mid) and report the best (source, E) per VoLL."""
    pm = econ.pick("mid"); rows = []
    for k, g in dfc.groupby(["level", "cond", "resupply_h"], sort=False):
        for V in voll_grid:
            best = None
            for _, r in g.iterrows():
                uns = {D: r[f"uns_{D}"] for D in econ.DUR}; srv = {D: r[f"served_{D}"] for D in econ.DUR}
                u = econ.energy_unit_cost(r["kind"], pm, cfg)
                J = r["fixed_mid"] + sum(pm[econ.PKEY[D]] * (V * uns[D] + u * srv[D]) for D in econ.DUR)
                if best is None or J < best[0]:
                    best = (J, r["source"], r["E_add_kwh"])
            rows.append(dict(level=k[0], cond=k[1], resupply_h=k[2], voll=V, J=best[0], source=best[1] if best[2] > 0 else "No addition", E_MWh=best[2] / 1000))
    return pd.DataFrame(rows)

def break_even(vc):
    rows = []
    for k, g in vc.groupby(["level", "cond", "resupply_h"], sort=False):
        g = g.sort_values("voll").reset_index(drop=True)
        prev = None
        for _, r in g.iterrows():
            if prev is not None and r["source"] != prev["source"]:
                rows.append(dict(level=k[0], cond=k[1], resupply_h=k[2], voll_from=prev["voll"], voll_to=r["voll"],
                                 switch=f"{prev['source']} -> {r['source']}"))
            prev = r
    return pd.DataFrame(rows)

# ---------------------------------------------------------------- baseline: existing sets only
def baseline(cfg, ctx, step=1):
    """Existing generators only (local fuel / pooled fuel / local + resupply), hourly starts, all durations."""
    fl = fleet_numbers(cfg); rows = []; curves = {}
    specs = [("Existing sets, local tanks", fl["local_kwh"], None), ("Existing sets, local tanks + resupply at 72 h", fl["local_kwh"], 72),
             ("Existing sets, pooled tanks", fl["pooled_kwh"], None), ("Existing sets, pooled tanks + resupply at 72 h", fl["pooled_kwh"], 72)]
    for lv in LEVELS:
        for cond in ("Base", "Heat wave"):
            c = ctx["cond"][cond]; mask = c["mask"]; starts = np.arange(0, H, step); starts = starts[mask[starts]]
            for name, fuel, rs in specs:
                o = dict(gen_kw=fl["gen_kw"], fuel_kwh=fuel, l_per_kwh=fl["l_per_kwh"], pv_kwp=cfg["sources"]["solar"]["kwp"])
                r = ersim.simulate(o, c["L"][lv], ctx["cf"], cfg, DMAX, starts, rs, occ=level_occ(cfg, lv))
                curves[(lv, cond, name)] = np.array([(r["aut"] >= d).mean() for d in range(1, DMAX + 1)])
                rows.append(dict(level=lv, cond=cond, option=name, fuel_kwh=fuel, aut_median_h=float(np.median(r["aut"])),
                                 aut_p10_h=float(np.percentile(r["aut"], 10)), aut_min_h=int(r["aut"].min()),
                                 **{f"surv_{D}": float((r["aut"] >= D).mean()) for D in econ.DUR},
                                 **{f"ph_{D}_mid": float(r["snap"][D]["ph"].mean()) for D in econ.DUR}))
    return pd.DataFrame(rows), curves

def person_hours_ranges(base_df, cfg):
    """Scale the mid-occupancy person-hours proxy by the low/high occupancy totals of each service level."""
    tot = {w: {k: v[w] for k, v in cfg["occupancy_persons"].items()} for w in ("low", "mid", "high")}
    sets = {"K1 only": ["K1"], "K1+K2": ["K1", "K2"], "K1+K2+K3": ["K1", "K2", "K3"]}
    out = base_df.copy()
    for D in econ.DUR:
        for w in ("low", "high"):
            out[f"ph_{D}_{w}"] = [r[f"ph_{D}_mid"] * sum(tot[w][k] for k in sets[r["level"]]) / sum(tot["mid"][k] for k in sets[r["level"]]) for _, r in out.iterrows()]
    return out

# ---------------------------------------------------------------- water and fire dependencies
def water_fire(cfg, ctx, base_curves=None):
    """Indirect services. Pressurised water needs electricity at the hydrophors (modelled inside K1); the central tank gives
    a time limit even when pumps run. Fire water survives only while the diesel pump has fuel (reserve costs generator hours)."""
    wf = cfg["water_fire"]; fl = fleet_numbers(cfg); rows = []
    base_m3_h = wf["monthly_use_m3"] / 720.0
    for w in ("low", "mid", "high"):
        frac = wf["outage_water_use_fraction"][w]
        rows.append(dict(item="Central tank hours at outage use", scenario=w, hours=wf["central_tank_t"] / (base_m3_h * frac)))
    c = ctx["cond"]["Base"]; starts = np.arange(0, H, 3)
    for res in (0.0, wf["fire_pump_l_per_h"]["mid"] * wf["fire_pump_hours_to_cover"]):
        o = dict(gen_kw=fl["gen_kw"], fuel_kwh=fl["local_kwh"] - res / fl["l_per_kwh"], l_per_kwh=fl["l_per_kwh"])
        for lv in ("K1 only", "K1+K2"):
            r = ersim.simulate(o, c["L"][lv], ctx["cf"], cfg, DMAX, starts)
            rows.append(dict(item=f"Generator autonomy median, {lv}, fire reserve {res:.0f} L", scenario="local tanks", hours=float(np.median(r["aut"]))))
    for w in ("low", "mid", "high"):
        rows.append(dict(item="Fire-pump hours per 100 L of reserve", scenario=w, hours=100.0 / wf["fire_pump_l_per_h"][w]))
    rows.append(dict(item="Fire tank hours at 150 m3/h (assumed flow)", scenario="assumed", hours=wf["fire_tank_t"] / 150.0))
    return pd.DataFrame(rows)

# ---------------------------------------------------------------- the H-season test (hydrogen hypothesis)
def h_season_test(cfg, ctx, E=40000.0, scales=(0.25, 0.5, 0.75, 1.0, 1.25), leaks=(0.0, 0.0005, 0.002), floor=0.95):
    """Grid-connected annual run: dedicated PV fills the tank in summer, no routine use.
    FAIL if, at any outage start between 1 Nov and 31 Mar, the tank holds less than `floor` of its capacity."""
    P = peak_kw(ctx, "K1+K2"); s = econ.size_hydrogen(E, P, cfg); rows = []
    day = np.arange(H) // 24; winter = (day >= 304) | (day <= 89)
    for sc in scales:
        for lk in leaks:
            st = econ.annual_h2_state(cfg, s["h2_kwh"], s["ely_kw"] * sc, s["pv_ded_kwp"] * sc, ctx["cf"], s["eta_ely"], leak_per_day=lk)
            frac = st / s["h2_kwh"]
            rows.append(dict(pv_scale=sc, pv_kwp=s["pv_ded_kwp"] * sc, ely_kw=s["ely_kw"] * sc, leak_per_day=lk,
                             min_fill_winter=float(frac[winter].min()), fill_on_1_oct=float(frac[273 * 24]), fill_1_jan=float(frac[0]),
                             verdict="PASS" if frac[winter].min() >= floor else "FAIL"))
    return pd.DataFrame(rows), s

def h_year_profile(cfg, ctx, E=40000.0, scale=0.5, leak=0.0, years=1):
    P = peak_kw(ctx, "K1+K2"); s = econ.size_hydrogen(E, P, cfg)
    return econ.annual_h2_state(cfg, s["h2_kwh"], s["ely_kw"] * scale, s["pv_ded_kwp"] * scale, ctx["cf"], s["eta_ely"], leak_per_day=leak, years=years) / s["h2_kwh"]

# ---------------------------------------------------------------- fictional second campus
def campus_b(cfg):
    b = copy.deepcopy(cfg)
    b["meta"]["name"] = "Campus B (FICTIONAL, for the portability demonstration only)"
    for k in b["tiers"]:
        b["tiers"][k]["base_kw"] *= 1.8; b["tiers"][k]["cool_kw_per_c"] *= 0.6
    b["weather"]["t_ref_c"] = 18.0; b["weather"]["heat_wave_add_c"] = 5.0
    b["fleet"]["n_generators_total"] = 6; b["fleet"]["n_generators_serving_critical"] = 2
    b["fleet"]["tank_litres"] = {"low": 600, "mid": 1500, "high": 2500}; b["fleet"]["sizes_kw"] = [800, 500]
    b["occupancy_persons"] = {k: {**v, "mid": v["mid"] * 0.6, "low": v["low"] * 0.6, "high": v["high"] * 0.6} for k, v in b["occupancy_persons"].items()}
    return b


# ---------------------------------------------------------------- extra reads of the cost layer
def voll_threshold(dfc, cfg, voll_grid=np.logspace(-1, 3, 200)):
    """Per source: the lowest VoLL at which adding that source (best size) beats adding nothing. NaN = never up to 1000 USD/kWh."""
    pm = econ.pick("mid"); rows = []
    for k, g in dfc.groupby(["level", "cond", "resupply_h", "source"], sort=False):
        g = g.sort_values("E_add_kwh").reset_index(drop=True)
        u = econ.energy_unit_cost(g["kind"].iloc[0], pm, cfg)
        def J(V):
            return np.array([r["fixed_mid"] + sum(pm[econ.PKEY[D]] * (V * r[f"uns_{D}"] + u * r[f"served_{D}"]) for D in econ.DUR) for _, r in g.iterrows()])
        thr = np.nan
        for V in voll_grid:
            j = J(V)
            if j[1:].min() < j[0] - 1e-9:
                thr = V; break
        rows.append(dict(level=k[0], cond=k[1], resupply_h=k[2], source=k[3], voll_threshold_usd_per_kwh=thr))
    return pd.DataFrame(rows)

def parity(ctr):
    """How many times more expensive is each source than fuel pooling at the smallest size reaching 95%? (Monte Carlo over cost parameters)"""
    rows = []
    for k, g in ctr.groupby(["level", "cond", "resupply_h", "D"], sort=False):
        g = g.set_index("source"); ref = g.loc["Fuel pooling"]
        if not ref["reached"] or ref["E_min_MWh"] == 0: continue
        for s in ("New fuel tanks", "Battery", "Hydrogen chain"):
            if not g.loc[s, "reached"]: continue
            ratio = np.asarray(g.loc[s, "_fxmc"]) / np.asarray(ref["_fxmc"])
            rows.append(dict(level=k[0], cond=k[1], resupply_h=k[2], D=k[3], source=s, ratio_p05=np.percentile(ratio, 5),
                             ratio_median=np.median(ratio), ratio_p95=np.percentile(ratio, 95)))
    return pd.DataFrame(rows)

def battery_vs_hydrogen(cfg, ctx, lv="K1+K2", n_mc=1000, seed=1):
    """No simulation needed: annual fixed cost of battery vs hydrogen chain for the same ADDED delivered energy (and same peak power).
    Returns the table by energy, hours at the mean load, P(hydrogen cheaper) and the mid-parameter crossover energy."""
    P = peak_kw(ctx, lv); pm = econ.pick("mid"); pmc = econ.sample(n_mc, seed)
    mean_load = float(ctx["cond"]["Base"]["L"][lv].mean()); rows = []
    for E in np.geomspace(500, 150000, 40):
        sb = econ.size_battery(E, P, cfg); sh = econ.size_hydrogen(E, P, cfg)
        cb = np.asarray(econ.annual_cost("battery", sb, pmc), float); ch = np.asarray(econ.annual_cost("hydrogen", sh, pmc), float)
        rows.append(dict(level=lv, E_MWh=E / 1000, hours_at_mean_load=E / mean_load, battery_mid=float(econ.annual_cost("battery", sb, pm)),
                         hydrogen_mid=float(econ.annual_cost("hydrogen", sh, pm)), p_hydrogen_cheaper=float((ch < cb).mean()),
                         battery_p05=np.percentile(cb, 5), battery_p95=np.percentile(cb, 95), hydrogen_p05=np.percentile(ch, 5), hydrogen_p95=np.percentile(ch, 95)))
    return pd.DataFrame(rows)

def hydrogen_breakdown(cfg, ctx, lv="K1+K2", which="mid"):
    P = peak_kw(ctx, lv); pm = econ.pick(which); r = pm["discount_rate"]; rows = []
    for E in (2000, 4000, 7000, 10000, 20000, 40000, 80000):
        s = econ.size_hydrogen(E, P, cfg); cr = econ.crf(r, pm["h2_life_y"])
        rows.append(dict(E_MWh=E / 1000, power_ely_fc=(s["ely_kw"] * pm["ely_usd_per_kw"] + s["fc_kw"] * pm["fc_usd_per_kw"]) * cr + (s["ely_kw"] + s["fc_kw"]) * pm["h2_fom_usd_per_kw"],
                         tank=s["h2_kwh"] * pm["h2tank_usd_per_kwh"] * cr, dedicated_pv=s["pv_ded_kwp"] * pm["pv_usd_per_kwp"] * econ.crf(r, pm["pv_life_y"]) + s["pv_ded_kwp"] * pm["pv_fom_usd_per_kwp"],
                         buffer_battery=s["batt_kwh"] * pm["batt_usd_per_kwh"] * cr, h2_kg=s["h2_kg"], pv_kwp=s["pv_ded_kwp"]))
    d = pd.DataFrame(rows); d["total"] = d[["power_ely_fc", "tank", "dedicated_pv", "buffer_battery"]].sum(axis=1)
    d["power_share"] = d["power_ely_fc"] / d["total"]; return d


def diversity_case(cfg, ctx, lv="K1+K2", cond="Base", step=6):
    """Stress case: the diesel sets cannot carry the outage (common-cause failure: contaminated fuel, flooded switchgear, ...).
    Battery and hydrogen then stand alone. q* = how likely that failure must be, per outage, for the added source to pay for itself
    (expected avoided loss at VoLL low/mid/high equals the annual cost). The failure probability itself is NOT known."""
    df = sweep(cfg, ctx, levels=(lv,), conds=(cond,), resup=(None,), sources=("Battery", "Hydrogen chain"), step=step, gens_on=False)
    pm = econ.pick("mid"); rows = []
    for src, g in df.groupby("source"):
        g = g.sort_values("E_add_kwh").reset_index(drop=True); z = g.iloc[0]
        for D in (72, 168, 336):
            ok = g[g[f"surv_{D}"] >= TARGET]
            if not len(ok):
                rows.append(dict(source=src, D=D, reached=False)); continue
            r = ok.iloc[0]; fx = float(econ.annual_cost(r["kind"], r["_size"], pm))
            row = dict(source=src, D=D, reached=True, E_min_MWh=r["E_add_kwh"] / 1000, annual_cost_usd=fx)
            for w in ("low", "mid", "high"):
                V = econ.PARAMS["voll_usd_per_kwh"][{"low": 1, "mid": 2, "high": 3}[w]]
                avoided = sum(pm[econ.PKEY[d]] * V * (z[f"uns_{d}"] - r[f"uns_{d}"]) for d in econ.DUR)
                row[f"q_star_voll_{w}"] = fx / avoided if avoided > 0 else np.nan
            rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- v1.0 self-tests (in addition to ersim.selftest)
def selftest_v1(cfg):
    res = []
    def check(name, cond):
        res.append((name, bool(cond))); assert cond, "SELFTEST FAILED: " + name
    ctx = context(cfg); L = ctx["cond"]["Base"]["L"]["K1+K2"]; starts = np.arange(0, H, 37)
    fl = fleet_numbers(cfg); P = peak_kw(ctx, "K1+K2")
    # 1 hourly energy balance: energy delivered by all sources + unserved = demand
    for src in SOURCES:
        o, size, kind = build_opt(cfg, src, 10000.0, P)
        init = {"h2": o.get("h2_kwh", 0.0)}
        r = ersim.simulate(o, L, ctx["cf"], cfg, 200, starts, init=init)
        got = sum(r["e"].values()) + r["uns_total"]
        check(f"energy balance: sources + unserved = demand ({src})", np.allclose(got, r["dem_total"], atol=1e-6))
    # 2 null is never silently zero
    check("unknown nodes add no load and build no option", ersim.existing_option(cfg) is None and all(v == 0.0 for v in ersim.node_loads(cfg).values()))
    st = ersim.input_status(cfg)
    check("input table keeps unknown nodes as 'to be verified', not as zero", (st[st.input.str.startswith("node N_GEN")].origin == "to be verified on site").all())
    # 3 a source holding no energy fails at hour 0
    r = ersim.simulate(dict(ersim.ZERO), L, ctx["cf"], cfg, 48, starts)
    check("no-energy option fails at hour 0", (r["aut"] == 0).all())
    # 4 same seed -> identical results; different seed -> different solar
    a = baseline(cfg, ctx, step=7)[0]; b = baseline(cfg, context(cfg), step=7)[0]
    check("same seed gives identical baseline table", a.equals(b))
    check("different seed changes the synthetic solar", not np.array_equal(ersim.solar_cf(1), ersim.solar_cf(2)))
    # equal-unit sizing: every option delivers the same added kWh_e
    E = 12345.0; sb = econ.size_battery(E, P, cfg); sh = econ.size_hydrogen(E, P, cfg); sg = econ.size_generator(E, cfg)
    check("equal units: battery delivers E", abs(sb["batt_kwh"] * sb["eta"] - E) < 1e-6)
    check("equal units: hydrogen delivers E", abs(sh["h2_kwh"] * sh["eta_fc"] - E) < 1e-6)
    check("equal units: diesel delivers E", abs(sg["add_litres"] / cfg["sources"]["generator"]["l_per_kwh"] - E) < 1e-6)
    # economics sanity
    pm = econ.pick("mid")
    for kind, sz in (("battery", lambda e: econ.size_battery(e, P, cfg)), ("hydrogen", lambda e: econ.size_hydrogen(e, P, cfg)), ("generator", lambda e: econ.size_generator(e, cfg))):
        c = [float(econ.annual_cost(kind, sz(e), pm)) for e in (1e3, 1e4, 1e5)]
        check(f"fixed cost never falls with storage ({kind})", c[0] <= c[1] <= c[2])
    lo, hi = econ.pick("low"), econ.pick("high")
    check("low cost set <= high cost set (battery)", float(econ.annual_cost("battery", sb, lo)) <= float(econ.annual_cost("battery", sb, hi)))
    check("Monte Carlo is reproducible", np.array_equal(econ.sample(50, 3)["voll_usd_per_kwh"], econ.sample(50, 3)["voll_usd_per_kwh"]))
    check("knee of a straight line is the first point (no false knee)", econ.knee_index([1, 2, 3, 4], [1, 2, 3, 4]) in (0,))
    k = econ.knee_index([1, 2, 3, 4, 5, 6], [0.0, 0.7, 0.9, 0.95, 0.98, 1.0]); check("knee found on a saturating curve", 1 <= k <= 3)
    # more storage never lowers survival (sweep monotone)
    d = sweep(cfg, ctx, levels=("K1+K2",), conds=("Base",), resup=(None,), e_grid=np.array([0, 5000, 20000.]), step=11)
    ok = True
    for s, g in d.groupby("source"):
        g = g.sort_values("E_add_kwh"); ok &= bool((np.diff(g["surv_168"]) >= -1e-9).all())
    check("added storage never lowers 168 h survival", ok)
    # pooled tanks never worse than local tanks
    b = baseline(cfg, ctx, step=7)[0]; l = b[b.option == "Existing sets, local tanks"].reset_index(drop=True); p = b[b.option == "Existing sets, pooled tanks"].reset_index(drop=True)
    check("pooled fuel never worse than local fuel", (p["surv_168"] >= l["surv_168"] - 1e-9).all())
    # H-season: bigger PV never fills worse
    hs, _ = h_season_test(cfg, ctx, scales=(0.5, 1.0), leaks=(0.0,)); check("bigger dedicated PV never lowers winter tank fill", hs["min_fill_winter"].iloc[1] >= hs["min_fill_winter"].iloc[0] - 1e-9)
    return res
