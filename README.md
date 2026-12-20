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

## Welcome

Thanks for stopping by. This project starts from the earthquake of 6 February 2023 and a simple worry: if an extreme event cuts the grid to the ATÜ campus for days, how well would the campus hold up? ATÜ is the case because it is the author's own university. A Management Information Systems student there wanted to research it and help improve it, and the university opened its documents and its campus to that work. The campus already has rooftop solar (GES), so the project also asks what solar, batteries and hydrogen could add.

You can see the answer in two minutes, follow the reasoning in five, and check every number yourself. Everything here is meant to be opened and checked.

## The question

> When the grid is gone for days after an earthquake and fuel may not arrive, how many hours does each campus building keep its power, and what buys it more time?

Outage Limits Map answers with a distribution, not a single number. Each outage is run hour by hour, and because the inputs are uncertain, 1,000 possible worlds are sampled. It then shows how much each measure (a fuller tank, a tanker rule, a battery, stored hydrogen, using only part of the building) extends the time.

## Start here

Read in this order. Each step stands on its own, so stop whenever you have what you need.

| Step | Read | What you get | Time |
|---|---|---|---|
| **1** | [The online panel](https://ahmet-selahaddin-topbas.github.io/outage-limits-map/) | Choose a ready-made scenario, press *Start the outage* and watch what runs out, and when | 2 min |
| **2** | [How it works](#how-it-works) and [Key results](#key-results), below on this page | The method in four steps and the headline numbers | 5 min |
| **3** | [Research file (PDF)](docs/Outage-Limits-Map-Research-File.pdf) | The full method, the decision table and every limit of the study | 15 min |
| **4** | [Model and tests](#run-it-yourself) | The Python engine; one command runs all 111 tests | 15 min |
| **5** | [journal/](journal/) | How the project came about, period by period: what was done and why | 10 min |
| **6** | [AI_USE.md](AI_USE.md) | How an AI assistant was used, and where it was not | 2 min |

## At a glance

| **Project** | Outage Limits Map (v1.7.1): a scenario-based limits map for prolonged grid outages |
|---|---|
| **Type** | Applied, field-based research on one campus: inputs gathered in person, and one real campus outage replayed against the model |
| **Case** | Campus of Adana Alparslan Türkeş Science and Technology University (ATÜ), Türkiye, after the earthquake of 6 February 2023 |
| **Inputs** | Collected first-hand on campus: generator locations, rated power and fuel tanks, rooftop-solar output and more, from documents provided by the Directorate of Construction and Technical Works and the Sustainable Campus Coordination Office, with field notes and interviews |
| **Method** | Hourly resource ledger · Monte Carlo sampling (1,000 worlds, seed 2026) · survival curves and planning time · measure comparison · relative cost ranking · verified in Python and in the browser ([details below](#methods-in-detail)) |
| **Advisor** | Prof. Dr. Tuğçe Demirdelen |
| **Presented to** | Directorate of Construction and Technical Works<br>Sustainable Campus Coordination Office |

> **Status.** A working prototype with a documented method and an automated test suite. The results are scenario results, not forecasts. One real campus outage has been replayed against the model; a systematic comparison with more real outages is the next step. Until then it should be read as a limits map, not as a measurement. This repository publishes the campus inputs in rounded form (see *What was rounded* below); the original records are not published here.

<p align="center">
  <img src="docs/img/panel.png" alt="The Outage Limits Map panel at hour 40 of an outage: five settings at the top, the whole campus map below showing which buildings still have power, and the legend on the right" width="700">
</p>

## What the model does, and what it does not

**It does**

- Run an outage hour by hour: load, generator fuel, tank, battery, solar, hydrogen and water, up to 336 hours
- Sample 1,000 worlds over load, tank fill and fuel resupply, and report survival curves and a planning time
- Compare measures side by side on the same worlds
- Compute seven building groups and the water pump station separately

**It does not**

- Forecast. Results are scenarios, read as a limits map, not as a measurement
- Claim a full comparison with real outages. One real campus outage was replayed; the rest is the next step
- Forecast costs. Cost appears only as a relative ranking
- Decide for anyone. It supports a decision; it does not make it
- Publish the original campus records. Inputs here are rounded

### Real outages: what was replayed, and what was not

One real outage on campus was replayed as a backcast: a three-day summer outage at one building, reported orally. The generator ran, the building was lightly loaded, and one refuelling was needed. The inputs were written down before the run and not changed, and the real result stayed inside the model's range, at its lower edge. This is a consistency check on one case, not a full comparison with real outages.

Three published outages were not replayed. Their sources do not state together what a replay needs: the generator's rated power, the load and the tank. It was a choice not to run them on incomplete inputs, so that weak inputs would not blur the results of the core model. Adding them needs those inputs from the sources or from the campuses concerned.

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

Without fuel resupply, the buildings **M1-2-3** last a median of **39 hours** (most worlds: 20 to 87 hours). The **Rectorate** lasts **59 hours**. Decisions should rest on the *planning time*, the last hour at which 9 in 10 worlds are still running: **23 hours** for M1-2-3 with no measure. These figures are from the full model; the code in this repository runs on rounded inputs and gives values within the stated differences (see [`results/`](results/) for the table and how to check it).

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

## Where things are

| Step | Folder or file | What it holds |
|---|---|---|
| 1, 3 | `docs/` | The panel (`index.html`, one self-contained file), the research file (PDF) and the images used on this page |
| 4 | `model/` | The Python engine: hourly ledger, building groups, cost layer, data exports and the rounded campus configuration |
| 4 | `tests/` | All 111 tests, one command |
| 4 | `results/` | The data behind the survival curves, and how it is checked against the model |
| 5 | `journal/` | **What was done and why**, period by period. Each numbered page has a Process Journal (what was done) and Minarai Notes (why, in the author's own words; *minarai* (見習い) means apprentice). The early periods were reconstructed afterwards, so their date ranges are approximate |
| 6 | `AI_USE.md` | How an AI assistant was used in this project, and where it was not |
| – | `CITATION.cff`, `LICENSE` | How to cite this work; MIT licence |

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
<summary><b>Full file tree</b></summary>

```
outage-limits-map/
├── README.md
├── LICENSE                                MIT
├── CITATION.cff                           how to cite this work
├── AI_USE.md                              how an AI assistant was used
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
├── journal/                               what was done and why, one numbered page per period
├── results/                               the data behind the survival curves
│   ├── README.md                          columns, how to check, how it relates to the README numbers
│   └── survival-curves.csv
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
