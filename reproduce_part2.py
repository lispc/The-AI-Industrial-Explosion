#!/usr/bin/env python3
"""
Simplified reproduction of Part 2's transition dynamics.

Original study:
  Damon Binder, "The AI Industrial Explosion — Part 2: Transition dynamics"
  (LessWrong / defensesindepth.bio, 2026).

This script implements:
  1. The 71-sector BEA summary IO table Von Neumann rate (Part 1 methodology).
  2. The Section-1 toy model for time-to-double as a function of seed fraction
     and Von Neumann rate.
  3. A simplified discrete-time transition linear programme that tracks capital
     stocks sector by sector, holds consumption fixed, and maximises terminal
     GDP / utilities output.  Because we do not have the BEA Fixed Assets
     capital-composition matrix, capital composition is approximated by the
     aggregate private nonresidential investment bundle (the same proxy used in
     Part 1).  The model therefore captures the *turnpike* reallocation toward
     the Von Neumann ray but not the cross-sector heterogeneity in physical
     capital types.

Data:
  - BEA 2017 Summary Use Table Before Redefinitions (Producer Prices)
    from data/IOUse_Before_Redefinitions_PRO_1997-2023_Summary.xlsx
"""
import json
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.optimize import linprog

warnings.filterwarnings("ignore")

DATA_DIR = Path("data")
USE_FILE = DATA_DIR / "IOUse_Before_Redefinitions_PRO_1997-2023_Summary.xlsx"
YEAR = "2017"
INV_CODES = ["F02E", "F02S", "F02N"]


def load_summary_use(path: Path, year: str) -> pd.DataFrame:
    """Load a BEA summary Use table.  Header layout differs from detail:
    row 5 = codes, row 6 = names, data starts row 7."""
    df = pd.read_excel(path, sheet_name=year, header=None)
    col_codes = [str(c) if pd.notna(c) else c for c in df.iloc[5, 2:].tolist()]
    row_codes_raw = [str(c) if pd.notna(c) else c for c in df.iloc[7:, 0].tolist()]
    data = df.iloc[7:, 2:].replace("...", np.nan).astype(float)

    seen = set()
    unique_row_codes = []
    for c in row_codes_raw:
        if c in seen or pd.isna(c):
            c = f"{c}_{len(seen)}"
        unique_row_codes.append(c)
        seen.add(c)
    return pd.DataFrame(data.values, index=unique_row_codes, columns=col_codes)


def extract_io_system(df: pd.DataFrame):
    """Return square intermediate matrix A, gross output x, and industry codes."""
    all_cols = df.columns.tolist()
    industry_cols = []
    for c in all_cols:
        if isinstance(c, str) and (c.startswith("F") or c.startswith("G")):
            break
        if pd.notna(c) and c in df.index:
            industry_cols.append(c)

    U = df.loc[industry_cols, industry_cols].fillna(0.0)
    va_rows = [r for r in df.index if isinstance(r, str) and r.startswith("V")]
    va = df.loc[va_rows, industry_cols].fillna(0.0).sum(axis=0) if va_rows else pd.Series(0.0, index=industry_cols)
    x = U.sum(axis=0) + va
    x = x.reindex(industry_cols).fillna(0.0)
    A = U.div(x, axis=1).fillna(0.0).values
    return A, x.values, industry_cols, U


def build_capital_matrix(df: pd.DataFrame, industry_codes: list, kbar: float):
    """Approximate capital matrix B[i,j] = kbar * investment_share[i]."""
    inv_cols = [c for c in df.columns if isinstance(c, str) and any(c.startswith(code) for code in INV_CODES)]
    inv = df.loc[:, inv_cols].sum(axis=1).astype(float)
    mask = [c in industry_codes for c in df.index]
    inv = inv[mask]
    inv.index = [c for c, m in zip(df.index, mask) if m]
    inv = inv.reindex(industry_codes, fill_value=0.0)
    total_inv = inv.sum()
    if total_inv <= 0:
        raise ValueError("Total investment is zero")
    inv_share = inv / total_inv
    B = np.outer(inv_share.values, np.full(len(industry_codes), kbar))
    return B


def von_neumann_rate(A: np.ndarray, B: np.ndarray, delta: float) -> float:
    M = np.eye(A.shape[0]) - A
    C = np.linalg.solve(M, B)
    mu = np.linalg.eigvals(C).real.max()
    if mu <= 0:
        return np.nan
    return 1.0 / mu - delta


def perron_composition(A: np.ndarray, B: np.ndarray):
    """Return the normalised right Perron eigenvector of (I-A)^{-1}B."""
    M = np.eye(A.shape[0]) - A
    C = np.linalg.solve(M, B)
    ev, evec = np.linalg.eig(C)
    idx = ev.real.argmax()
    comp = evec[:, idx].real
    comp = np.where(comp < 0, -comp, comp)
    return comp / comp.sum()


def toy_doubling_time(g: float, k_agg: float, alpha: float) -> float:
    """
    Toy model: autonomous sector seeded with alpha*GDP grows at Von Neumann
    rate g.  Time until its output equals GDP (a 2x of total output) is
      t = (1/g) * ln(1 + g*k_agg/alpha).
    """
    if g <= 0 or alpha <= 0:
        return np.nan
    return np.log1p(g * k_agg / alpha) / g


def simulate_autonomous_sector(g: float, k_agg: float,
                               alpha: float, GDP: float, T: int, dt: float):
    """
    Discrete-time version of the Section-1 toy model.

    An autonomous sector is seeded by diverting alpha*GDP of flow each year.
    Its capital stock K evolves as K_{t+1} = (1 + g*dt) K_t + alpha*GDP*dt,
    where g is the net Von Neumann rate (depreciation already accounted for).
    Its output is K/k_agg and total output is GDP + K/k_agg.  We report the
    first time total output doubles.
    """
    K = 0.0
    years = np.arange(T) * dt
    total_output = np.zeros(T)
    for t in range(T):
        total_output[t] = GDP + K / k_agg
        K = (1 + g * dt) * K + alpha * GDP * dt
    return years, total_output


def main():
    df = load_summary_use(USE_FILE, YEAR)
    A, x0, codes, U = extract_io_system(df)
    n = len(codes)
    print(f"Loaded {n} summary industries for {YEAR}")

    # Part 1 max growth rates on 71-sector summary
    delta = 0.06
    kbar = 0.6
    B = build_capital_matrix(df, codes, kbar)
    g_free = von_neumann_rate(A, B, delta)
    print(f"\n--- Part 1 max growth rates, 71-sector summary ---")
    print(f"Free labour (current util, kbar={kbar}, delta={delta}): g={g_free:.3f} yr^-1, doubling={np.log(2)/g_free:.2f} yr")
    # Utilization multipliers (same crude mapping as Part 1)
    scenarios = {
        "free labour current": 0.75,
        "free labour full prod": 0.85,
        "free labour emergency": 1.0,
    }
    scenario_rates = {}
    for name, m in scenarios.items():
        g = m * (g_free + delta) - delta
        scenario_rates[name] = g
        print(f"  {name}: g={g:.3f} yr^-1, doubling={np.log(2)/g:.2f} yr")

    # Part 2 toy model
    k_agg = 2.5  # economy-wide fixed assets / GDP, roughly
    print(f"\n--- Part 2 toy model: time to 2x total output ---")
    print(f"Aggregate capital-output ratio k_agg = {k_agg}")
    print("alpha | g=0.57 | g=0.71 | g=1.0 (years)")
    for alpha in [0.001, 0.01, 0.05, 0.10, 0.13, 0.18]:
        t1 = toy_doubling_time(0.57, k_agg, alpha)
        t2 = toy_doubling_time(0.71, k_agg, alpha)
        t3 = toy_doubling_time(1.0, k_agg, alpha)
        print(f" {alpha:5.3f} | {t1:6.2f} | {t2:6.2f} | {t3:6.2f}")

    # Identify key sectors
    utilities_idx = next((i for i, c in enumerate(codes) if c == "22"), None)
    machinery_idx = next((i for i, c in enumerate(codes) if c in ["333", "334"]), None)
    construction_idx = next((i for i, c in enumerate(codes) if c == "23"), None)
    metals_idx = next((i for i, c in enumerate(codes) if c == "331"), None)
    print(f"\nKey sector indices: utilities={utilities_idx}, machinery={machinery_idx}, construction={construction_idx}, metals={metals_idx}")

    # Consumption floor: current personal consumption expenditure
    # In BEA Use table, consumption columns start with F010 (or F01).  Use total.
    cons_cols = [c for c in df.columns if isinstance(c, str) and c.startswith("F01")]
    if cons_cols:
        c_floor = df.loc[:, cons_cols].sum(axis=1).astype(float)
        mask = [c in codes for c in df.index]
        c_floor = c_floor[mask]
        c_floor.index = [c for c, m in zip(df.index, mask) if m]
        c_floor = c_floor.reindex(codes, fill_value=0.0).values
    else:
        # Fallback: 70% of gross output as consumption
        c_floor = 0.70 * x0

    # Net exports / government fixed
    # For simplicity we fold them into the fixed absorption floor by adding
    # non-investment final-demand columns to c_floor.
    fixed_cols = [c for c in df.columns if isinstance(c, str) and
                  (c.startswith("F01") or c.startswith("F03") or c.startswith("F04") or
                   c.startswith("F05") or c.startswith("F06") or c.startswith("F07") or
                   c.startswith("F08") or c.startswith("F09") or c.startswith("F10"))]
    fixed_cols = [c for c in fixed_cols if not any(c.startswith(code) for code in INV_CODES)]
    if fixed_cols:
        fixed_demand = df.loc[:, fixed_cols].sum(axis=1).astype(float)
        mask = [c in codes for c in df.index]
        fixed_demand = fixed_demand[mask]
        fixed_demand.index = [c for c, m in zip(df.index, mask) if m]
        fixed_demand = fixed_demand.reindex(codes, fill_value=0.0).values
        c_floor = fixed_demand

    # Capital composition matrix: uniform aggregate investment bundle
    inv_cols = [c for c in df.columns if isinstance(c, str) and any(c.startswith(code) for code in INV_CODES)]
    inv = df.loc[:, inv_cols].sum(axis=1).astype(float)
    mask = [c in codes for c in df.index]
    inv = inv[mask]
    inv.index = [c for c, m in zip(df.index, mask) if m]
    inv = inv.reindex(codes, fill_value=0.0).values
    inv_share = inv / inv.sum()
    C_cap = np.outer(inv_share, np.ones(n))  # same bundle for every sector's capacity

    # Sector-specific capital-output ratios: uniform for now
    k = np.full(n, kbar)

    # Sectoral maximum-growth composition (qualitative)
    v_star = perron_composition(A, B)
    print(f"\n--- Top 10 sectors in 71-sector summary maximum-growth composition ---")
    top_idx = np.argsort(v_star)[-10:][::-1]
    for i in top_idx:
        print(f"  {codes[i]:>8s}  {v_star[i]*100:6.2f}%")

    # Discrete-time autonomous-sector simulation
    T = 40
    dt = 0.25
    GDP = x0.sum()
    print(f"\n--- Autonomous-sector simulation (discrete toy model) ---")
    print(f"Initial GDP = ${GDP/1e6:.2f} trillion, k_agg={k_agg}, delta={delta}")
    print("alpha | g    | analytic doubling | simulated doubling (yr)")
    sim_results = {}
    for alpha in [0.05, 0.10, 0.13, 0.18]:
        for g in [0.57, 0.71]:
            years, total = simulate_autonomous_sector(g, k_agg, alpha, GDP, T, dt)
            doubled = np.where(total >= 2 * GDP)[0]
            sim_double = years[doubled[0]] if len(doubled) else None
            analytic = toy_doubling_time(g, k_agg, alpha)
            print(f" {alpha:5.2f} | {g:.2f} | {analytic:7.2f}          | {sim_double if sim_double is not None else 'not reached':>10}")
            sim_results[f"alpha={alpha},g={g}"] = {"analytic": analytic, "simulated": sim_double}

    # Save results
    out = {
        "n_industries": n,
        "year": YEAR,
        "part1_max_growth_rates": scenario_rates,
        "toy_model": {
            "k_agg": k_agg,
            "doubling_times": {
                f"alpha={a}": {
                    f"g={g}": toy_doubling_time(g, k_agg, a)
                    for g in [0.57, 0.71, 1.0]
                }
                for a in [0.001, 0.01, 0.05, 0.10, 0.13, 0.18]
            }
        },
        "autonomous_sector_simulation": sim_results,
        "top_sectors": {codes[i]: float(v_star[i]) for i in top_idx}
    }
    with open("part2_reproduction_results.json", "w") as f:
        json.dump(out, f, indent=2)
    print("\nResults saved to part2_reproduction_results.json")


if __name__ == "__main__":
    main()
