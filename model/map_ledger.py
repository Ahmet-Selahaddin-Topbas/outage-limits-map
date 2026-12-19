"""map_ledger: the hour-by-hour ledger that the map panel (docs/index.html) shows, as a plain function.

The panel repeats exactly this arithmetic in the browser for the ONE scenario on screen, so every number it shows can be
followed by hand. This Python version is checked against the full engine (ersim.simulate) in tests/run_tests.py, and
export_map_data.py ships engine reference values that the browser compares with its own ledger at load time.

Dispatch order each hour (same as ersim.simulate with h2_behind_diesel = True and no PV in the outage):
    battery -> (truck refill at hour r) -> diesel set -> hydrogen fuel cell (held back as the reserve)
"""
import numpy as np


def ledger(load, p, refuel_h=None):
    """load: kW per hour (length n). p: dict with gen_kw, fuel_kwh (full tank), batt_kwh, batt_kw, eta, h2_kwh, fc_kw, eta_fc.
    Returns per-hour lists: load, batt, diesel, fc, uns (kWh delivered / unserved), and the store levels AFTER each hour."""
    n = len(load)
    batt = p.get("batt_kwh", 0.0); h2 = p.get("h2_kwh", 0.0); fuel = p.get("fuel_kwh", 0.0)
    eta = p.get("eta", 1.0); eta_fc = p.get("eta_fc", 1.0)
    out = {k: np.zeros(n) for k in ("L", "batt", "gen", "fc", "uns", "batt_lvl", "fuel_lvl", "h2_lvl")}
    for k in range(n):
        L = float(load[k]); d = L
        if p.get("batt_kwh", 0.0) > 0:
            dis = min(d, p["batt_kw"], batt * eta); batt -= dis / eta; d -= dis; out["batt"][k] = dis
        if refuel_h is not None and k == refuel_h:
            fuel = p["fuel_kwh"]
        if p.get("gen_kw", 0.0) > 0:
            g = min(d, p["gen_kw"], fuel); fuel -= g; d -= g; out["gen"][k] = g
        if p.get("h2_kwh", 0.0) > 0:
            fc = min(d, p["fc_kw"], h2 * eta_fc); h2 -= fc / eta_fc; d -= fc; out["fc"][k] = fc
        un = max(d, 0.0)
        out["uns"][k] = un; out["L"][k] = L
        out["batt_lvl"][k] = batt; out["fuel_lvl"][k] = fuel; out["h2_lvl"][k] = h2
    served = out["uns"] <= 1e-6
    out["aut"] = int(np.argmax(~served)) if (~served).any() else n
    return out


def rule_refill(fuel_lvl, fuel_full, th, c, d):
    """Reorder rule (v1.4). The tank level after hour k is known at the start of hour k+1. The first hour k at which the level is
    at or below th x full tank triggers an order; the level is looked at every c hours (c = 1: continuously), so the order is placed at
    t_obs = the first multiple of c that is >= k+1; the truck needs d hours and refills ONE tank to full at hour r = t_obs + d.
    Before the refill the ledger does not depend on the truck, so the trigger can be read from a first run without a truck.
    Returns None when the level never reaches the threshold, else dict(k, t_obs, r) with r = None when the truck would arrive after the horizon."""
    n = len(fuel_lvl); lim = th * fuel_full * (1 + 1e-9)      # tolerance: a level that equals the threshold up to float rounding counts as at the threshold (Python and the page sum in a different order)
    hit = np.nonzero(np.asarray(fuel_lvl) <= lim)[0]
    if len(hit) == 0: return None
    k = int(hit[0]); t_obs = -(-(k + 1) // c) * c; r = t_obs + d
    return dict(k=k, t_obs=t_obs, r=(r if r < n else None))
