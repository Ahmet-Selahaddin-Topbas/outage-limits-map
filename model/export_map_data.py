"""Data for the map simulator: python model/export_map_data.py -> out/map_data.json

The browser does NOT run the engine. It gets (1) the hourly shapes and loads of the chosen outage start, (2) the set, tank and
source parameters, and (3) engine reference results for a sample of scenarios, against which it checks its own 15-line ledger
(map_ledger.py) when the page opens. Everything else (cost, all-start statistics) stays in panel_data.json from export_panel_data.py."""
import os, sys, json, random
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import numpy as np, ersim, econ, groups as G, analysis as A
from map_ledger import ledger, rule_refill

OUT = os.path.join(HERE, "..", "out")
cfg = ersim.load_config(); cf = ersim.solar_cf()
N = 336; NP = N + 24          # profile length: 336 h of outage plus 23 h so any start hour of the day can be sliced
SEASONS = [dict(id="jan", label="15 Jan", day=14), dict(id="apr", label="16 Apr", day=105), dict(id="jul", label="22 Jul", day=203), dict(id="oct", label="21 Oct", day=294)]   # all Mondays 00:00 (day index % 7 == 0)
for s in SEASONS: assert s["day"] % 7 == 0
LF = cfg["load_calibration"]["intensity_factor"]; LF = {k: LF[k] for k in ("low", "mid", "high")}      # v1.6: factor on the m2-based building load (was: share of rated kW)
PUMP = {"low": 15, "mid": 20, "high": 40}
WF = cfg["water_fire"]; LPK = cfg["sources"]["generator"]["l_per_kwh"]

BLD = ["LAB", "DIN"] + [g["id"] for g in cfg.get("groups_extra", [])]
PVS = G.pv_group_shares(cfg); EXPORT_KWH = float(G.campus_pv_year()["exported"].sum())     # v1.6: groups that carry rooftop PV (assumed split)      # building groups with a whole-building view (v1.3: five added)

def full_year(cond):
    """hourly full-year arrays for each view-independent quantity under one weather condition"""
    heat = cond == "Heat wave"
    T, _ = ersim.temperature(cfg, heat)
    out = {"T": T}
    for gid in BLD:
        g = G.gdef(cfg, gid)
        whole = G.view_loads(cfg, gid, "whole", "mid")[cond]["L"]["K1 only"]       # factor 1.0 -> kW of the building at its m2 share of the measured campus load
        out[gid + "shape"] = whole / G.rated_kw(g)               # per kW of rated; the page multiplies by rated kW and the factor
        if gid in ("LAB", "DIN"): out[gid + "core"] = G.view_loads(cfg, gid, "core")[cond]["L"]["K1 only"]
    return out

FY = {c: full_year(c) for c in ("Base", "Heat wave")}
FYR = {c: {k: np.round(np.asarray(v, float), 6) for k, v in d.items()} for c, d in FY.items()}      # the page carries the load shapes to six decimals: the reference scenarios use the same numbers, so a load that sits exactly on a sizing limit cannot differ by rounding
PROF = {}
for s in SEASONS:
    for c in ("Base", "Heat wave"):
        if c == "Heat wave" and s["id"] != "jul": continue
        a = s["day"] * 24
        PROF[f"{s['id']}|{c}"] = {k: [round(float(x), 6) for x in v[a:a + NP]] for k, v in FY[c].items()}

GROUPS = {}
for gid in BLD + ["PMP"]:
    g = G.gdef(cfg, gid)
    GROUPS[gid] = dict(name=g["name"], short=g.get("short"), n_sets=G.n_sets(g), kva_per_set=g["sets"][0]["kva"], sets=[dict(kva=x["kva"], n=x["n"]) for x in g["sets"]], m2=g.get("m2_closed"), mean_kw_mid=(round(G.group_mean_kw(cfg, g, "mid"), 2) if "m2_closed" in g else None), rated_kw=G.rated_kw(g), kva_total=G.kva_total(g), lf={k: G.factor_of(cfg, g, k) for k in ("low", "mid", "high")}, projected=bool(g.get("projected")), pv=({**{k: round(v, 4) for k, v in PVS[gid].items()}, "kwp_mid": round(cfg["pv_buildings"]["kwp_total"] * PVS[gid]["mid"], 1), "h2_lhv_kwh": round(G.pv_group_h2_lhv_kwh(cfg, gid), 1), "export_kwh_mid": round(EXPORT_KWH * PVS[gid]["mid"])} if gid in PVS else None),
                       tank_l={w: G.tank_litres(g, cfg, w) for w in ("low", "mid", "high")}, sets_status=g["sets_status"], mapping_status=g["mapping_status"])
# mean (base, whole year) and peak (both weathers) of every view: the sizing basis of the add-on sources, as in analysis.sweep
MEANPEAK = {}
for v in G.views_all(cfg):
    for lf in (LF if v[2] == "whole" else {"mid": 0}):
        c = G.group_cfg(cfg, v[1], "mid"); ctx = G.make_ctx(c, v, lf, "mid", cf)
        MEANPEAK[f"{v[0]}|{lf}"] = dict(mean=round(G.mean_load(ctx), 3), peak=round(max(ctx["cond"][k]["L"]["K1 only"].max() for k in ctx["cond"]), 3))
for pu, kw in PUMP.items(): MEANPEAK[f"PMP|{pu}"] = dict(mean=float(kw), peak=float(kw))
SRC = dict(eta_batt=cfg["sources"]["battery"]["eta"], eta_fc=cfg["sources"]["hydrogen"]["eta_fc"], eta_ely=cfg["sources"]["hydrogen"]["eta_ely"], lhv=cfg["indicators"]["h2_lhv_kwh_per_kg"],
           water_l_per_kg=[10, 15], water_ideal=cfg["indicators"]["water_kg_per_kg_h2"], extras=dict(none=0, batt24=24, h72=72, h168=168, pvh2=0))

def view_key(view, lf, pump):
    return f"PMP|{pump}" if view == "PMP" else (f"{view}|{lf}" if view.endswith("whole") else f"{view}|mid")

def scenario(view, lf, tank, pump, season, cond, hod, extra, r, reserve_l=0.0):
    """one scenario -> (load array of 336 h, parameter dict, engine start hour of year)"""
    gid = view.split("-")[0]; kind = "pump" if view == "PMP" else view.split("-")[1]
    g = GROUPS[gid]; fy = FYR[cond]; s0 = next(s for s in SEASONS if s["id"] == season)["day"] * 24 + hod
    if kind == "pump": L = np.full(N, float(PUMP[pump]))
    elif kind == "core": L = g["lf"][lf] * fy[gid + "core"][s0:s0 + N]      # v1.7: the critical part carries the same load-factor uncertainty as the whole building (it was a fixed profile in v1.6)
    else: L = g["lf"][lf] * g["rated_kw"] * fy[gid + "shape"][s0:s0 + N]
    mp = MEANPEAK[view_key(view, lf, pump)]
    if kind == "core": mp = dict(mean=mp["mean"] * g["lf"][lf], peak=mp["peak"] * g["lf"][lf])      # v1.7: sizing follows the load that is served
    p = dict(gen_kw=g["rated_kw"], fuel_kwh=(g["tank_l"][tank] - reserve_l) / LPK)
    e = SRC["extras"][extra]
    if extra == "batt24":
        s = econ.size_battery(e * mp["mean"], mp["peak"], cfg); p.update(batt_kwh=s["batt_kwh"], batt_kw=s["batt_kw"], eta=s["eta"])
    elif extra in ("h72", "h168"):
        s = econ.size_hydrogen(e * mp["mean"], mp["peak"], cfg); p.update(h2_kwh=s["h2_kwh"], fc_kw=s["fc_kw"], eta_fc=s["eta_fc"])
    elif extra == "pvh2":      # v1.6: the hydrogen that the group's share of the measured PV export makes in a year, stored once and held back as the reserve
        assert g["pv"], gid; p.update(h2_kwh=g["pv"]["h2_lhv_kwh"], fc_kw=mp["peak"], eta_fc=SRC["eta_fc"])
    return L, p, s0

def engine(view, L, p, s0, cond, r, cfgv):
    """the full engine on the same scenario: one outage start, 336 h"""
    full = np.zeros(ersim.H); idx = (s0 + np.arange(N)) % ersim.H; full[idx] = L
    o = dict(gen_kw=p["gen_kw"], fuel_kwh=p["fuel_kwh"], l_per_kwh=LPK, **{k: p[k] for k in ("batt_kwh", "batt_kw", "eta", "h2_kwh", "fc_kw", "eta_fc") if k in p})
    if "h2_kwh" in p: o.update(eta_ely=1.0, ely_kw=0.0)
    r_ = ersim.simulate(o, full, cf, cfgv, N, np.array([s0]), refuel_h=r)
    return dict(aut=int(r_["aut"][0]), gen=float(r_["e"]["gen"][0]), batt=float(r_["e"]["batt"][0]), fc=float(r_["e"]["fc"][0]), uns=float(r_["uns_total"][0]))

def make_checks(n=400, seed=7):
    rnd = random.Random(seed); views = ["LAB-whole", "LAB-core", "DIN-whole", "DIN-core", "PMP"] + [v[0] for v in G.views_all(cfg)[5:]]; rows = []
    cfgv = G.group_cfg(cfg, "LAB", "mid")
    for _ in range(n):
        view = rnd.choice(views); lf = rnd.choice(list(LF)); tank = rnd.choice(["low", "mid", "high"]); pump = rnd.choice(list(PUMP))
        season = rnd.choice([s["id"] for s in SEASONS]); cond = "Heat wave" if (season == "jul" and rnd.random() < .4) else "Base"
        hod = rnd.choice([0, 6, 8, 12, 17, 21]); extra = rnd.choice(["none", "none", "batt24", "h72", "h168", "pvh2"]); r = rnd.choice([None, None, 12, 24, 48, 72, 120, 168, 240])
        if extra == "pvh2" and not GROUPS[view.split("-")[0]]["pv"]: extra = "h72"
        res_l = rnd.choice([0.0, 180.0]) if view == "PMP" else 0.0
        L, p, s0 = scenario(view, lf, tank, pump, season, cond, hod, extra, r, res_l)
        eng = engine(view, L, p, s0, cond, r, cfgv); led = ledger(L, p, r)
        assert led["aut"] == eng["aut"] and abs(led["gen"].sum() - eng["gen"]) < 1e-6 * max(1, eng["gen"]) and abs(led["uns"].sum() - eng["uns"]) < 1e-6 * max(1, eng["uns"]), (view, lf, tank, extra, r)
        rows.append(dict(view=view, lf=lf, tank=tank, pump=pump, season=season, cond=cond, hod=hod, extra=extra, r=-1 if r is None else r, reserve_l=res_l,
                         aut=eng["aut"], gen=round(eng["gen"], 2), batt=round(eng["batt"], 2), fc=round(eng["fc"], 2), uns=round(eng["uns"], 2)))
    return rows

def make_rule_checks(n=120, seed=21):
    """v1.4: scenarios where the refill hour comes from the reorder rule (threshold, check interval, delivery time). The page recomputes the order from its own no-truck run."""
    rnd = random.Random(seed); views = ["LAB-whole", "DIN-whole", "PMP"] + [v[0] for v in G.views_all(cfg)[5:]]; rows = []; cfgv = G.group_cfg(cfg, "LAB", "mid")
    for _ in range(n):
        view = rnd.choice(views); lf = rnd.choice(list(LF)); tank = rnd.choice(["low", "mid", "high"]); pump = rnd.choice(list(PUMP))
        season = rnd.choice([s["id"] for s in SEASONS]); cond = "Heat wave" if (season == "jul" and rnd.random() < .4) else "Base"
        hod = rnd.choice([0, 6, 8, 12, 17, 21]); extra = rnd.choice(["none", "none", "batt24", "h72", "h168", "pvh2"]); res_l = rnd.choice([0.0, 180.0]) if view == "PMP" else 0.0
        if extra == "pvh2" and not GROUPS[view.split("-")[0]]["pv"]: extra = "h72"
        th = rnd.choice([1.0, 0.5, 0.3, 0.15]); c = rnd.choice([1, 12, 24]); d = rnd.choice([6, 12, 24, 48, 72])
        L, p, s0 = scenario(view, lf, tank, pump, season, cond, hod, extra, None, res_l); t = rule_refill(ledger(L, p)["fuel_lvl"], p["fuel_kwh"], th, c, d); r = t["r"] if t else None
        eng = engine(view, L, p, s0, cond, r, cfgv); led = ledger(L, p, r)
        assert led["aut"] == eng["aut"] and abs(led["gen"].sum() - eng["gen"]) < 1e-6 * max(1, eng["gen"]) and abs(led["uns"].sum() - eng["uns"]) < 1e-6 * max(1, eng["uns"]), (view, th, c, d)
        rows.append(dict(view=view, lf=lf, tank=tank, pump=pump, season=season, cond=cond, hod=hod, extra=extra, r=-1 if r is None else r, reserve_l=res_l, rule=[th, c, d],
                         aut=eng["aut"], gen=round(eng["gen"], 2), batt=round(eng["batt"], 2), fc=round(eng["fc"], 2), uns=round(eng["uns"], 2)))
    return rows

if __name__ == "__main__":
    checks = make_checks() + make_rule_checks()
    wf = dict(central_tank_t=WF["central_tank_t"], monthly_use_m3=WF["monthly_use_m3"], fire_tank_t=WF["fire_tank_t"], hydrants=WF["hydrants"], use_fraction={"half": WF["outage_water_use_fraction"]["low"], "normal": WF["outage_water_use_fraction"]["mid"]},
              fire_pump_l_per_h=WF["fire_pump_l_per_h"]["mid"], fire_pump_hours=WF["fire_pump_hours_to_cover"], fire_flow=G.FIRE_FLOW, reserve_l=WF["fire_pump_l_per_h"]["mid"] * WF["fire_pump_hours_to_cover"])
    D = dict(meta=dict(note="Scenario results under provided, assumed and synthetic inputs. Not forecasts.", n=N, np=NP), seasons=SEASONS, profiles=PROF, groups=GROUPS, lf=LF, pump_kw=PUMP, l_per_kwh=LPK,
             meanpeak=MEANPEAK, src=SRC, water_fire=wf, checks=checks)
    if True:      # the page reads only these fields; per-set kVA sizes, areas, roof footprints, PV export and the free-text status lines stay out of the file
        WL = ("name", "short", "n_sets", "rated_kw", "lf", "projected", "tank_l")
        D["groups"] = {gid: {**{k: g[k] for k in WL if k in g}, **({"pv": {"h2_lhv_kwh": g["pv"]["h2_lhv_kwh"]}} if g.get("pv") else {"pv": None})} for gid, g in GROUPS.items()}
    os.makedirs(OUT, exist_ok=True); json.dump(D, open(os.path.join(OUT, "map_data.json"), "w"), separators=(",", ":"))
    print(len(checks), "engine reference scenarios (120 with the reorder rule); ledger equals the engine in all of them;", round(os.path.getsize(os.path.join(OUT, "map_data.json")) / 1e3), "KB")
