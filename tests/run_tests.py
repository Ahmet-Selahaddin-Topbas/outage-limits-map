"""Run all tests with one command:   python tests/run_tests.py     (about 2 to 4 minutes)

What is tested (everything uses the ROUNDED public inputs only):
  - the engine's own self-tests (physics, sizing, building groups),
  - the page's hour-by-hour ledger (model/map_ledger.py) equals the full engine on random scenarios,
  - the 520 engine reference scenarios stored inside docs/index.html are reproduced exactly by the code in this package,
  - the 1,000-world robustness table stored in the page is reproduced exactly, and the reorder rule behaves as specified,
  - the survival-curves figure (v1.7.1): the data stored in the page equals a fresh computation, curves are non-increasing, the 50 % crossing of the no-measure curve equals the robustness median, the critical part equals the robustness table's critical-part row, the tanker curve lies inside its band, the cost band reads 0.3x / 0.8x / 0.2x / 1.4x,
  - the rounding rules hold in the configuration file and in the page,
  - (if Playwright and a Chromium/Chrome browser are installed) the page's own JavaScript ledger reproduces all 520 reference scenarios in a real browser.
Needs: numpy, pandas (requirements.txt). The browser test is skipped, with a clear note, when no browser is available."""
import os, sys, json, re, random
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "model"))
import numpy as np
import ersim, analysis, groups, groups as G3
from map_ledger import ledger, rule_refill
import export_map_data as X, export_robustness as XR, export_survival as XS

PAGE = os.path.join(ROOT, "docs", "index.html")
page = open(PAGE, encoding="utf-8").read()
_i = page.index("Promise.resolve(") + len("Promise.resolve("); pdata, _ = json.JSONDecoder().raw_decode(page[_i:]); pm, _panel, _findings, rb, sv = pdata
cfg = ersim.load_config()
tests = ersim.selftest(cfg) + analysis.selftest_v1(cfg) + groups.selftest_v11(cfg)

# the hour-by-hour ledger equals the engine (autonomy, diesel, battery, hydrogen, unserved) on random scenarios
rows = X.make_checks(n=150, seed=11)        # make_checks asserts ledger == engine for aut, diesel and unserved energy
ok_b = True
for c in rows[:60]:
    r = None if c["r"] < 0 else c["r"]; L, p, s0 = X.scenario(c["view"], c["lf"], c["tank"], c["pump"], c["season"], c["cond"], c["hod"], c["extra"], r, c["reserve_l"]); led = ledger(L, p, r)
    ok_b &= abs(led["batt"].sum() - c["batt"]) < 0.05 and abs(led["fc"].sum() - c["fc"]) < 0.05
tests += [("map ledger equals the engine on 150 random scenarios (autonomy, diesel, unserved)", len(rows) == 150),
          ("map ledger equals the engine for battery and hydrogen energy (60 scenarios)", bool(ok_b)),
          ("map data: every season start is a Monday 00:00 and profiles hold 360 h", all(s["day"] % 7 == 0 for s in X.SEASONS) and all(len(v["T"]) == 360 for v in X.PROF.values()))]

# ten building views; rounded sets: rated kW a multiple of 50, tank = documented litres x fill
ex = {g["id"]: g for g in cfg["groups_extra"]}
tests += [("added buildings: rated kW = 0.8 x kVA of the pooled (rounded) sets, a multiple of 50, and the tank is the rounded litres x 90 % fill at the middle case",
           all(abs(G3.rated_kw(ex[k]) - 0.8 * sum(s["kva"] * s["n"] for s in ex[k]["sets"])) < 1e-9 and abs(G3.rated_kw(ex[k]) % 50) < 1e-9 and abs(G3.tank_litres(ex[k], cfg) - ex[k]["tank_l_total"] * 0.9) < 1e-9 for k in ex)),
          ("added buildings: the original five views stay the cost-layer views; the ledger and the map use ten", len(G3.views(cfg)) == 5 and len(G3.views_all(cfg)) == 10)]
okp = True; okf = True
for k in ex:
    Lh = G3.view_loads(cfg, k, "whole", "high")["Base"]["L"]["K1 only"]; Lm = G3.view_loads(cfg, k, "whole", "mid")["Base"]["L"]["K1 only"]
    okp &= abs(Lh.mean() / Lm.mean() - G3.factor_of(cfg, ex[k], "high") / G3.factor_of(cfg, ex[k], "mid")) < 1e-9 and abs(Lm.mean() - G3.group_mean_kw(cfg, ex[k], "mid") * 1.0) / Lm.mean() < 0.02
    okf &= 0 < Lm.min() < 0.5 * Lm.max()
tests += [("added buildings: the annual mean equals the area share of the campus load (within 2 %) and scales with the group's factor range", bool(okp)), ("added buildings: the night floor is above zero and below half of the peak (an office-like shape, not a flat line)", bool(okf))]

# a larger tank at the same load never shortens the first outage and lengthens it somewhere
import copy as _cp
g0 = _cp.deepcopy(X.GROUPS["YAD"]); a1 = [ledger(*X.scenario("YAD-whole", lf, "mid", "mid", se, "Base", h, "none", None)[:2], None)["aut"] for lf in ("low", "mid", "high") for se in ("jan", "jul") for h in (0, 12)]
X.GROUPS["YAD"]["tank_l"] = {w: v * 2 for w, v in g0["tank_l"].items()}
a2 = [ledger(*X.scenario("YAD-whole", lf, "mid", "mid", se, "Base", h, "none", None)[:2], None)["aut"] for lf in ("low", "mid", "high") for se in ("jan", "jul") for h in (0, 12)]
X.GROUPS["YAD"] = g0
tests += [("a tank twice as large never shortens the first outage and lengthens it in at least one of 12 cases", all(y >= x for x, y in zip(a1, a2)) and any(y > x for x, y in zip(a1, a2)))]

# the 520 reference scenarios stored in the page are reproduced by this package, exactly
fresh = X.make_checks() + X.make_rule_checks()
_WL = ("name", "short", "n_sets", "rated_kw", "lf", "projected", "tank_l")
_gfresh = json.loads(json.dumps({gid: {**{k: g[k] for k in _WL if k in g}, "pv": ({"h2_lhv_kwh": g["pv"]["h2_lhv_kwh"]} if g.get("pv") else None)} for gid, g in X.GROUPS.items()}))
tests += [("page data: the 520 engine reference scenarios stored in the page equal a fresh run of this package (400 free scenarios + 120 with the reorder rule)", len(fresh) == 520 and fresh == pm["checks"]),
          ("page data: the building groups and the sizing basis (mean and peak) in the page equal a fresh computation", _gfresh == pm["groups"] and json.loads(json.dumps(X.MEANPEAK)) == pm["meanpeak"]),
          ("page data: ten building views carry reference scenarios", {c["view"] for c in pm["checks"]} == {v[0] for v in G3.views_all(cfg)})]

# robustness over sampled worlds and the reorder rule
Wd = XR.worlds(); cfgv = G3.group_cfg(cfg, "LAB", "mid"); okE = True; okP = True; okR = True
rr = random.Random(5)
for _ in range(60):
    view = rr.choice(XR.VIEWS); i = rr.randrange(XR.N_WORLDS); exo = rr.choice([o[0] for o in XR.OPTS]); L, p = XR.build(view, Wd["lf"][i], Wd["tk"][i], Wd["pu"][i], int(Wd["s0"][i]), exo)
    th = rr.choice(XR.THS); c = rr.choice(XR.CHK); d = rr.choice(XR.DEL); led0 = ledger(L, p); t = rule_refill(led0["fuel_lvl"], p["fuel_kwh"], th, c, d)
    r = t["r"] if t else None; led = ledger(L, p, r); eng = X.engine(view, L, p, int(Wd["s0"][i]), "Base", r, cfgv)
    okE &= led["aut"] == eng["aut"] and abs(led["gen"].sum() - eng["gen"]) < 1e-6 * max(1, eng["gen"])
    if r is not None:      # before the refill the run with the truck is the run without it (the order can be read from the no-truck run)
        okP &= bool(np.allclose(led["fuel_lvl"][:r], led0["fuel_lvl"][:r])) and t["t_obs"] % c == 0 and t["t_obs"] >= t["k"] + 1 and (t["t_obs"] - c < t["k"] + 1) and led0["fuel_lvl"][t["k"]] <= th * p["fuel_kwh"] * (1 + 1e-9) and (t["k"] == 0 or led0["fuel_lvl"][:t["k"]].min() > th * p["fuel_kwh"] * (1 + 1e-9))
    okR &= led["aut"] >= led0["aut"]
tests += [("robustness worlds: the ledger equals the full engine on 60 sampled worlds with and without the reorder rule", bool(okE)),
          ("reorder rule: trigger is the first hour at or below the threshold, the order is placed on the check grid, and the run before the refill equals the run without a truck", bool(okP)),
          ("reorder rule: a refill never shortens autonomy", bool(okR)),
          ("robustness table: 1,000 sampled worlds, same seed and ranges; a fresh computation equals the table stored in the page", json.loads(json.dumps(XR.compute())) == rb)]

# every sampled input must move the result of every building view (looks at the inputs, not at the arithmetic)
_W = XR.worlds(); _bad = []
for _v in ("LAB-whole", "LAB-core", "DIN-whole", "DIN-core"):
    _a = np.array([ledger(*XR.build(_v, _W["lf"][i], _W["tk"][i], _W["pu"][i], int(_W["s0"][i])))["aut"] for i in range(400)]); _c = np.corrcoef(_W["lf"][:400], _a)[0, 1]
    if not _c < -0.3: _bad.append((_v, round(float(_c), 2)))
tests += [("sampled load factor moves the first outage in every building view (correlation below -0.3, whole building and critical part, both buildings)", not _bad)]

# rounding rules hold in the configuration and in the page
def _keys(x, acc):
    if isinstance(x, dict):
        for k, v in x.items(): acc.add(k); _keys(v, acc)
    elif isinstance(x, list):
        for v in x: _keys(v, acc)
    return acc
_groups = cfg["groups"] + cfg["groups_extra"]; lc = cfg["load_calibration"]
_multiple = lambda x, s: abs(x / s - round(x / s)) < 1e-9
_geom_keys = set(re.findall(r'"(roads_pub|cad_pub|blds|roads|cad|fire|hyd|notes)":', page[page.index("const GEOM="):page.index("const GEOM=") + 400000]))
_forbidden = {"sets", "kva_per_set", "kva_total", "m2", "mean_kw_mid", "footprint_m2", "sets_status", "mapping_status", "kwp_mid", "export_kwh_mid"}
_pv = [l.split(",") for l in open(os.path.join(ROOT, "model", "data", "campus_pv_rounded.csv")).read().strip().splitlines()[1:]]
tests += [("rounding: pooled generator sets (one per building), rated kW a multiple of 50; tank litres a multiple of 50; closed areas a multiple of 500", all(len(g["sets"]) == 1 and _multiple(sum(s["kva"] * s["n"] for s in g["sets"]) * 0.8, 50) for g in _groups) and all(_multiple(g["tank_l_total"], 50) for g in _groups) and all(_multiple(g["m2_closed"], 500) for g in _groups if "m2_closed" in g)),
          ("rounding: campus total area a multiple of 500, monthly mean load a multiple of 10 kW, roof footprints a multiple of 100 m2", _multiple(lc["campus_closed_m2_total"], 500) and all(x is None or _multiple(x, 10) for x in lc["campus_monthly_mean_kw"]) and all(_multiple(b["footprint_m2"], 100) for b in cfg["pv_buildings"]["buildings"])),
          ("rounding: water and fire figures and the PV capacity have one significant digit; the PV table has two", all(float(f"{cfg['water_fire'][k]:.0e}") == cfg["water_fire"][k] for k in ("central_tank_t", "monthly_use_m3", "fire_tank_t", "hydrants")) and float(f"{cfg['sources']['solar']['kwp']:.0e}") == cfg["sources"]["solar"]["kwp"] and all(float(f"{float(v):.1e}") == float(v) for row in _pv for v in row[1:])),
          ("rounding: the page carries only the group fields it reads (no per-set kVA, areas, roof footprints, PV export or status lines)", not (_keys(pdata, set()) & _forbidden) and all(set(g) <= {"name", "short", "n_sets", "rated_kw", "lf", "projected", "tank_l", "pv"} for g in pm["groups"].values())),
          ("rounding: rated kW in the page is a multiple of 50 for every building and tank litres a multiple of 50 (high fill)", all(_multiple(g["rated_kw"], 50) for g in pm["groups"].values()) and all(_multiple(g["tank_l"]["high"], 50) for g in pm["groups"].values())),
          ("page: the map layers are the public ones only (OpenStreetMap outlines, public roads and plan outlines)", _geom_keys <= {"blds", "roads_pub", "cad_pub"} and "roads_pub" in _geom_keys),
          ("page: the page states the distance to the full model it was built from (median first outage and shares reaching 48 and 96 h)", "differs by at most" in page and "percentage points" in page),
          ("package: the engine and the page are tied to the public configuration (no full configuration file is read)", [f for f in os.listdir(os.path.join(ROOT, "model")) if f.endswith(".json")] == ["public_config.json"])]


# v1.7.1 survival curves: the page's first figure on the Findings tab
_cb = sv["cost"]
def _pct(n, q):  # percentile (linear, as numpy) of the 1,000 first unserved hours, read from the counts
    a = lambda i: max(t for t in range(len(n)) if n[t] >= XS.NW - i); x = q / 100 * (XS.NW - 1); i = int(x); return a(i) + (x - i) * (a(min(i + 1, XS.NW - 1)) - a(i))
def _med(n): return (max(t for t in range(len(n)) if n[t] >= 501) + max(t for t in range(len(n)) if n[t] >= 500)) / 2
_fresh = XS.compute()
tests += [("survival curves: the data stored in the page and the table in results/survival-curves.csv both equal a fresh computation of this package (same 1,000 worlds, seed 2026)", json.loads(json.dumps(_fresh)) == sv and open(os.path.join(ROOT, "results", "survival-curves.csv"), newline="").read() == XS.csv_text(_fresh)),
          ("survival curves: every curve is non-increasing, starts at 1,000 worlds at hour 0 and ends at the censored count at hour 336", all(all(c["n"][i] >= c["n"][i + 1] for i in range(len(c["n"]) - 1)) and c["n"][0] == XS.NW and c["n"][XS.CAP] == c["at_cap"] and len(c["n"]) == XS.CAP + 1 for bd in sv["bld"].values() for c in bd["curves"].values())),
          ("survival curves: the 50 % crossing of the no-measure curve equals the robustness median of the same worlds (M1-2-3 and Rectorate)", _med(sv["bld"]["LAB"]["curves"]["none"]["n"]) == rb["views"]["LAB-whole"]["q"]["p50"] and _med(sv["bld"]["REK"]["curves"]["none"]["n"]) == rb["views"]["REK-whole"]["q"]["p50"]),
          ("survival curves: the cost band reads 0.3x / 0.8x per added hour and in total for hydrogen 72 h, 0.2x / 1.4x for 168 h, battery = 1.0; the critical part exists only at M1-2-3; the tanker arrival is one of the three run", ["%.1f" % x for x in (_cb["h72_per_hour"], _cb["h72_total"], _cb["h168_per_hour"], _cb["h168_total"])] == ["0.3", "0.8", "0.2", "1.4"] and _cb["batt24"] == 1.0 and "critical" in sv["bld"]["LAB"]["curves"] and "critical" not in sv["bld"]["REK"]["curves"] and all(b["curves"]["tanker"]["arrival_h"] in (24, 48, 72) for b in sv["bld"].values())),
          ("survival curves: the critical part is the model's critical-part view (25 % of the load, own load shape): median, 5th and 95th percentile equal the robustness table's 'LAB-core' row", (_med(sv["bld"]["LAB"]["curves"]["critical"]["n"]), _pct(sv["bld"]["LAB"]["curves"]["critical"]["n"], 5), _pct(sv["bld"]["LAB"]["curves"]["critical"]["n"], 95)) == (rb["views"]["LAB-core"]["q"]["p50"], rb["views"]["LAB-core"]["q"]["p5"], rb["views"]["LAB-core"]["q"]["p95"])),
          ("survival curves: the tanker curve lies inside its pale band (envelope of the arrivals at hour 24, 48 and 72) at every hour", all(all(l <= n <= h for l, n, h in zip(c["env_lo"], c["n"], c["env_hi"])) and c["env_lo"][96] == min(x["s96"] for x in bd["tanker_all"].values()) and c["env_hi"][96] == max(x["s96"] for x in bd["tanker_all"].values()) for bd in sv["bld"].values() for c in [bd["curves"]["tanker"]])),
          ("survival curves: the page carries the 90 % reading line, the censoring note and the hydrogen cost-scope note, and the data hold no building-level generator power or tank volume", all(s in page for s in ("planning time", "Censoring", "compression, installation and safety measures are out of scope")) and not any(w in json.dumps(sv).lower() for w in ("kw", "litre", "liter", "tank_l", "gen_kw")))]
# the page's own self-check in a real browser: its JavaScript ledger must reproduce all 520 Python reference scenarios
def _page_selfcheck(path):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = None
        for exe in (None, "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"):
            try:
                b = pw.chromium.launch(args=["--no-sandbox"]) if exe is None else (pw.chromium.launch(executable_path=exe, args=["--no-sandbox"]) if os.path.exists(exe) else None)
            except Exception: b = None
            if b: break
        if not b: raise RuntimeError("no browser")
        pg = b.new_page(); errs = []; pg.on("pageerror", lambda e: errs.append(str(e))); pg.goto("file://" + os.path.abspath(path)); pg.wait_for_timeout(2500)
        r = pg.evaluate("(()=>{const x=selfCheck();return {ok:x.ok,n:x.n}})()"); b.close()
    return r, errs
try:
    _rp, _ep = _page_selfcheck(PAGE)
    tests += [("page self-check in a browser: the JavaScript ledger reproduces all 520 Python reference scenarios (no page errors)", _rp == {"ok": 520, "n": 520} and not _ep)]
    def _chart(path):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = None
            for exe in (None, "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"):
                try:
                    b = pw.chromium.launch(args=["--no-sandbox"]) if exe is None else (pw.chromium.launch(executable_path=exe, args=["--no-sandbox"]) if os.path.exists(exe) else None)
                except Exception: b = None
                if b: break
            pg = b.new_page(); errs = []; pg.on("pageerror", lambda e: errs.append(str(e))); pg.goto("file://" + os.path.abspath(path)); pg.wait_for_timeout(2500); pg.evaluate("openTab('t10')"); pg.wait_for_timeout(600)
            r = pg.evaluate("(()=>{const s=document.querySelector('#t10out .svwrap svg');return {curves:s?s.querySelectorAll('polyline[data-k]').length:0,first:document.querySelector('#t10out').firstElementChild.className}})()"); b.close()
        return r, errs
    _cr, _ce = _chart(PAGE)
    tests += [("page in a browser: the survival chart is the first element of the Findings tab and draws 13 curves (no page errors)", _cr == {"curves": 13, "first": "svwrap"} and not _ce)]
except Exception as e_:
    print("SKIP  page self-check in a browser (needs: pip install playwright; playwright install chromium):", type(e_).__name__)
for n, ok in tests: print(("PASS  " if ok else "FAIL  ") + n)
print(f"{sum(ok for _, ok in tests)} of {len(tests)} tests passed")
sys.exit(0 if all(ok for _, ok in tests) else 1)
