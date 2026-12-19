<p align="center">
  <img src="docs/img/hero.png" alt="Outage Limits Map: energy resilience under prolonged grid outages. How long can a university campus run on its own when the grid fails?" width="100%">
</p>

<p align="center">
  <a href="docs/Outage-Limits-Map-Research-File.pdf"><b>Research file (PDF)</b></a> &nbsp;·&nbsp;
  <a href="https://ahmet-selahaddin-topbas.github.io/outage-limits-map/"><b>Open the panel</b></a> &nbsp;·&nbsp;
  <a href="#key-results">Key results</a> &nbsp;·&nbsp;
  <a href="#run-it-yourself">Run it yourself</a>
</p>

<p align="center">
  <a href="https://github.com/Ahmet-Selahaddin-Topbas/outage-limits-map/actions/workflows/tests.yml"><img alt="tests" src="https://github.com/Ahmet-Selahaddin-Topbas/outage-limits-map/actions/workflows/tests.yml/badge.svg"></a>
  <img alt="license: MIT" src="https://img.shields.io/badge/license-MIT-blue.svg">
  <img alt="version 1.7.1" src="https://img.shields.io/badge/version-1.7.1-lightgrey.svg">
</p>

Outage Limits Map is a scenario-based limits map. It shows how many hours a campus building keeps its power when the grid is gone for days and nobody can bring fuel, and how much each measure (a fuller tank, a tanker rule, a battery, stored hydrogen, using only part of the building) extends that time. The outage is run hour by hour. Because the inputs are uncertain, 1,000 possible worlds are sampled and the answer is a distribution, not a single number.

| **Project** | Outage Limits Map (v1.7.1): a scenario-based limits map for prolonged grid outages |
|---|---|
| **Case** | Campus of Adana Alparslan Türkeş Science and Technology University (ATÜ), Türkiye, after the earthquake of 6 February 2023 |
| **Inputs** | Collected first-hand on campus: generator locations, rated power and fuel tanks, rooftop-solar output and more, from documents provided by the Directorate of Construction and Technical Works and the Sustainable Campus Coordination Office, with field notes and interviews |
| **Method** | Hourly resource ledger · Monte Carlo sampling (1,000 worlds, seed 2026) · survival curves and planning time · measure comparison · relative cost ranking · verified in Python and in the browser ([details below](#methods-in-detail)) |
| **Advisor** | Prof. Dr. Tuğçe Demirdelen |
| **Presented to** | Directorate of Construction and Technical Works<br>Sustainable Campus Coordination Office |

> **Status.** A working prototype with a documented method and an automated test suite. The results are scenario results, not forecasts. The next step is to compare the model with real outage records; until then it should be read as a limits map, not as a measurement. This repository publishes the campus inputs in rounded form (see *What was rounded* below); the original records are not published here.

<p align="center">
  <img src="docs/img/panel.png" alt="The Outage Limits Map panel at hour 40 of an outage: five settings at the top, the whole campus map below showing which buildings still have power, and the legend on the right" width="700">
</p>

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/img/how-it-works-dark.png">
    <img src="docs/img/how-it-works-light.png" alt="How the model works in four steps: campus inputs, an hourly ledger, 1,000 sampled worlds, and the limits map" width="860">
  </picture>
</p>

### Methods in detail

- Hourly resource ledger of load, generator fuel, tank, battery, solar, hydrogen and water, up to a 336-hour horizon
- Monte Carlo sampling of 1,000 worlds (seed 2026) over load factor, tank fill and fuel resupply; every measure runs on the same worlds
- Survival curves and a planning time (the hour up to which 9 in 10 worlds are still running)
- Side-by-side measure comparison: fuel tanker, battery, hydrogen (72 and 168 hours), solar-to-hydrogen, load reduction
- Relative cost ranking over sampled cost ranges (not a cost forecast)
- Seven building groups and the water pump station computed separately
- Code verification: one calculation in Python and in the browser panel, checked against each other by 111 automated tests; one real outage case replayed as a backcast

## Key results

<img src="docs/img/simulation.gif" align="right" width="420" alt="The campus map over the first 120 hours of an outage with no backup added: buildings turn from green to pink as their generator chains run out of fuel">

Without fuel resupply, the buildings **M1-2-3** last a median of **39 hours** (most worlds: 20 to 87 hours). The **Rectorate** lasts **59 hours**. Decisions should rest on the *planning time*, the last hour at which 9 in 10 worlds are still running: **23 hours** for M1-2-3 with no measure.

**Share of worlds in which the Rectorate is still running**

- **At 48 hours:** 64.7 % with no measure, 93.5 % with a 24-hour battery, 100 % with 72-hour hydrogen
- **At 96 hours:** 16.8 % with no measure, 39.1 % with a 24-hour battery, 88.4 % with 72-hour hydrogen

Rules and the battery matter in short outages; hydrogen matters in long ones.

The map on the right shows the first 120 hours of an outage with no backup added: each building turns from green to pink as its power chain (generator, fuel, battery, hydrogen) runs out.

<br clear="right">

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/img/survival-curves-dark.png">
    <img src="docs/img/survival-curves-light.png" alt="Survival curves: the share of scenario worlds still fully served as the outage lengthens, for M1-2-3 and the Rectorate, one line per measure" width="860">
  </picture>
</p>

The [research file](docs/Outage-Limits-Map-Research-File.pdf) has the method, the decision table, the policy reading and every limit of the study.

## Run it yourself

**Panel.** Use the [online panel](https://ahmet-selahaddin-topbas.github.io/outage-limits-map/), or run it on your own computer: on this page choose *Code → Download ZIP*, unzip it and double-click `docs/index.html` (one file, no server, works offline). Choose the five settings at the top and press *Start the outage*.

**Tests.**
```
git clone https://github.com/Ahmet-Selahaddin-Topbas/outage-limits-map.git
cd outage-limits-map
pip install -r requirements.txt
python tests/run_tests.py
```
About two minutes. 111 tests (109 without a browser): the engine's physics, the page's ledger against the full engine, the 520 reference scenarios stored in the page reproduced exactly, the 1,000-world robustness table, the reorder rule and the rounding rules. With Playwright and Chrome installed (`pip install playwright && playwright install chromium`) the page is also run in a real browser; without a browser that test prints `SKIP`.

<details>
<summary><b>Repository layout</b></summary>

```
outage-limits-map/
├── README.md
├── LICENSE                                MIT
├── CITATION.cff                           how to cite this work
├── requirements.txt
│
├── docs/                                  the site (GitHub Pages) and the documents
│   ├── index.html                         the panel: one self-contained file
│   ├── Outage-Limits-Map-Research-File.pdf
│   └── img/                               images used in this page
│
├── model/                                 the Python engine
│   ├── ersim.py                           hourly outage engine
│   ├── econ.py                            cost layer
│   ├── analysis.py                        sizing study: sweep, knee, decision map
│   ├── groups.py                          building groups (M1-2-3, Rectorate, dining hall, pumps)
│   ├── map_ledger.py                      the hour-by-hour ledger the panel shows
│   ├── export_map_data.py                 reference data for the panel
│   ├── export_robustness.py               1,000 sampled worlds
│   ├── export_survival.py                 survival curves
│   ├── public_config.json                 the campus configuration (rounded)
│   └── data/campus_pv_rounded.csv
│
├── results/survival-curves.csv            the data behind the survival curves
└── tests/run_tests.py                     all tests, one command
```
To regenerate the reference data: `python model/export_map_data.py`, `python model/export_robustness.py` and `python model/export_survival.py` (written to `out/`).
</details>

<details>
<summary><b>What was rounded, and how to read the numbers</b></summary>

Campus-provided inputs were rounded before the model saw them. Generator sets of a building are pooled and their rated power rounded to 50 kW; floor areas to 500 m² (roof footprints to 100 m²); fuel tank litres to 50 L; the campus monthly mean load to 10 kW; measured PV and grid figures to two significant digits; water, fire-water, hydrant and PV-capacity figures to one significant digit. Building outlines come from OpenStreetMap; roads and extra outlines are traced. Fractional kVA values in the configuration (for example 520.83) come from dividing the rounded power by 0.8 and by the number of sets.

The research file quotes results from the full model, which holds the original campus data. The panel runs on the rounded inputs and differs from the full model by at most 7 hours (8 %) in the median first outage and by at most 4 percentage points in the shares of worlds reaching 48 and 96 hours; the page states this at the bottom. For the survival curves alone the gap is at most 2 hours and 2.5 percentage points. Cost appears only as a relative ranking.
</details>

<details>
<summary><b>Next steps</b></summary>

- Compare the model with real outage records (date, duration, whether fuel sufficed).
- Add installed PV capacity (kWp) and hourly PV and load data from the campus side.
- Try the panel with a first-time user, and test the decision table with decision-makers in a half-hour session (authority to order fuel at night, separating a circuit inside a building).
</details>

## License

MIT, see [LICENSE](LICENSE). The model, code, documents and figures may be used and shared with the copyright notice kept. The results are scenario results, not forecasts, and come without any warranty.
