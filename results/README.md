# Results

`survival-curves.csv` is the data behind the survival-curves figure on the panel and in this repository's README: for every measure and each reference building, the share of the 1,000 sampled worlds (seed 2026) that are still fully served at hour *t*, for *t* = 0 to 336.

| Column | Meaning |
|---|---|
| `t_hours` | Hours since the grid went out (0 to 336) |
| `measure` | The curve: no measure, tanks 100 %, tanker arrival, 24 h battery, 72 h or 168 h hydrogen, and for M1-2-3 a hypothetical separate circuit. The tanker band has a lower and an upper edge (arrival at hour 24, 48 or 72) |
| `building` | `M1-2-3` or `Rectorate` |
| `share_still_served_pct` | Share of the 1,000 worlds still fully served at that hour, in percent, to one decimal |

Worlds that did not run out inside 336 hours are censored: they count as served at every hour up to 336.

## Check it yourself

```
pip install -r requirements.txt
python model/export_survival.py      # about 5 seconds; rewrites this file from the model
python tests/run_tests.py            # includes a check that this file equals a fresh computation
```

The test fails if the file in the repository differs from what the code computes, so the table cannot drift from the model unnoticed.

## Reading the table

- **Share at an hour:** read the row for that hour (for example hour 48 or 96).
- **Median:** the hour at which a curve falls to 50 %.
- **Planning time (90 % of worlds):** the last hour at which a curve is still at 90 % or above.

## How it relates to the numbers in the README

This file comes from the public build, which runs on the rounded inputs. The README's *Key results* and the research file quote the full model, which holds the original campus data (see *What was rounded* in the README). The two agree within the bounds stated there: at most 7 hours in the median first outage and 4 percentage points in the shares.

| Quantity | README (full model) | This file (public build) |
|---|---|---|
| M1-2-3, no measure: median | 39 h | 39 h |
| M1-2-3, no measure: planning time | 23 h | 23 h |
| Rectorate, no measure: median | 59 h | 57.5 h |
| Rectorate at 48 h: none / 24 h battery / 72 h hydrogen | 64.7 / 93.5 / 100 % | 62.9 / 92.9 / 100 % |
| Rectorate at 96 h: none / 24 h battery / 72 h hydrogen | 16.8 / 39.1 / 88.4 % | 15.9 / 37.3 / 87.4 % |
| M1-2-3, hypothetical separate circuit: median | 148 h | 147 h |

These are scenario results under provided, assumed and synthetic inputs, not forecasts, and not validated against real outages.
