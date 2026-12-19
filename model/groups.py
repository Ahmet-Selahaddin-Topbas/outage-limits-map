"""groups: v1.1 building-group layer on top of ersim.py / econ.py / analysis.py.

Scope decisions (29 Nov 2026): no fuel resupply and no fuel transfer between sets. Every building group is fed
only by its own sets and its own tanks. The campus is described by building groups (M1-2-3, Yemekhane, water and
fire pumps), each seen as a 'whole building' load (peak = fraction of the sets' rated kW) and, where it applies,
as a 'critical core' load. The v1.0 engine, cost layer and sweep are reused unchanged: one group view is one
run with its own fleet, load and occupancy.

Comparison unit: the set-equivalent (energy and volume anchors), see set_equivalent_table().
Inputs carry status labels in public_config.json: measured / provided / assumed / synthetic.
"""
import copy
import numpy as np
import pandas as pd
import ersim, econ
import analysis as A
from ersim import H, DMAX

KW_PER_KVA = 0.8
SOURCES_V11 = ("New fuel tanks", "Battery", "Hydrogen chain")
GRID_H = (0, 6, 12, 24, 36, 48, 72, 96, 120, 168, 216, 264, 336, 420, 500)    # added hours at the mean load of the view
CO2_PER_L = 2.68


# ---------------------------------------------------------------- group facts
def gdef(cfg, gid):
    return next(g for g in cfg["groups"] + cfg.get("groups_extra", []) if g["id"] == gid)

def views(cfg):
    """The three original groups (v1.1): used by the cost layer and every v1.1 table."""
    return [(v["id"], v["group"], v["kind"]) for v in cfg["views"]]

def views_all(cfg):
    """v1.3: the original views plus the whole-building views of the five added buildings (ledger and map only)."""
    return views(cfg) + [(v["id"], v["group"], v["kind"]) for v in cfg.get("views_extra", [])]

def n_sets(g):
    return sum(s["n"] for s in g["sets"])

def kva_total(g):
    return sum(s["kva"] * s["n"] for s in g["sets"])

def rated_kw(g):
    return kva_total(g) * KW_PER_KVA

def tank_litres(g, cfg, w="mid"):
    """v1.6: documented tank volume x assumed usable fill (low/mid/high). Groups without a documented volume keep the v1.1 L-per-kVA rule."""
    if "tank_l_total" in g: return g["tank_l_total"] * cfg["tank_fill"][w]
    return kva_total(g) * cfg["tank_l_per_kva"][w]


# ---------------------------------------------------------------- v1.6 load calibration (m2 share of the measured campus load)
_MONTH_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
def month_of_hour():
    return np.repeat(np.arange(12), np.array(_MONTH_DAYS) * 24)

def campus_month_kw(cfg):
    """measured monthly mean kW of the campus (Jan-Oct); Nov and Dec take the mean of the measured months (assumed)."""
    kw = [x for x in cfg["load_calibration"]["campus_monthly_mean_kw"]]; known = [x for x in kw if x is not None]; fill = sum(known) / len(known)
    return np.array([fill if x is None else x for x in kw], float)

# ---------------------------------------------------------------- v1.6 building-level PV (assumed split of the measured campus PV)
def campus_pv_year():
    """measured monthly campus PV (Jan-Oct 2026, kWh) from data/campus_pv_rounded.csv (two significant digits): production, self-consumed, exported"""
    import csv, os
    f = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "campus_pv_rounded.csv")
    rows = [r for r in csv.DictReader(open(f, encoding="utf-8")) if r["pv_production_kwh"]]
    g = lambda k: np.array([float(r[k]) for r in rows])
    d = dict(month=[r["month_2026"] for r in rows], production=g("pv_production_kwh"), self_consumed=g("pv_self_consumed_kwh"), exported=g("grid_export_kwh"), imported=g("grid_import_kwh_main_campus"))
    return d

def pv_group_shares(cfg):
    """share of the campus PV per building group: low / mid / high. Split by roof-bearing footprint; the low case adds a fifth building of average footprint
    (the oral list had five, one of them not in the document). Group shares add the buildings of the group (LAB holds the 2.Etap A and B blocks)."""
    pb = cfg["pv_buildings"]["buildings"]; tot = sum(b["footprint_m2"] for b in pb); avg = tot / len(pb); out = {}
    for b in pb:
        o = out.setdefault(b["group"], dict(low=0.0, high=0.0, footprint_m2=0)); o["low"] += b["footprint_m2"] / (tot + avg); o["high"] += b["footprint_m2"] / tot; o["footprint_m2"] += b["footprint_m2"]
    for o in out.values(): o["mid"] = (o["low"] + o["high"]) / 2
    return out

def pv_group_h2_lhv_kwh(cfg, gid, share="mid"):
    """hydrogen energy (LHV kWh) that the group's share of the measured Jan-Oct export makes in a year: the reserve a building-scale store could hold"""
    sh = pv_group_shares(cfg).get(gid)
    return 0.0 if not sh else float(campus_pv_year()["exported"].sum()) * sh[share] * cfg["sources"]["hydrogen"]["eta_ely"]


def m2_share(cfg, g):
    return g["m2_closed"] / cfg["load_calibration"]["campus_closed_m2_total"]

def factor_of(cfg, g, lf):
    """intensity factor of a group: the campus-wide range (0.5, 1, 2) unless the group carries its own (a research lab draws more per m2)"""
    return g.get("intensity_factor", cfg["load_calibration"]["intensity_factor"])[lf]

def group_mean_kw(cfg, g, lf="mid"):
    """annual mean kW of a building group at intensity factor lf: its m2 share of the measured campus mean load x factor"""
    return factor_of(cfg, g, lf) * m2_share(cfg, g) * float(campus_month_kw(cfg).mean())

def calibrated(cfg, g, raw, rawb, lf):
    """hourly kW: lf x m2 share x measured monthly campus mean kW x (raw / monthly mean of the base-case shape). The base case has exactly the measured monthly mean."""
    mo = month_of_hour(); mm = np.array([rawb[mo == m].mean() for m in range(12)])
    return factor_of(cfg, g, lf) * m2_share(cfg, g) * campus_month_kw(cfg)[mo] * raw / mm[mo]


# ---------------------------------------------------------------- loads and occupancy
def _parts(cfg, g, T):
    """Shape of an added building: sum of its assumed parts (profile x (base + cooling x degrees above the reference))."""
    cool = np.maximum(T - cfg["weather"]["t_ref_c"], 0); tot = np.zeros(H)
    for p in g["shape_parts"]:
        s = ersim._shape(p["profile"]); lvl = p["base_kw"] + p["cool_kw_per_c"] * cool
        tot += lvl if p["profile"] == "flat" else s * lvl
    return tot

def view_loads(cfg, gid, kind, lf="mid", pump="mid"):
    """Hourly load (kW) per condition for one view. 'whole': lf x rated kW x (tier shape / its base-case peak);
    'core': tier loads of the core tiers (hydrophors removed from K1, they sit in the pump group); 'pump': fixed kW."""
    g = gdef(cfg, gid)
    Tb, _ = ersim.temperature(cfg, False); Th, mh = ersim.temperature(cfg, True)
    tl = {"Base": ersim.tier_loads(cfg, Tb), "Heat wave": ersim.tier_loads(cfg, Th)}
    masks = {"Base": np.ones(H, bool), "Heat wave": mh}
    out = {}
    for cond, t in tl.items():
        if kind == "pump":
            L = np.full(H, float(g["fixed_kw"][pump]))
        elif kind == "core":
            L = sum(t[k] for k in g["core_tiers"]) - (cfg["hydrophor_kw"] if "K1" in g["core_tiers"] else 0.0)
            if "core_share_of_mean" in g:
                # v1.6: a critical part is a SCENARIO (a share of the building's own mean load), not a claim about what sits in the building. Shape: always-on tier pattern.
                base = sum(tl["Base"][k] for k in g["core_tiers"]) - (cfg["hydrophor_kw"] if "K1" in g["core_tiers"] else 0.0)
                L = L * (g["core_share_of_mean"] * group_mean_kw(cfg, g, "mid") / float(np.mean(base)))
        elif "shape_parts" in g:
            # v1.3 added buildings: shape from assumed parts (always-on + daytime), same peak normalisation as the first groups
            Tc = {"Base": Tb, "Heat wave": Th}[cond]; Tbase = Tb
            raw = _parts(cfg, g, Tc); rawb = _parts(cfg, g, Tbase)
            L = calibrated(cfg, g, raw, rawb, lf)
        else:
            raw = sum(t[k] for k in g["shape_tiers"]); rawb = sum(tl["Base"][k] for k in g["shape_tiers"])
            L = calibrated(cfg, g, raw, rawb, lf)
        out[cond] = dict(L={"K1 only": np.asarray(L, float)}, mask=masks[cond])
    return out

def view_occ(cfg, gid, w="mid"):
    o = A.occupancy(cfg, w)
    return sum((o[k] for k in gdef(cfg, gid)["persons_tiers"]), np.zeros(H))     # added buildings: no occupancy data, 0 (not used by the ledger)

def persons_totals(cfg, gid):
    return {w: sum(cfg["occupancy_persons"][k][w] for k in gdef(cfg, gid)["persons_tiers"]) for w in ("low", "mid", "high")}


# ---------------------------------------------------------------- config of one group run
def group_cfg(cfg, gid, tank="mid", pv_share=0.0):
    """Copy of cfg whose 'fleet' block describes only this group's sets (so analysis.fleet_numbers returns the group's
    own gen_kw and own tanks: no pooling). pv_share > 0 gives the group that share of the existing PV AND allows it in an outage."""
    c = copy.deepcopy(cfg); g = gdef(c, gid)
    sizes = [s["kva"] * KW_PER_KVA for s in g["sets"] for _ in range(s["n"])]
    per_set = {w: tank_litres(g, c, w) / n_sets(g) for w in ("low", "mid", "high")}
    per_set["mid"] = per_set[tank]
    c["fleet"] = dict(n_generators_total=len(sizes), n_generators_serving_critical=len(sizes), tank_litres=per_set,
                      sizes_kw=sizes, origin=f"v1.1 group {gid}: own sets and tanks only")
    c["sources"]["solar"]["kwp"] = cfg["sources"]["solar"]["kwp"] * pv_share
    c["pv_usable_in_outage"] = pv_share > 0
    return c

def pv_shares(cfg):
    """Existing PV allocated to groups in proportion to rated kW (assumed; only used in the PV-in-outage scenario)."""
    tot = sum(rated_kw(g) for g in cfg["groups"])
    return {g["id"]: rated_kw(g) / tot for g in cfg["groups"]}

def make_ctx(cfg, view, lf="mid", pump="mid", cf=None):
    vid, gid, kind = view
    return dict(cf=ersim.solar_cf() if cf is None else cf, cond=view_loads(cfg, gid, kind, lf, pump))

def mean_load(ctx):
    return float(ctx["cond"]["Base"]["L"]["K1 only"].mean())


# ---------------------------------------------------------------- baseline: existing sets only
def baseline_view(cfg, view, lf="mid", tank="mid", pump="mid", pv_share=0.0, step=1, cf=None, refuel_h=None):
    vid, gid, kind = view
    c = group_cfg(cfg, gid, tank, pv_share); ctx = make_ctx(c, view, lf, pump, cf); fl = A.fleet_numbers(c)
    g = gdef(c, gid); rows = []
    for cond in ("Base", "Heat wave"):
        cc = ctx["cond"][cond]; starts = np.arange(0, H, step); starts = starts[cc["mask"][starts]]
        o = dict(gen_kw=fl["gen_kw"], fuel_kwh=fl["local_kwh"], l_per_kwh=fl["l_per_kwh"], pv_kwp=c["sources"]["solar"]["kwp"])
        r = ersim.simulate(o, cc["L"]["K1 only"], ctx["cf"], c, DMAX, starts, refuel_h, occ=view_occ(c, gid))
        rows.append(dict(view=vid, lf=lf, tank=tank, pump=pump, pv_share=pv_share, refuel_h=("none" if refuel_h is None else refuel_h), cond=cond, rated_kw=rated_kw(g), tank_l=fl["local_l"],
                         full_tank_h_at_rated=fl["local_l"] / (rated_kw(g) * fl["l_per_kwh"]), mean_load_kw=float(cc["L"]["K1 only"].mean()),
                         peak_load_kw=float(cc["L"]["K1 only"].max()), aut_median_h=float(np.median(r["aut"])),
                         aut_p10_h=float(np.percentile(r["aut"], 10)), aut_min_h=int(r["aut"].min()),
                         **{f"surv_{D}": float((r["aut"] >= D).mean()) for D in econ.DUR}))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- sweep of one view
def run_view(cfg, view, lf="mid", tank="mid", pump="mid", pv_share=0.0, step=A.STEP, sources=SOURCES_V11, grid_h=GRID_H,
             conds=("Base", "Heat wave"), gens_on=True, cf=None, leak=0.0):
    vid, gid, kind = view
    c = group_cfg(cfg, gid, tank, pv_share); ctx = make_ctx(c, view, lf, pump, cf)
    grid = np.array(grid_h, float) * mean_load(ctx)
    occ = view_occ(c, gid); old = A.level_occ
    A.level_occ = lambda cfg_, lv_: occ
    try:
        df = A.sweep(c, ctx, levels=("K1 only",), conds=conds, resup=(None,), sources=sources, e_grid=grid, step=step, gens_on=gens_on, leak=leak)
    finally:
        A.level_occ = old
    df["level"] = vid
    return df, c, ctx

def run_all_views(cfg, cf=None, **kw):
    parts = []
    for v in views(cfg):
        df, _, _ = run_view(cfg, v, cf=cf, **kw); parts.append(df)
    return pd.concat(parts, ignore_index=True)


# ---------------------------------------------------------------- set-equivalent: equal energy and equal volume
def set_equivalent_table(cfg, tank="mid"):
    """One group's diesel tanks vs hydrogen on two equal bases. Equal energy: same delivered kWh_e and same kW.
    Equal volume: same litres of tank, filled with compressed hydrogen. All hydrogen figures are assumed (gas only)."""
    l = cfg["sources"]["generator"]["l_per_kwh"]; h = cfg["sources"]["hydrogen"]; lhv = cfg["indicators"]["h2_lhv_kwh_per_kg"]
    d = cfg["indicators"]["h2_density_kg_m3"]; rows = []
    for g in cfg["groups"]:
        L = tank_litres(g, cfg, tank); E = L / l; kw = rated_kw(g)
        kg_eq_energy = E / (lhv * h["eta_fc"])
        row = dict(group=g["id"], sets=n_sets(g), rated_kw=kw, tank_litres=L, energy_MWh_e=E / 1000, hours_at_rated=E / kw,
                   h2_kg_equal_energy=kg_eq_energy, fuel_cell_kw_equal=kw)
        for k, rho in (("350bar", d["350bar"]), ("700bar", d["700bar"])):
            kg = L / 1000.0 * rho; Eh = kg * lhv * h["eta_fc"]
            row[f"h2_kg_equal_volume_{k}"] = kg; row[f"energy_equal_volume_{k}_MWh_e"] = Eh / 1000; row[f"share_of_diesel_{k}"] = Eh / E
        row["gas_volume_m3_equal_energy_350bar"] = kg_eq_energy / d["350bar"]; row["gas_volume_m3_equal_energy_700bar"] = kg_eq_energy / d["700bar"]
        row["gas_to_diesel_volume_ratio_350bar"] = row["gas_volume_m3_equal_energy_350bar"] / (L / 1000.0)
        row["gas_to_diesel_volume_ratio_700bar"] = row["gas_volume_m3_equal_energy_700bar"] / (L / 1000.0)
        rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- hydrogen: seasonal filling and extension in an outage
def h_fill_and_extension(cfg, view, hours_added=(24, 72, 168, 336), scales=(1.0, 0.5), leaks=(0.0005, 0.002), cf=None, step=3):
    """For each added tank size (E = hours_added x mean load): dedicated PV and electrolyser from econ.size_hydrogen, fill state through the
    year (steady state), share of the existing PV array needed, and autonomy of the group with diesel first, hydrogen behind (winter and summer starts)."""
    vid, gid, kind = view
    c = group_cfg(cfg, gid); ctx = make_ctx(c, view, "mid", "mid", cf); P = float(max(ctx["cond"][k]["L"]["K1 only"].max() for k in ctx["cond"]))
    Lbar = mean_load(ctx); fl = A.fleet_numbers(c); cfv = ctx["cf"]; occ = view_occ(c, gid)
    pv_total = cfg["sources"]["solar"]["kwp"]; rows = []
    day = np.arange(H) // 24; winter = (day >= 304) | (day <= 59); summer = (day >= 152) & (day <= 243)
    for hh in hours_added:
        E = hh * Lbar; s = econ.size_hydrogen(E, P, c)
        og = dict(gen_kw=fl["gen_kw"], fuel_kwh=fl["local_kwh"], l_per_kwh=fl["l_per_kwh"])
        oh = dict(og); oh.update(h2_kwh=s["h2_kwh"], fc_kw=s["fc_kw"], eta_fc=s["eta_fc"], eta_ely=s["eta_ely"], ely_kw=s["ely_kw"], batt_kwh=s["batt_kwh"], batt_kw=s["batt_kw"], eta=s["eta"])
        for sc in scales:
            for lk in leaks:
                st = econ.annual_h2_state(c, s["h2_kwh"], s["ely_kw"] * sc, s["pv_ded_kwp"] * sc, cfv, s["eta_ely"], leak_per_day=lk)
                frac = st / s["h2_kwh"]
                row = dict(view=vid, hours_added=hh, E_MWh_e=E / 1000, h2_kg=s["h2_kg"], fc_kw=s["fc_kw"], pv_ded_kwp=s["pv_ded_kwp"] * sc,
                           ely_kw=s["ely_kw"] * sc, pv_scale=sc, leak_per_day=lk, share_of_existing_pv=s["pv_ded_kwp"] * sc / pv_total,
                           electricity_in_MWh=s["h2_kwh"] / s["eta_ely"] / 1000, fill_30sep=float(frac[273 * 24 + 23]),
                           min_fill_winter=float(frac[winter].min()))
                for cond in ("Base", "Heat wave"):
                    cc = ctx["cond"][cond]; starts = np.arange(0, H, step); starts = starts[cc["mask"][starts]]
                    r0 = ersim.simulate(og, cc["L"]["K1 only"], cfv, c, DMAX, starts, None)
                    r1 = ersim.simulate(oh, cc["L"]["K1 only"], cfv, c, DMAX, starts, None, init={"h2": st[starts]})
                    wmask = winter[starts]; smask = summer[starts]
                    tag = "base" if cond == "Base" else "heat"
                    row[f"aut_diesel_median_{tag}"] = float(np.median(r0["aut"]))
                    row[f"aut_with_h2_median_{tag}"] = float(np.median(r1["aut"])); row[f"aut_with_h2_p10_{tag}"] = float(np.percentile(r1["aut"], 10))
                    row[f"added_h_median_{tag}"] = float(np.median(r1["aut"] - r0["aut"]))
                    if cond == "Base":
                        row["aut_with_h2_median_winter_start"] = float(np.median(r1["aut"][wmask])) if wmask.any() else np.nan
                        row["aut_with_h2_median_summer_start"] = float(np.median(r1["aut"][smask])) if smask.any() else np.nan
                rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- reads of the cost layer on the group views
def decision_map_cap(dfc, cfg, caps=(None, 2, 3, 5)):
    """Cheapest source to reach each continuity target when each building may hold at most `cap` x its existing diesel
    (cap None = no limit). The diesel option is then excluded where it needs more stock than the cap allows."""
    ctr = A.cost_to_reach(dfc); rows = []
    exist = {}
    for v in views(cfg):
        vid, gid, kind = v; c = group_cfg(cfg, gid)
        exist[vid] = A.fleet_numbers(c)["local_kwh"]
    for cap in caps:
        t = ctr.copy()
        if cap is not None:
            bad = (t["source"] == "New fuel tanks") & (t["E_min_MWh"] * 1000 > (cap - 1) * t["level"].map(exist))
            t.loc[bad, ["reached", "E_min_MWh", "fixed_mid", "fixed_p05", "fixed_p95"]] = [False, np.nan, np.inf, np.inf, np.inf]
            t.loc[bad, "_fxmc"] = t.loc[bad, "_fxmc"].apply(lambda a: np.full(len(a), np.inf))
        dm = A.decision_map(t, srcs=list(SOURCES_V11)); dm.insert(0, "diesel_stock_cap_x_existing", "none" if cap is None else cap)
        rows.append(dm)
    return pd.concat(rows, ignore_index=True)

def carbon_price(dfc, cfg):
    """USD per tonne CO2 at which the hydrogen chain would cost the same as extra diesel tanks for the same continuity target:
    (annual cost H2 - annual cost diesel) / expected yearly diesel CO2 avoided. Expected = sum over outage bins of p_D x (extra energy
    served by the added diesel) x l/kWh x 2.68 kg/L. Hydrogen is taken as zero-emission (filled from PV). Mid parameters."""
    pm = econ.pick("mid"); ctr = A.cost_to_reach(dfc); rows = []
    l = cfg["sources"]["generator"]["l_per_kwh"]
    for (lv, cond, D), g in ctr.groupby(["level", "cond", "D"]):
        g = g.set_index("source")
        if not (g.loc["Hydrogen chain", "reached"] and g.loc["New fuel tanks", "reached"]): continue
        Ed = g.loc["New fuel tanks", "E_min_MWh"] * 1000
        if Ed <= 0: continue
        sub = dfc[(dfc.level == lv) & (dfc.cond == cond) & (dfc.source == "New fuel tanks")]
        r0 = sub[sub.E_add_kwh == 0].iloc[0]; rd = sub[np.isclose(sub.E_add_kwh, Ed)].iloc[0]
        extra = sum(pm[econ.PKEY[d]] * (rd[f"served_{d}"] - r0[f"served_{d}"]) for d in econ.DUR)       # kWh/yr from added diesel
        t_co2 = extra * l * CO2_PER_L / 1000.0
        dc = g.loc["Hydrogen chain", "fixed_mid"] - g.loc["New fuel tanks", "fixed_mid"]
        rows.append(dict(view=lv, cond=cond, D=D, extra_cost_h2_usd_yr=dc, avoided_co2_t_yr=t_co2,
                         carbon_price_usd_per_t=(dc / t_co2) if t_co2 > 0 else np.nan))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- water and fire pumps
def water_view(cfg, cf=None):
    wf = cfg["water_fire"]; rows = []
    base_m3_h = wf["monthly_use_m3"] / 720.0
    for w in ("low", "mid", "high"):
        rows.append(dict(item="Central tank hours at outage use", scenario=w, hours=wf["central_tank_t"] / (base_m3_h * wf["outage_water_use_fraction"][w])))
    pv = ("PMP", "PMP", "pump")
    for pump in ("low", "mid", "high"):
        for tank in ("low", "mid", "high"):
            b = baseline_view(cfg, pv, "mid", tank, pump, step=3, cf=cf); b = b[b.cond == "Base"].iloc[0]
            rows.append(dict(item="Pump-set autonomy median (electricity for hydrophors)", scenario=f"pump {pump} / tank {tank}", hours=b["aut_median_h"]))
    res = wf["fire_pump_l_per_h"]["mid"] * wf["fire_pump_hours_to_cover"]
    c = group_cfg(cfg, "PMP"); ctx = make_ctx(c, pv, cf=cf); fl = A.fleet_numbers(c)
    starts = np.arange(0, H, 3)
    for r_l in (0.0, res):
        o = dict(gen_kw=fl["gen_kw"], fuel_kwh=fl["local_kwh"] - r_l / fl["l_per_kwh"], l_per_kwh=fl["l_per_kwh"])
        r = ersim.simulate(o, ctx["cond"]["Base"]["L"]["K1 only"], ctx["cf"], c, DMAX, starts)
        rows.append(dict(item=f"Pump-set autonomy median, fire reserve {r_l:.0f} L", scenario="mid", hours=float(np.median(r["aut"]))))
    rows.append(dict(item="Fire tank hours at 150 m3/h (assumed flow)", scenario="assumed", hours=wf["fire_tank_t"] / 150.0))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- fire event test and hydrogen water ledger (v1.2)
FIRE_FLOW = {"low": 100.0, "mid": 150.0, "high": 250.0}   # m3/h while fighting a fire: ASSUMED

def fire_event(cfg, cf=None):
    """Can a fire that starts at outage hour t be fought for D hours?  Needs (1) a pump with power or fuel, (2) water in the fire tank.
    Diesel fire pump: its fuel reserve is set aside from the pump-set tank (this lowers hydrophor electricity hours; shown in water_fire).
    Electric fire pump: works only while the pump set still has fuel.  Hydrant-to-pump link is ASSUMED, to be confirmed on site."""
    wf = cfg["water_fire"]; rows = []
    pv = ("PMP", "PMP", "pump"); c = group_cfg(cfg, "PMP"); ctx = make_ctx(c, pv, cf=cf); fl = A.fleet_numbers(c)
    starts = np.arange(0, H, 3); L = ctx["cond"]["Base"]["L"]["K1 only"]
    res_l = wf["fire_pump_l_per_h"]["mid"] * wf["fire_pump_hours_to_cover"]
    def aut(reserve):
        o = dict(gen_kw=fl["gen_kw"], fuel_kwh=fl["local_kwh"] - reserve / fl["l_per_kwh"], l_per_kwh=fl["l_per_kwh"])
        return np.array(ersim.simulate(o, L, ctx["cf"], c, DMAX, starts)["aut"])
    a_el = aut(0.0); a_di = aut(res_l)
    for fl_name, q in FIRE_FLOW.items():
        tank_h = wf["fire_tank_t"] / q
        rows.append(dict(pump="diesel fire pump (reserve set aside)", flow=fl_name, flow_m3_h=q, hours_of_firefighting_from_tank=tank_h,
                         hours_of_firefighting_from_pump_fuel=wf["fire_pump_hours_to_cover"],
                         limiting="fire tank" if tank_h < wf["fire_pump_hours_to_cover"] else "pump fuel reserve",
                         last_outage_hour_median=float(DMAX), last_outage_hour_p10=float(DMAX),
                         hydrophor_hours_median_after_reserve=float(np.median(a_di))))
        rows.append(dict(pump="electric fire pump (no reserve)", flow=fl_name, flow_m3_h=q, hours_of_firefighting_from_tank=tank_h,
                         hours_of_firefighting_from_pump_fuel=np.nan, limiting="fire tank, and pump-set fuel",
                         last_outage_hour_median=float(np.median(a_el)), last_outage_hour_p10=float(np.percentile(a_el, 10)),
                         hydrophor_hours_median_after_reserve=float(np.median(a_el))))
    return pd.DataFrame(rows)

def h2_water(cfg, hours=(24, 72, 168, 336)):
    """Water to make the hydrogen for a tank sized in hours of the core load. Stoichiometric 9 kg/kg (ideal); 10 to 15 L/kg with treatment losses ASSUMED.
    Taken from the mains while the grid is up (sunny months), never from the central or the fire tank."""
    ind = cfg["indicators"]; eta = cfg["sources"]["hydrogen"]["eta_fc"]; v = ("LAB-core", "LAB", "core")
    mean = float(make_ctx(group_cfg(cfg, "LAB"), v)["cond"]["Base"]["L"]["K1 only"].mean()); rows = []
    for h in hours:
        e = h * mean; kg = e / (ind["h2_lhv_kwh_per_kg"] * eta)
        rows.append(dict(tank_hours=h, delivered_mwh=e / 1000, h2_kg=kg, water_t_ideal=kg * ind["water_kg_per_kg_h2"] / 1000,
                         water_t_low=kg * 10 / 1000, water_t_high=kg * 15 / 1000,
                         share_of_central_tank_high=kg * 15 / 1000 / cfg["water_fire"]["central_tank_t"],
                         share_of_monthly_use_high=kg * 15 / 1000 / cfg["water_fire"]["monthly_use_m3"]))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- self-tests (v1.1)
def selftest_v11(cfg):
    res = []
    def check(name, cond):
        res.append((name, bool(cond))); assert cond, "SELFTEST v1.1 FAILED: " + name
    lab, din, pmp = gdef(cfg, "LAB"), gdef(cfg, "DIN"), gdef(cfg, "PMP")
    check("rated kW = 0.8 x kVA of the pooled sets, a multiple of 50", all(abs(rated_kw(g) - 0.8 * sum(s["kva"] * s["n"] for s in g["sets"])) < 1e-9 and abs(rated_kw(g) % 50) < 1e-9 for g in (lab, din, pmp)))
    c = group_cfg(cfg, "LAB"); fl = A.fleet_numbers(c)
    check("group fleet = own sets and own tanks only (no pooling)", abs(fl["local_l"] - tank_litres(lab, cfg)) < 1e-6 and abs(fl["pooled_l"] - fl["local_l"]) < 1e-6 and abs(fl["gen_kw"] - rated_kw(lab)) < 1e-9)
    full_h = fl["local_l"] / (rated_kw(lab) * fl["l_per_kwh"])
    check("a full tank at rated load lasts between 4 and 12 hours at 0.27 L/kWh (plausible range for a set with its own tank)", 4 < tank_litres(lab, cfg, "high") / (rated_kw(lab) * fl["l_per_kwh"]) < 12)
    L = view_loads(cfg, "LAB", "whole", "high")["Base"]["L"]["K1 only"]
    Lm = view_loads(cfg, "LAB", "whole", "mid")["Base"]["L"]["K1 only"]; mo = month_of_hour()
    check("whole-building load: in every month the base-case mean equals the m2 share of the measured campus monthly mean (mid factor)", all(abs(Lm[mo == m].mean() - m2_share(cfg, lab) * campus_month_kw(cfg)[m]) < 1e-6 for m in range(12)))
    check("whole-building load scales linearly with the intensity factor (high = 2 x mid)", abs(L.mean() / Lm.mean() - 2.0) < 1e-9)
    check("m2 shares of the modelled buildings add to less than 1 (the campus meter carries more than these buildings)", sum(m2_share(cfg, gdef(cfg, k)) for k in ("LAB", "DIN", "REK", "ILT", "YAD", "LIB")) < 1)
    core = view_loads(cfg, "LAB", "core")["Base"]["L"]["K1 only"]
    check("critical core stays below the set rating and above zero", 0 < core.min() and core.max() < rated_kw(lab))
    check("pump view is flat at the assumed kW", np.ptp(view_loads(cfg, "PMP", "pump")["Base"]["L"]["K1 only"]) < 1e-12)
    v = ("LAB-core", "LAB", "core"); cf = ersim.solar_cf()
    b_lo = baseline_view(cfg, ("LAB-whole", "LAB", "whole"), "low", step=24, cf=cf); b_hi = baseline_view(cfg, ("LAB-whole", "LAB", "whole"), "high", step=24, cf=cf)
    check("heavier building load shortens autonomy", b_hi.aut_median_h.iloc[0] < b_lo.aut_median_h.iloc[0])
    b_pv_off = baseline_view(cfg, v, step=24, pv_share=0.0, cf=cf).aut_median_h.iloc[0]
    c_pv = group_cfg(cfg, "LAB", pv_share=0.5); c_pv["pv_usable_in_outage"] = False
    check("PV is ignored in an outage unless islanding is allowed", c_pv["sources"]["solar"]["kwp"] > 0 and not c_pv["pv_usable_in_outage"])
    b_pv_on = baseline_view(cfg, v, step=24, pv_share=0.5, cf=cf).aut_median_h.iloc[0]
    check("allowing PV in an outage never shortens autonomy", b_pv_on >= b_pv_off - 1e-9)
    df, _, ctx = run_view(cfg, v, step=24, sources=("New fuel tanks", "Hydrogen chain"), conds=("Base",), grid_h=(0, 24, 72, 168), cf=cf)
    d = df[df.source == "New fuel tanks"].sort_values("E_add_kwh")
    check("adding diesel never lowers continuity at 168 h", (np.diff(d["surv_168"].to_numpy()) >= -1e-9).all())
    hh = df[df.source == "Hydrogen chain"].sort_values("E_add_kwh")
    check("hydrogen chain never lowers continuity at 168 h", (np.diff(hh["surv_168"].to_numpy()) >= -1e-9).all())
    check("served energy never exceeds demand", all(df[f"served_{D}"].le(ctx["cond"]["Base"]["L"]["K1 only"].mean() * D * 1.5).all() for D in econ.DUR))
    c0 = group_cfg(cfg, "LAB"); P = float(core.max()); s = econ.size_hydrogen(24 * mean_load(ctx), P, c0)
    check("hydrogen energy balance: kg x 33.3 x efficiency = delivered kWh_e", abs(s["h2_kg"] * cfg["indicators"]["h2_lhv_kwh_per_kg"] * s["eta_fc"] - 24 * mean_load(ctx)) < 1e-6)
    se = set_equivalent_table(cfg)
    check("equal-volume hydrogen holds 10-20 % of diesel's energy at 350-700 bar", se["share_of_diesel_350bar"].between(0.08, 0.14).all() and se["share_of_diesel_700bar"].between(0.14, 0.22).all())
    pm = se.set_index("group")
    check("equal-energy hydrogen: fuel cell kW equals the group's rated kW; for the pump group the kg of hydrogen equal the tank energy", abs(pm.loc["PMP", "fuel_cell_kw_equal"] - rated_kw(pmp)) < 1e-9 and abs(pm.loc["PMP", "h2_kg_equal_energy"] - tank_litres(pmp, cfg) / 0.27 / (33.3 * 0.5)) < 1e-6)
    l1 = tank_litres(gdef(cfg, "YAD"), cfg, "high")
    check("one building set at equal energy: litres / 0.27 = kWh_e, and kWh_e / (33.3 x 0.5) = kg of hydrogen", abs(l1 / 0.27 / (33.3 * 0.5) - (l1 / 0.27) / 16.65) < 1e-9 and l1 > 0)
    fe = fire_event(cfg, cf=cf); h2w = h2_water(cfg)
    check("fire tank hours = tank / flow", all(abs(r.hours_of_firefighting_from_tank - cfg["water_fire"]["fire_tank_t"] / r.flow_m3_h) < 1e-9 for r in fe.itertuples()))
    check("setting aside a diesel reserve for the fire pump shortens hydrophor hours", fe[fe.pump.str.startswith("diesel")].hydrophor_hours_median_after_reserve.max() < fe[fe.pump.str.startswith("electric")].hydrophor_hours_median_after_reserve.min())
    check("hydrogen water ledger: ideal water = 9 kg per kg H2 and grows with tank size", all(abs(r.water_t_ideal - r.h2_kg * 9 / 1000) < 1e-9 for r in h2w.itertuples()) and h2w.water_t_ideal.is_monotonic_increasing)
    check("hydrogen water for a 336 h core tank stays below 5 % of the central tank (not a volume constraint)", h2w.share_of_central_tank_high.max() < 0.05)
    b0 = baseline_view(cfg, ("LAB-core", "LAB", "core"), step=24, cf=cf); bR = baseline_view(cfg, ("LAB-core", "LAB", "core"), step=24, cf=cf, refuel_h=48)
    check("resupply before the tank is empty adds time; after it is empty adds nothing", bR[bR.cond == "Base"].aut_median_h.iloc[0] > b0[b0.cond == "Base"].aut_median_h.iloc[0] and
          baseline_view(cfg, ("LAB-core", "LAB", "core"), step=24, cf=cf, refuel_h=300)[lambda d: d.cond == "Base"].aut_median_h.iloc[0] == b0[b0.cond == "Base"].aut_median_h.iloc[0])
    import copy as _cp
    vv = ("LAB-core", "LAB", "core"); c0 = group_cfg(cfg, "LAB"); cx = make_ctx(c0, vv, cf=cf); f0 = A.fleet_numbers(c0); Lc = cx["cond"]["Base"]["L"]["K1 only"]
    sz = econ.size_hydrogen(72 * float(Lc.mean()), float(Lc.max()), c0)
    oo = dict(gen_kw=f0["gen_kw"], fuel_kwh=f0["local_kwh"], l_per_kwh=f0["l_per_kwh"], **{k: sz[k] for k in ("h2_kwh", "fc_kw", "eta_fc", "eta_ely", "ely_kw")})
    st = np.arange(0, H, 97); ca = _cp.deepcopy(c0); cb = _cp.deepcopy(c0); ca["h2_behind_diesel"] = True; cb["h2_behind_diesel"] = False
    ra = ersim.simulate(oo, Lc, cx["cf"], ca, DMAX, st); rb = ersim.simulate(oo, Lc, cx["cf"], cb, DMAX, st)
    check("dispatch order does not change autonomy without resupply", (ra["aut"] == rb["aut"]).all())
    check("hydrogen behind diesel: hydrogen is used only after the diesel tank is empty (less hydrogen used than hydrogen first, same horizon of 150 h)",
          ersim.simulate(oo, Lc, cx["cf"], ca, 150, st)["e"]["fc"].sum() < ersim.simulate(oo, Lc, cx["cf"], cb, 150, st)["e"]["fc"].sum())
    ra2 = ersim.simulate(oo, Lc, cx["cf"], ca, DMAX, st, refuel_h=100); rb2 = ersim.simulate(oo, Lc, cx["cf"], cb, DMAX, st, refuel_h=100)
    check("with a resupply, keeping diesel first lasts at least as long as hydrogen first", (ra2["aut"] >= rb2["aut"]).all() and ra2["aut"].mean() > rb2["aut"].mean())
    return res
