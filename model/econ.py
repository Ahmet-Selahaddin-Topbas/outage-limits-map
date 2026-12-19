"""econ: cost layer, equal-unit sizing and knee analysis for the campus outage model (v1.0).

Everything is in US dollars (FX 1 USD = 50.37 TRY, BloombergHT 13 Nov 2026) and in DELIVERED electricity
(kWh_e at the load) so that generator, battery and hydrogen are compared on the same basis:
  generator : litres of diesel  -> kWh_e  via l_per_kwh
  battery   : stored kWh        -> kWh_e  via discharge efficiency
  hydrogen  : kg H2 x 33.3 kWh/kg x fuel-cell efficiency -> kWh_e
Every parameter is a (low, mid, high) range with a status label:
  sourced  = number taken from a public source (see `source`), possibly for a different scale or year
  assumed  = engineering judgement / scale-up, NOT campus data and not from a source
  provided     = stated by the campus side
Nothing here is a price quote. Outputs are ranges, never a single 'cost of resilience'.
"""
import numpy as np
import pandas as pd

# name: (unit, low, mid, high, status, source / note)
PARAMS = {
 "fx_try_per_usd":      ("TRY/USD", 50.3627, 50.3680, 50.3737, "sourced", "BloombergHT, 13 Nov 2026, buy/sell quotes"),
 "diesel_try_per_l":    ("TRY/L",   82.39, 94.37, 103.92, "sourced", "globalpetrolprices.com, Adana, 10 Aug-16 Nov 2026 (average, min, max); currency presumed TRY"),
 "discount_rate":       ("1/yr",    0.05, 0.08, 0.12, "assumed", "real USD discount rate; wide on purpose"),
 "grid_usd_per_kwh":    ("USD/kWh", 0.08, 0.11, 0.15, "assumed", "price of refilling stores; source pending"),
 # battery
 "batt_usd_per_kwh":    ("USD/kWh", 250, 400, 650, "assumed", "campus-scale installed; PNNL 2020 storage block ~185 USD/kWh for 10 MW/4 h, scaled up for small size"),
 "batt_usd_per_kw":     ("USD/kW",  73, 120, 200, "sourced", "PNNL 2020 power conversion ~73 USD/kW (low end); mid/high assumed for small scale"),
 "batt_life_y":         ("years",   10, 12, 15, "sourced", "PNNL ~10 y calendar life; NREL ATB 15 y"),
 "batt_fom_frac":       ("frac of capex/yr", 0.0043, 0.015, 0.025, "sourced", "PNNL 0.43%; NREL ATB 2.5%"),
 # hydrogen chain
 "ely_usd_per_kw":      ("USD/kW",  1000, 1300, 1650, "sourced", "DOE 2022 status 1000 USD/kW uninstalled; PNNL 2020 1503 (1353-1653)"),
 "fc_usd_per_kw":       ("USD/kW",  950, 1320, 1650, "sourced", "PNNL 2020 stationary PEM 1320 (1188-1452); 2030 ~950; high assumed"),
 "h2tank_usd_per_kwh":  ("USD/kWh_LHV", 13, 30, 60, "assumed", "low = DOE record 13010 automotive Type IV 350 bar 13 USD/kWh (2007 USD, 500k units/yr); campus tank upper range assumed"),
 "h2_life_y":           ("years",   10, 12, 15, "assumed", "calendar life; stack life 40-60k operating h (PNNL) is not binding for standby use"),
 "h2_fom_usd_per_kw":   ("USD/kW/yr", 28, 42, 56, "sourced", "PNNL FOM: electrolyzer 14.48 + fuel cell 13.43 USD/kW-yr; x1 to x2 for tax/insurance"),
 "pv_usd_per_kwp":      ("USD/kWp", 500, 700, 1000, "assumed", "dedicated PV for hydrogen filling; zero if free campus surplus exists (unknown)"),
 "pv_life_y":           ("years",   20, 25, 30, "assumed", ""),
 "pv_fom_usd_per_kwp":  ("USD/kWp/yr", 8, 12, 18, "assumed", ""),
 # generator (existing: capex sunk)
 "gen_om_usd_per_kw":   ("USD/kW/yr", 8, 15, 30, "assumed", "standby O&M and testing of existing sets"),
 "tank_usd_per_l":      ("USD/L",   0.3, 0.6, 1.0, "assumed", "extra diesel tank capacity beyond the provided inventory"),
 "fuel_rotation_frac":  ("frac/yr", 0.05, 0.10, 0.15, "assumed", "share of inventory re-bought each year because diesel ages"),
 # outage scenario weights (NOT forecasts)
 "p_24h":   ("events/yr", 0.05, 0.20, 0.50, "assumed", "rate of outage events of about 24 h (bin below 72 h); scenario weight, not a forecast"),
 "p_72h":   ("events/yr", 0.01, 0.05, 0.15, "assumed", "rate of events of about 72 h (bin 72-167 h); scenario weight"),
 "p_168h":  ("events/yr", 0.002, 0.01, 0.05, "assumed", "rate of events of about 168 h (bin 168-335 h); scenario weight"),
 "p_336h":  ("events/yr", 0.0005, 0.002, 0.01, "assumed", "rate of events of 336 h or more; scenario weight"),
 # value of lost load
 "voll_usd_per_kwh":    ("USD/kWh", 3, 15, 100, "assumed", "Frontiers 2015 review: C&I from a few EUR/kWh to >250 EUR/kWh; residential macro studies ~10-25 EUR/kWh; sampled log-uniformly"),
}
DUR = (24, 72, 168, 336)
PKEY = {24: "p_24h", 72: "p_72h", 168: "p_168h", 336: "p_336h"}

def params_table():
    return pd.DataFrame([(k, *v) for k, v in PARAMS.items()],
                        columns=["param", "unit", "low", "mid", "high", "status", "source_or_note"])

def pick(which="mid"):
    i = {"low": 1, "mid": 2, "high": 3}[which]
    return {k: v[i] for k, v in PARAMS.items()}

def sample(n=1000, seed=1):
    """Monte Carlo draws: triangular(low, mid, high); VoLL and the event weights log-uniform/triangular."""
    rng = np.random.default_rng(seed)
    out = {}
    for k, v in PARAMS.items():
        lo, mi, hi = v[1], v[2], v[3]
        if k == "voll_usd_per_kwh":
            out[k] = np.exp(rng.uniform(np.log(lo), np.log(hi), n))
        elif lo == hi:
            out[k] = np.full(n, lo)
        else:
            out[k] = rng.triangular(lo, mi, hi, n)
    return out

def crf(r, n):
    r = np.asarray(r, float); n = np.asarray(n, float)
    return r / (1.0 - (1.0 + r) ** (-n))

def diesel_usd_per_l(p):
    return p["diesel_try_per_l"] / p["fx_try_per_usd"]

# ---------------------------------------------------------------- equal-unit sizing
def size_generator(E, cfg, free_litres=0.0):
    """E = ADDED delivered kWh_e from extra diesel on top of the sets' existing tanks."""
    s = cfg["sources"]["generator"]
    return dict(add_litres=E * s["l_per_kwh"], free_litres=free_litres, fuel_kwh=E)

def size_battery(E, P, cfg):
    b = cfg["sources"]["battery"]
    return dict(batt_kwh=E / b["eta"], batt_kw=P, eta=b["eta"])        # delivered energy = E

def size_hydrogen(E, P, cfg, fill_days=150, margin=1.15, pv_kwh_per_kwp_day=6.2):
    """Tank sized for E delivered; electrolyser and dedicated PV sized to refill an empty tank in `fill_days` of sun."""
    h = cfg["sources"]["hydrogen"]; lhv = cfg["indicators"]["h2_lhv_kwh_per_kg"]
    e_h2 = E / h["eta_fc"]                      # kWh (LHV) in the tank
    e_in = e_h2 / h["eta_ely"]                  # electricity needed to fill it
    kwp = margin * e_in / (fill_days * pv_kwh_per_kwp_day)
    return dict(h2_kwh=e_h2, h2_kg=e_h2 / lhv, fc_kw=P, eta_fc=h["eta_fc"], eta_ely=h["eta_ely"],
                ely_kw=0.9 * kwp, pv_ded_kwp=kwp, batt_kwh=h["buffer_batt_kwh"], batt_kw=h["buffer_batt_kw"],
                eta=cfg["sources"]["battery"]["eta"])

def annual_h2_state(cfg, h2_kwh, ely_kw, pv_kwp, cf, eta_ely, leak_per_day=0.0, years=2, routine_use_kw=0.0):
    """Grid-connected annual run: dedicated PV -> electrolyser -> tank (no routine use, H-season hypothesis).
    Two years are run and the second is returned, so the state at hour h is the steady-state level (not 'empty on 1 Jan')."""
    from ersim import H
    lvl = 0.0; out = np.zeros(H)
    for y in range(years):
        for t in range(H):
            p = min(pv_kwp * cf[t], ely_kw)
            lvl = min(h2_kwh, lvl + p * eta_ely)
            lvl = max(0.0, lvl * (1.0 - leak_per_day / 24.0) - routine_use_kw)
            out[t] = lvl
    return out

# ---------------------------------------------------------------- annualised cost of an option
def annual_cost(kind, size, p, E=None, P=None):
    """Annualised fixed cost (capex annuity + O&M + inventory upkeep) in USD/yr for one option, one parameter set.
    p may hold scalars or arrays (Monte Carlo). Generator capex is sunk (campus already owns the sets); only INCREMENTAL fuel is costed."""
    r = p["discount_rate"]
    if kind == "generator":
        # incremental fuel on top of the existing sets: tanks beyond the free (already owned / pooled) litres + yearly fuel rotation
        add_l = size["add_litres"]
        cap = np.maximum(add_l - size["free_litres"], 0.0) * p["tank_usd_per_l"] * crf(r, 25)
        return cap + add_l * diesel_usd_per_l(p) * p["fuel_rotation_frac"]
    if kind == "battery":
        capex = size["batt_kwh"] * p["batt_usd_per_kwh"] + size["batt_kw"] * p["batt_usd_per_kw"]
        return capex * (crf(r, p["batt_life_y"]) + p["batt_fom_frac"])
    if kind == "hydrogen":
        capex_core = size["ely_kw"] * p["ely_usd_per_kw"] + size["fc_kw"] * p["fc_usd_per_kw"] + size["h2_kwh"] * p["h2tank_usd_per_kwh"]
        capex_pv = size["pv_ded_kwp"] * p["pv_usd_per_kwp"]
        capex_buf = size["batt_kwh"] * p["batt_usd_per_kwh"]
        return (capex_core + capex_buf) * crf(r, p["h2_life_y"]) + (size["ely_kw"] + size["fc_kw"]) * p["h2_fom_usd_per_kw"] \
               + capex_pv * crf(r, p["pv_life_y"]) + size["pv_ded_kwp"] * p["pv_fom_usd_per_kwp"] + capex_buf * 0.0
    raise ValueError(kind)


def energy_unit_cost(kind, p, cfg):
    """USD per delivered kWh_e to refill after an outage (variable cost)."""
    if kind == "generator":
        return cfg["sources"]["generator"]["l_per_kwh"] * diesel_usd_per_l(p)
    if kind == "battery":
        return p["grid_usd_per_kwh"] / (cfg["sources"]["battery"]["eta"] ** 2)
    if kind == "hydrogen":
        h = cfg["sources"]["hydrogen"]
        return 0.0 * p["grid_usd_per_kwh"]      # refilled by dedicated PV (its annuity is in annual_cost)
    raise ValueError(kind)

def outage_cost(kind, p, cfg, uns_d, served_d, voll=None):
    """Expected yearly cost caused by outages: sum_D p_D * (VoLL * unserved_D + refill cost of the energy served_D).
    uns_d, served_d: {D: mean kWh over start hours}. p holds scalars or Monte Carlo arrays."""
    voll = p["voll_usd_per_kwh"] if voll is None else voll
    u = energy_unit_cost(kind, p, cfg)
    return sum(p[PKEY[D]] * (voll * uns_d[D] + u * served_d[D]) for D in DUR)

# ---------------------------------------------------------------- knee
def knee_index(x, y):
    """Kneedle-style knee of a monotone cost-vs-benefit curve: the point farthest from the chord (after
    normalising both axes to 0-1). Returns the index; ties resolve to the lower-cost point."""
    x = np.asarray(x, float); y = np.asarray(y, float)
    if len(x) < 3 or np.ptp(x) < 1e-12 or np.ptp(y) < 1e-12:
        return 0
    xn = (x - x.min()) / np.ptp(x); yn = (y - y.min()) / np.ptp(y)
    d = yn - xn
    return int(np.argmax(d))
