"""Robustness over sampled worlds and the reorder rule: python model/export_robustness.py -> out/robustness.json

Deep-uncertainty reading of the same ledger the map uses (map_ledger.py). Instead of three values per unknown, N_WORLDS worlds are drawn
uniformly inside the TESTED ranges (no probabilities are claimed: the ranges are unknown, not distributed), every option is run on the same
worlds (paired comparison), and the result is summarised as shares, quantiles and first-order variance shares.
Unknowns: whole-building load factor 0.5-2.0 on the m2-based load, usable tank fill 80-100 % of the documented volume, outage start any hour of the year (normal weather),
pump-house load 15-40 kW. Heat wave is not sampled (one-at-a-time in the map). Scenario results under assumed inputs, not forecasts."""
import os, sys, json
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import numpy as np, econ, ersim
import export_map_data as X
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "out")
from map_ledger import ledger, rule_refill

N_WORLDS = 1000; N_RULE = 300; SEED = 2026; N = X.N; LPK = X.LPK
VIEWS = ["LAB-whole", "LAB-core", "DIN-whole", "DIN-core"] + [v[0] for v in X.G.views_all(X.cfg)[5:]] + ["PMP"]
OPTS = [("none", "No extra source"), ("batt24", "Battery, 24 h"), ("h72", "Hydrogen, 72 h"), ("h168", "Hydrogen, 168 h")]
THS = [1.0, 0.5, 0.3, 0.15]; CHK = [1, 12, 24]; DEL = [6, 12, 24, 48, 72]
LF = (0.5, 2.0); TK = (0.8, 1.0); PU = (15.0, 40.0)      # v1.6: LF = factor on the m2-based load; TK = usable fill of the documented tank

def worlds(n=N_WORLDS, seed=SEED):
    r = np.random.default_rng(seed)
    return dict(lf=r.uniform(*LF, n), tk=r.uniform(*TK, n), pu=r.uniform(*PU, n), s0=r.integers(0, ersim.H - N - 1, n))

def factor(g, lf):
    """sampled campus-wide factor (0.5 to 2.0) -> this group's factor: the same position inside the group's own range (low 0.5, mid 1, high = its upper bound)"""
    hi = g["lf"]["high"]; return lf if hi == LF[1] else 0.5 + (lf - 0.5) * (hi - 0.5) / (LF[1] - 0.5)

def build(view, lf, tk, pu, s0, extra="none", core_scale=1.0):
    """one world -> (load, params). Same arithmetic as export_map_data.scenario with continuous load share and tank ratio."""
    gid = view.split("-")[0]; kind = "pump" if view == "PMP" else view.split("-")[1]; g = X.GROUPS[gid]; fy = X.FY["Base"]
    if kind != "pump": lf = factor(g, lf)
    if kind == "pump": L = np.full(N, float(pu)); mp = dict(mean=float(pu), peak=float(pu))
    elif kind == "core":
        # v1.6: the assumed core (about 99 kW) cannot exceed the whole building of the same world (whole = factor x m2-based load), so it is capped at it
        # v1.7: the critical part carries the same load-factor uncertainty as the whole building (in v1.6 only the cap did, so its spread was too narrow)
        L = lf * np.minimum(core_scale * fy[gid + "core"][s0:s0 + N], g["rated_kw"] * fy[gid + "shape"][s0:s0 + N]); m = X.MEANPEAK[f"{view}|mid"]; mp = dict(mean=m["mean"] * lf, peak=m["peak"] * lf)
    else:
        L = lf * g["rated_kw"] * fy[gid + "shape"][s0:s0 + N]; m = X.MEANPEAK[f"{view}|mid"]; mp = dict(mean=m["mean"] * lf, peak=m["peak"] * lf)
    p = dict(gen_kw=g["rated_kw"], fuel_kwh=g["tank_l"]["high"] * tk / LPK); e = X.SRC["extras"][extra]
    if extra == "batt24":
        s = econ.size_battery(e * mp["mean"], mp["peak"], X.cfg); p.update(batt_kwh=s["batt_kwh"], batt_kw=s["batt_kw"], eta=s["eta"])
    elif extra in ("h72", "h168"):
        s = econ.size_hydrogen(e * mp["mean"], mp["peak"], X.cfg); p.update(h2_kwh=s["h2_kwh"], fc_kw=s["fc_kw"], eta_fc=s["eta_fc"])
    elif extra == "pvh2":
        p.update(h2_kwh=g["pv"]["h2_lhv_kwh"], fc_kw=mp["peak"], eta_fc=X.SRC["eta_fc"])
    return L, p

def q(a, ps=(5, 25, 50, 75, 95)): return {f"p{x}": float(np.percentile(a, x)) for x in ps}
def share(a, h): return round(100 * float((np.asarray(a) >= h).mean()), 1)

def binned(y, x, k):
    """first-order share of variance of y explained by x (equal-width bins). Values near 1/N_WORLDS x bins are noise."""
    y = np.asarray(y, float); v = y.var()
    if v < 1e-12: return 0.0
    edges = np.linspace(x.min(), x.max() + 1e-9, k + 1); idx = np.clip(np.digitize(x, edges) - 1, 0, k - 1); m = y.mean(); t = 0.0
    for b in range(k):
        s = idx == b
        if s.any(): t += s.sum() * (y[s].mean() - m) ** 2
    return round(float(t / (len(y) * v)), 3)

def compute():
    W = worlds(); n = N_WORLDS; out = {}; AUT = {}; FUEL = {}
    for view in VIEWS:
        for ex, _ in OPTS:
            a = np.zeros(n, int)
            for i in range(n):
                L, p = build(view, W["lf"][i], W["tk"][i], W["pu"][i], int(W["s0"][i]), ex); led = ledger(L, p)
                a[i] = led["aut"]
                if ex == "none" and i < N_RULE: FUEL[(view, i)] = (led["fuel_lvl"], p["fuel_kwh"])
            AUT[(view, ex)] = a
    day = W["s0"] // 24; hod = W["s0"] % 24
    for view in VIEWS:
        a0 = AUT[(view, "none")]; kind = "pump" if view == "PMP" else view.split("-")[1]
        sens = {}
        if kind == "whole": sens["load factor"] = binned(a0, W["lf"], 10)
        if kind == "pump": sens["pump load"] = binned(a0, W["pu"], 10)
        sens["tank fill"] = binned(a0, W["tk"], 10); sens["start month"] = binned(a0, np.minimum(11, day * 12 // 365).astype(float), 12); sens["start hour of day"] = binned(a0, (hod // 3).astype(float), 8)
        opts = []
        for ex, lab in OPTS:
            a = AUT[(view, ex)]; g = a - a0
            opts.append(dict(id=ex, label=lab, q=q(a), s24=share(a, 24), s48=share(a, 48), s96=share(a, 96), gain_p10=float(np.percentile(g, 10)), gain_med=float(np.median(g)), gain_p90=float(np.percentile(g, 90))))
        out[view] = dict(q=q(a0), share={str(h): share(a0, h) for h in (24, 48, 96, 168, 336)}, sens=sens, options=opts)
    # serving only the core vs adding equipment, same worlds (the whole-building run of the same group is the reference)
    sb = {}
    for gid in ("LAB", "DIN"):
        core = AUT[(f"{gid}-core", "none")]; whole0 = AUT[(f"{gid}-whole", "none")]
        sb[gid] = dict(core_gain_med=float(np.median(core - whole0)), core_gain_p10=float(np.percentile(core - whole0, 10)),
                       beats={ex: round(100 * float((core > AUT[(f"{gid}-whole", ex)]).mean()), 1) for ex, _ in OPTS[1:]})
    # reorder rule: order when the tank is at th x full (looked at every c h), truck needs d h, one refill of one tank
    rule = {}; lead = {}
    for view in VIEWS:
        if view.endswith("core"): continue
        cells = {}; ld = {}
        for th in THS:
            for c in CHK:
                leads = []; trig = []
                for i in range(N_RULE):
                    fl, full = FUEL[(view, i)]; a0 = int(AUT[(view, "none")][i]); t = rule_refill(fl, full, th, c, 0)
                    trig.append(t); leads.append(a0 - t["t_obs"] if t else None)
                ok = [l for l in leads if l is not None]
                ld[f"{th}|{c}"] = dict(triggered=round(100 * len(ok) / N_RULE, 1), lead_med=float(np.median(ok)) if ok else None, lead_p10=float(np.percentile(ok, 10)) if ok else None)
                for d in DEL:
                    ints = 0; augs = []; gains = []
                    for i in range(N_RULE):
                        a0 = int(AUT[(view, "none")][i]); t = trig[i]
                        if t is None: augs.append(a0); gains.append(0); ints += 1 if a0 >= N else 0; continue
                        r = t["t_obs"] + d
                        if r >= N: a1 = a0
                        else:
                            L, p = build(view, W["lf"][i], W["tk"][i], W["pu"][i], int(W["s0"][i])); a1 = ledger(L, p, r)["aut"]; ints += 1 if r <= a0 else 0
                        augs.append(a1); gains.append(a1 - a0)
                    cells[f"{th}|{c}|{d}"] = dict(in_time=round(100 * ints / N_RULE, 1), aut_med=float(np.median(augs)), gain_med=float(np.median(gains)), s96=share(augs, 96))
        rule[view] = cells; lead[view] = ld
    return dict(meta=dict(n_worlds=n, n_rule=N_RULE, seed=SEED, ranges=dict(load_factor=list(LF), tank_fill=list(TK), pump_kw=list(PU), start="any hour of the year, normal weather"),
                          thresholds=THS, check_every_h=CHK, delivery_h=DEL, horizon_h=N,
                          note="Uniform draws inside the tested ranges. No probabilities are claimed. Same worlds for every option. Scenario results under assumed inputs, not forecasts."),
                views=out, scope_vs_equipment=sb, rule=rule, rule_lead=lead)

if __name__ == "__main__":
    d = compute(); os.makedirs(OUT, exist_ok=True); json.dump(d, open(os.path.join(OUT, "robustness.json"), "w"), separators=(",", ":"))
    print("written robustness.json", round(os.path.getsize(os.path.join(OUT, "robustness.json")) / 1e3), "KB")
