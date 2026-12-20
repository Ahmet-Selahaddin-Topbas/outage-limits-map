"""Survival curves (v1.7.1): python model/export_survival.py -> out/survival.json (the data the page draws) and results/survival-curves.csv (the same curves as a table), both from the rounded public inputs.
The decision-table picture: for every measure and each reference building, the share of the 1,000 sampled worlds (seed 2026) still fully served at hour t, t = 0..336.
Same ledger, same worlds as export_robustness.py; nothing new is modelled. Worlds that did not run out inside 336 h are censored.
Scenario results under assumed inputs, not forecasts, not validated.
The relative cost band (24 h battery = 1.0) is copied from the full model's decision table; the cost draws are not part of this package."""
import csv, io, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import numpy as np
import export_robustness as ER
OUT = os.path.join(HERE, "..", "out")
CSV_PATH = os.path.join(HERE, "..", "results", "survival-curves.csv")
class PM: PUBLIC = True
from map_ledger import ledger

VERSION = "v1.7.1"; CAP = 336; NW = ER.N_WORLDS; W = ER.worlds()
BUILDINGS = {"LAB": "M1-2-3", "REK": "Rectorate"}; TRUCKS = [24, 48, 72]; SHARE = 0.25


def run(view, extra="none", scale=1.0, tk=None, truck=None):
    a = np.zeros(NW, int)
    for i in range(NW):
        L, p = ER.build(view, W["lf"][i], W["tk"][i] if tk is None else tk, W["pu"][i], int(W["s0"][i]), extra)
        a[i] = ledger(L * scale, p, refuel_h=truck)["aut"]
    return a


def counts(a):
    """number of worlds still fully served at hour t, t = 0..336"""
    return [int((a >= t).sum()) for t in range(CAP + 1)]


def g90(a):
    return int(np.sort(a)[NW - int(0.9 * NW)])


def readoff(a):
    return dict(med=float(np.median(a)), g90=g90(a), s96=int((a >= 96).sum()), at_cap=int((a >= CAP).sum()), n=counts(a))


COSTRANK = {"per_hour_h72_to_batt24": [0.19, 0.28, 0.4], "total_h72_to_batt24": [0.57, 0.84, 1.21], "per_hour_h168_to_batt24": [0.13, 0.2, 0.3], "total_h168_to_batt24": [0.89, 1.41, 2.13]}   # low / middle / high of the sampled cost draws


def compute():
    R = {"meta": dict(version=VERSION, n_worlds=NW, seed=ER.SEED, horizon_h=CAP, share_line=0.9, tanker_hours=TRUCKS, critical_share=SHARE, critical_definition="own tier shape (view LAB-core), 25 % of the mean load", rounded_inputs=PM.PUBLIC,
                      note="Scenario results under provided, assumed and synthetic inputs. Not a forecast, not validated. n[t] = number of the 1,000 worlds still fully served at hour t; worlds that did not run out inside 336 h are censored (served at every t up to 336)."),
         "bld": {}}
    for b, name in BUILDINGS.items():
        v = f"{b}-whole"; C = {}; A = {}
        A["none"] = run(v); A["fill100"] = run(v, tk=1.0); A["batt24"] = run(v, "batt24"); A["h72"] = run(v, "h72"); A["h168"] = run(v, "h168")
        if b == "LAB": A["critical"] = run("LAB-core")      # the model's critical part: 25 % of the mean load with its own (flatter) load shape; the same view as the panel button and the Project Summary result table (148 h)
        tk = {r: run(v, truck=r) for r in TRUCKS}
        # tanker: highest planning time (90 % of worlds), ties broken by the higher median
        best = max(TRUCKS, key=lambda r: (g90(tk[r]), float(np.median(tk[r]))))
        A["tanker"] = tk[best]
        for k, a in A.items(): C[k] = readoff(a)
        C["tanker"]["arrival_h"] = best
        ct = [counts(tk[r]) for r in TRUCKS]; C["tanker"]["env_lo"] = [min(x) for x in zip(*ct)]; C["tanker"]["env_hi"] = [max(x) for x in zip(*ct)]      # envelope of the three arrivals (drawn as a pale band)
        pv = run(v, "pvh2")      # solar hydrogen (upper bound): not drawn, named in the footnote
        R["bld"][b] = dict(name=name, curves=C, solar_h2_upper_median=float(np.median(pv)), tanker_all={str(r): dict(med=float(np.median(tk[r])), g90=g90(tk[r]), s96=int((tk[r] >= 96).sum())) for r in TRUCKS})
    # cost band: read from the decision table (full model), not recomputed
    dt = COSTRANK
    R["cost"] = dict(batt24=1.0, h72_per_hour=dt["per_hour_h72_to_batt24"][1], h72_total=dt["total_h72_to_batt24"][1],
                     h168_per_hour=dt["per_hour_h168_to_batt24"][1], h168_total=dt["total_h168_to_batt24"][1], source="relative cost ranking of the decision table (full model; median of 1,000 cost draws, 24 h battery = 1.0)")
    return R


CSV_LABELS = [("none", "no measure"), ("fill100", "tanks 100 %"), ("tanker", None), ("band", None), ("batt24", "battery 24 h"),
              ("critical", "if a separate circuit existed (hypothetical)"), ("h72", "hydrogen 72 h"), ("h168", "hydrogen 168 h")]


def csv_text(R):
    """The curves as a table: one row per building, curve and hour; share_still_served_pct = n[t] / 1,000 x 100.
    Exactly what the page draws (R is compute()'s result); the two edges of the tanker band alternate hour by hour."""
    out = io.StringIO(); w = csv.writer(out, lineterminator="\n"); w.writerow(["t_hours", "measure", "building", "share_still_served_pct"])
    pct = lambda x: f"{x / NW * 100:.1f}"
    for bd in R["bld"].values():
        C = bd["curves"]
        for key, label in CSV_LABELS:
            if key == "band":
                lo, hi = C["tanker"]["env_lo"], C["tanker"]["env_hi"]
                for t in range(CAP + 1):
                    w.writerow([t, "tanker band lower edge (arrival 24/48/72)", bd["name"], pct(lo[t])]); w.writerow([t, "tanker band upper edge (arrival 24/48/72)", bd["name"], pct(hi[t])])
                continue
            if key not in C: continue
            if key == "tanker": label = f"tanker, arrival hour {C['tanker']['arrival_h']} (band: 24-72)"
            for t, x in enumerate(C[key]["n"]): w.writerow([t, label, bd["name"], pct(x)])
    return out.getvalue()


def write(R):
    os.makedirs(OUT, exist_ok=True); p = os.path.join(OUT, "survival.json")
    json.dump(R, open(p, "w"), separators=(",", ":")); print("written", os.path.relpath(p, os.path.join(HERE, "..")), round(os.path.getsize(p) / 1e3), "KB")
    os.makedirs(os.path.dirname(CSV_PATH), exist_ok=True)
    with open(CSV_PATH, "w", newline="") as f: f.write(csv_text(R))
    print("written", os.path.relpath(CSV_PATH, os.path.join(HERE, "..")), round(os.path.getsize(CSV_PATH) / 1e3), "KB")


if __name__ == "__main__":
    R = compute(); write(R)
    for b, bd in R["bld"].items():
        for k, c in bd["curves"].items(): print(b, f"{k:9s}", "median", c["med"], "g90", c["g90"], "S96", c["s96"] / 10, "%", "censored", c["at_cap"], c.get("arrival_h", ""))
        print(b, "tanker options", bd["tanker_all"])
