# Reproduction of "The AI Industrial Explosion" Series

This repository contains a partial, from-scratch reproduction of Damon Binder's
LessWrong series *The AI Industrial Explosion*:

- Part 1 — Maximum growth rates with current production methods
- Part 2 — Transition dynamics
- Part 3 — Going faster
- Part 4 — Cheap power
- Part 5 — Given AGI, automating physical production is probably not that hard

**Status:** The original study's code and cleaned data have not been released
publicly. This repo re-implements the headline mechanisms using publicly
available BEA input-output tables and simple first-principles engineering
estimates. Part 1, Part 2's toy model, and a simplified version of Part 2's
transition LP reproduce the published numbers in the right ballpark; Part 3
and Part 4 are reduced to mechanism demonstrations and order-of-magnitude
checks. Part 5 (published 2026-07-24, after the first four
parts) is a qualitative argument about the automatability of physical
production built on O*NET task data and robotics evidence; it contains no
computable model, so its text is included for reference but nothing from it is
reproduced.

---

## Repository layout

```
.
├── README.md                          # this file
├── fetch_lesswrong.py                 # download the five articles
├── reproduce_part1.py                 # Part 1: Von Neumann growth rates
├── reproduce_part2.py                 # Part 2: transition toy model
├── reproduce_part2_lp.py              # Part 2: simplified transition LP
├── reproduce_part3_part4.py           # Part 3/4: lags, presence cut, solar EPBT
├── part1_reproduction_results.json    # Part 1 numerical output
├── part2_reproduction_results.json    # Part 2 numerical output
├── part2_lp_results.json              # Part 2 LP numerical output
├── part3_part4_reproduction_results.json
├── articles/                          # downloaded article text
│   ├── part1_ai-industrial-takeoff-part-1-maximum-growth-rates-with.txt
│   ├── part2_the-ai-industrial-explosion-part-2-transition-dynamics.txt
│   ├── part3_the-ai-industrial-explosion-part-3-going-faster.txt
│   ├── part4_the-ai-industrial-explosion-part-4-cheap-power.txt
│   └── part5_the-ai-industrial-explosion-part-5-given-agi-automating.txt
└── data/                              # BEA input-output tables
    ├── IOUse_Before_Redefinitions_PRO_2017_Detail.xlsx
    └── IOUse_Before_Redefinitions_PRO_1997-2023_Summary.xlsx
```

---

## Requirements

- Python 3.10+
- `numpy`, `pandas`, `openpyxl`, `scipy` (reproduction scripts)
- `requests`, `beautifulsoup4` (article download only)

Install with:

```bash
pip install numpy pandas openpyxl scipy requests beautifulsoup4
```

---

## Data

The scripts use BEA 2017 Use tables. You can download them directly from the
BEA static file archive and extract the two Excel files used here:

```bash
mkdir -p data
curl -L -o data/AllTablesIO.zip \
  "https://apps.bea.gov/industry/iTables%20Static%20Files/AllTablesIO.zip"
unzip -o data/AllTablesIO.zip -d data/
```

After extraction you need:

- `data/IOUse_Before_Redefinitions_PRO_2017_Detail.xlsx` — used by
  `reproduce_part1.py`
- `data/IOUse_Before_Redefinitions_PRO_1997-2023_Summary.xlsx` — used by
  `reproduce_part2.py` and `reproduce_part3_part4.py`

The article text can be (re-)downloaded with:

```bash
python fetch_lesswrong.py
```

---

## How to run

Each script is self-contained and writes a JSON results file when it finishes.

```bash
# Part 1: Von Neumann growth rates
python reproduce_part1.py

# Part 2: transition dynamics toy model
python reproduce_part2.py

# Part 2: simplified sector-by-sector transition LP
python reproduce_part2_lp.py

# Part 3/4: lag-adjusted rates, presence cut, solar payback
python reproduce_part3_part4.py
```

---

## Part 1 — Maximum growth rates

`reproduce_part1.py` implements the Von Neumann growth model on the 394-sector
BEA 2017 detail Use table.

Methodology:
- Build the intermediate-input matrix `A` from `U / gross_output`.
- Approximate the capital matrix `B` by the economy-wide private nonresidential
  fixed-investment composition (equipment + structures, BEA columns F02E and
  F02S — the same codes the paper uses for its fallback composition vector in
  Appendix A.4; IPP investment F02N is excluded), scaled by a uniform
  effective capital-output ratio `kbar`.
- Solve `(I - A) x = (g B + δ B) x` for the dominant eigenvalue.
- Capacity utilization enters as `B → B / m`.

Because the author uses BEA Fixed Assets capital stocks by asset and industry
(which are not directly downloadable without API registration / captcha), the
uniform `kbar` is treated as a calibrated parameter. With `kbar = 0.55` and
`δ = 0.06`:

| Scenario | Utilization `m` | Reproduced `g` (yr⁻¹) | Paper `g` (yr⁻¹) |
|---|---|---|---|
| current | 0.75 | 0.62 | 0.61 |
| full production | 0.85 | 0.71 | 0.77 |
| emergency | 1.00 | 0.84 | 0.85 |
| 168 hr/wk | 1.30 | 1.11 | 1.38 |

The central current/emergency cases match the paper within ~0.01 yr⁻¹; the
full-production case is within ~0.07 yr⁻¹ and the extreme 168 hr/wk case
diverges more because the simplified scalar utilization multiplier does not
capture sector-specific QPC utilization data.

---

## Part 2 — Transition dynamics

`reproduce_part2.py` does three things:

1. Recomputes Part 1's Von Neumann rate on the BEA summary Use table. The
   summary table has 71 industries, but only 66 of them appear as both
   commodity rows and industry columns, so the square system has 66 sectors.
   With `kbar = 0.59` (calibrated on the same F02E+F02S bundle), the
   current-utilization free-labour rate comes out at 0.57 yr⁻¹, matching the
   paper's 71-sector value of 0.57.
2. Implements the Section-1 autonomous-sector toy model:
   - `K(t)` = capital stock of an autonomous sector seeded with `α·GDP` per year
   - `dK/dt = g K + α·GDP`
   - First doubling of total output occurs at `t = (1/g) ln(1 + g·k/α)`.
3. Simulates the same model discretely and verifies it against the analytic
   formula.

Selected toy-model doubling times (`k_agg = 2.5`):

| α | g = 0.57 | g = 0.71 | Paper (emergency, utilities 2×) |
|---|---|---|---|
| 0.10 | 4.78 yr | 4.13 yr | — |
| 0.13 | 4.35 yr | 3.78 yr | 2.4 yr (emergency) |
| 0.18 | 3.84 yr | 3.36 yr | — |

The free-labor case (`g ≈ 0.57`, `α ≈ 0.13`) matches the paper's "utilities
double in ~4 years" headline. The emergency case is in the same direction but
higher in the paper because the full IO model also removes human-presence
overhead and runs 24/7.

### Simplified transition LP (`reproduce_part2_lp.py`)

This script implements a simplified version of the paper's Appendix-D
transition linear programme on the 66-industry summary system:

- State: per-sector capital stocks `K_j`, initialised so that current output
  equals capacity at the chosen utilisation benchmark (`k = kbar/m`).
- Choice: per-sector output `y_j` (up to capacity) and gross investment
  `I_j ≥ 0`, with `K_j` evolving as `dK_j/dt = I_j − δ K_j`.
- Material balance per commodity: domestic output must cover intermediate
  inputs, the investment bundle, and fixed absorption (personal consumption,
  net exports, government consumption held at current levels; a baseline
  residual keeps the current economy exactly feasible, i.e. "existing trade
  continues, all new production above the baseline is domestic").
- Capital composition is the same aggregate F02E+F02S investment bundle for
  every sector (the repo-wide approximation), and all sectors share the
  calibrated effective capital-output ratio `kbar = 0.59`.
- Objective: the paper's maximin — maximise `z` such that terminal output
  satisfies `y_j(T) ≥ z·v*_j`, where `v*` is the Perron composition.

Time to successive utilities doublings (years), free labour, vs the paper:

| Scenario | 2× | 4× | 8× | Paper 2×/4×/8× |
|---|---|---|---|---|
| current util., E+S investment only | 7.5 | 9.5 | >10 | — |
| current util., all investment redirected | 5.0 | 7.0 | 8.75 | 4.1 / 5.8 / 7.2 (free labour) |
| emergency, E+S investment only | 4.75 | 6.25 | 7.5 | — |
| emergency, all investment redirected | 3.5 | 5.0 | 6.25 | 2.4 / 3.8 / 4.9 (priced labour) |

"All investment redirected" also releases IPP and residential investment
resources to the planner, matching the paper's argument that essentially all
physical-capital investment (~13% of GDP) can seed the autonomous sector.

The LP reproduces the paper's qualitative mechanism exactly: machinery and
primary metals double first (1.0–1.3 yr in the central case), construction
follows (1.5–2 yr), and utilities are slowest; the second doubling comes
roughly twice as fast as the first. Quantitatively our transition runs
~20–45% slower than the paper, plausibly because of the uniform capital
composition, the uniform effective `k`, the 66-sector aggregation, and the
absence of robot/compute sectors. Treat this as a mechanism demonstration,
not a replication.

### What is not reproduced

The full Appendix-D LP uses a sector-specific capital-composition matrix `C`
(what commodities each industry's capital is made of), per-industry
capital-output ratios, and per-industry depreciation rates from BEA Fixed
Assets tables that we could not obtain in machine-readable form. Our
simplified LP replaces all three with the aggregate investment bundle and a
single calibrated `kbar`, and it does not model robot/compute sectors,
consumption growth, construction lags, or capital cannibalisation.

---

## Part 3 — Going faster

`reproduce_part3_part4.py` implements the clearest Part-3 mechanism:
construction lags.

For a single-sector economy with no-lag rate `g` and mean construction lag `τ`,
the lag-adjusted self-consistent rate satisfies:

```
λ = g · exp(-λ · τ)
```

Results:

| g (yr⁻¹) | τ = 0.1 yr | 0.25 yr | 0.5 yr | 1.0 yr |
|---|---|---|---|---|
| 0.57 | 0.54 | 0.50 | 0.45 | 0.39 |
| 0.71 | 0.66 | 0.61 | 0.54 | 0.45 |
| 1.00 | 0.91 | 0.82 | 0.70 | 0.57 |
| 1.28 | 1.14 | 1.00 | 0.84 | 0.66 |
| 1.69 | 1.46 | 1.24 | 1.02 | 0.78 |

Back-solving the paper's headline numbers:

- 0.82 → 0.68 implies `τ ≈ 0.28 yr` (AGI-compressed lags)
- 0.82 → 0.50 implies `τ ≈ 1.0 yr` (current US lags)

A crude "human-presence" intermediate-input cut on the summary IO table
(removing the sectors that exist mostly for humans — HS and ORE real estate,
55 management of companies, 561 administrative services, 61 education,
621–624 health care and social assistance, 711AS/713 arts and recreation,
721/722 accommodation and food services, 81 other personal services) raises
`g` from 0.780 to 0.877 yr⁻¹ (~1.12×). The paper's equivalent uplift is ~1.4×
because it also removes human-presence **capital** and works at the
detail/commodity level.

### What is not reproduced

- BLS Dispersion Statistics productivity uplift by sector
- Power-law capital durability/wear function and per-good engineering ceilings
- Sector-level CES labor-capital substitution with endogenous rental costs
- Historical IO-table recipe merger (1947, 1963, 1972, 1987, 2017)

These require the author's private data cleaning, classification, and
parameter choices.

---

## Part 4 — Cheap power

`reproduce_part3_part4.py` includes a highly simplified energy-payback-time
(EPBT) model for a minimal, short-lifetime solar generation + storage +
transmission system.

It estimates embodied energy per watt of average delivered power from
first-order component masses and divides by daily energy output
(`1 W × 24 h = 0.0864 MJ/day`). The transmission trunk includes the article's
peak-sizing penalty: a no-storage line must carry the noon peak rather than
the daily average, which costs ~2.5× conductor mass (Appendix I.1.4), giving
a ~1.75× penalty on the trunk term. This is what makes storage *reduce*
embodied energy at long distances.

| Configuration | Current EPBT (days) | Paper EPBT (days) |
|---|---|---|
| 0 km, no storage | 1.6 | 1.7 |
| 1000 km, no storage | 12.3 | 12.3 |
| 0 km, with storage | 4.3 | 4.3 |
| 1000 km, with storage | 10.3 | 10.4 |

The numbers match the paper closely, including the crossover between 500 and
1000 km where adding storage lowers the total embodied energy. Gibbs-floor
payback times are ~1–4 days, as in the paper.

A simple lag-adjusted bound including capital amortisation gives doubling times
of roughly **one to three weeks** for the 1000 km / storage case, consistent
with the paper's conclusion that energy production need not be the binding
constraint on a weeks-scale doubling.

### What is not reproduced

- Detailed bill of materials for perovskite tandem cells, iron-air storage,
  HVDC transmission towers, power electronics
- Gibbs-floor embodied energies from CRC thermochemistry
- Element-by-element reserve/resource constraints
- Full supply-chain lag fixed-point with transport delays

---

## Limitations

1. **Capital matrix is approximate.** We use the aggregate private
   nonresidential investment bundle as a proxy for both the capital matrix `B`
   and (where needed) the capital-composition matrix `C`. The original work
   uses BEA Fixed Assets capital stocks by asset type and industry. A
   consequence of the uniform-`kbar`, single-bundle approximation is that `B`
   is rank-1: the maximum-growth composition reduces to the closed form
   `(I − A)⁻¹ · inv_share`, so sector heterogeneity in capital composition is
   lost and our composition table only loosely matches the paper's
   construction/machinery-dominated ray.

2. **Uniform depreciation and capital-output ratio.** The original uses
   asset-specific depreciation rates and sector-specific capital-output ratios.

3. **Scalar utilization.** We model utilization as a single multiplier rather
   than Census QPC sector-by-sector capacity utilization.

4. **Detail vs summary.** The summary Use table coarsens sectors in ways that
   change the Von Neumann rate; the original Part 1 uses 398 sectors. Our
   square summary system has 66 sectors (industries appearing as both rows
   and columns), and the scripts label their output accordingly.

5. **Part 3/4 are toy models only.** They demonstrate mechanisms and confirm
   orders of magnitude, but they do not replicate the full micro-data
   engineering or historical-recipe analysis.

---

## Attribution

Original analysis by Damon Binder / `djbinder`:

- LessWrong series: https://www.lesswrong.com/posts/6fgfn72zoRDomgvrT/the-ai-industrial-explosion-part-4-cheap-power
- Part 5: https://www.lesswrong.com/posts/o7tPavFtSzPa6Hy8P/the-ai-industrial-explosion-part-5-given-agi-automating
- Personal site: https://defensesindepth.bio/

Data from the U.S. Bureau of Economic Analysis (BEA):
https://apps.bea.gov/industry/iTables%20Static%20Files/AllTablesIO.zip

This reproduction was created independently; any errors are mine.
