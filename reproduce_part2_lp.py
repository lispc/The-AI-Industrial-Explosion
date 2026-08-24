#!/usr/bin/env python3
"""
Simplified sector-by-sector transition linear programme for Part 2.

Original study:
  Damon Binder, "The AI Industrial Explosion — Part 2: Transition dynamics"
  (LessWrong / defensesindepth.bio, 2026), Appendix D.

The paper's transition LP tracks each sector's capital stock, lets the planner
choose how much of each sector's capacity to use and how much new capital to
build, holds consumption fixed, and drives the economy toward the Part-1
maximum-growth composition (the turnpike).  Its headline result: energy
production — the slowest of the critical sectors to scale — doubles in about
four years even in the free-labour case.

We cannot replicate the full LP: the capital-composition matrix (what each
sector's capital is made of) and per-sector capital-output ratios come from
BEA Fixed Assets tables that are not available machine-readably.  Instead we
apply the same aggregate approximation as reproduce_part1.py:

  - every sector's capital has the economy-wide equipment+structures
    investment-bundle composition (F02E+F02S), and
  - every sector shares one effective capital-output ratio kbar.

Under these approximations the LP is small (66 sectors x ~40 time steps) and
solves in seconds with HiGHS.  It demonstrates the turnpike mechanism —
investment is funnelled into the capital-goods sectors first, and utilities
lag — and gives a quantitative check on the "utilities doubles in a few
years" headline, but it is a mechanism demonstration, not a replication of
Appendix D.

Model (per time step t, sectors j, commodities i):
  capacity:      y_j[t] <= K_j[t] / k              (k = kbar / m)
  balance:       y_i[t] >= (A y[t])_i + inv_share_i * (sum_j I_j[t])
                        + c_i - nm_i
  transition:    K_j[t+1] = K_j[t] + (I_j[t] - delta K_j[t]) * dt
  initial:       K_j[0] = k * y0_j
  objective:     max z  s.t.  y_j[T] >= z * v*_j   (v* = Perron composition)

I_j[t] is GROSS investment in sector j (new capital formation plus
depreciation replacement), so replacement appears only in the transition
equation, not in the material balance.

Fixed absorption c holds personal consumption, net exports, and government
consumption at current levels; all investment columns are left to the planner.
Because the square domestic system is not closed (imports, inventory change,
and non-E+S investment absorb part of each commodity), the balance includes a
baseline residual nm_i = (A y0)_i + inv_share_i * G0 + c_i - y0_i, where G0 is
current economy-wide equipment+structures investment.  This is the paper's
"existing trade continues, all new production above the baseline is domestic"
condition: it guarantees the current economy is feasible and measures new
investment against current gross investment.

Two resource variants are solved:

  - "E+S investment only" (conservative): only current equipment+structures
    investment is redirectable; IPP (F02N) and residential (F02R) investment
    demand is held fixed inside nm.
  - "all investment redirected" (central): IPP and residential investment
    demand is also released to the planner, matching the paper's argument
    that essentially all physical-capital investment (~13% of GDP) can seed
    the autonomous sector (Part 2, Section 1).

Outputs: part2_lp_results.json
"""
import json
from pathlib import Path

import numpy as np
from scipy.optimize import linprog
from scipy import sparse

from reproduce_part2 import (
    load_summary_use, extract_io_system, build_capital_matrix,
    perron_composition,
)

DATA_DIR = Path("data")
USE_FILE = DATA_DIR / "IOUse_Before_Redefinitions_PRO_1997-2023_Summary.xlsx"
YEAR = "2017"

# Fixed absorption: personal consumption expenditures (F010) + net exports
# (F030 exports, F040 imports, signed) + government consumption (GFGD federal
# defense, GFGN federal nondefense, GSLG state & local).
FIXED_COLS = ["F010", "F030", "F040", "GFGD", "GFGN", "GSLG"]

KEY_SECTORS = {"22": "utilities", "23": "construction",
               "333": "machinery", "331": "primary metals"}


def column_bundle(df, codes, col_prefixes):
    """Sum selected final-demand columns and restrict to industry rows."""
    cols = [c for c in df.columns if isinstance(c, str)
            and any(c.startswith(p) for p in col_prefixes)]
    vec = df.loc[:, cols].sum(axis=1).astype(float)
    mask = [c in codes for c in df.index]
    vec = vec[mask]
    vec.index = [c for c, m in zip(df.index, mask) if m]
    return vec.reindex(codes, fill_value=0.0).values


def solve_transition(A, y0, inv_share, c_fix, nm, k, delta, v_star, T, dt):
    """Solve the simplified transition LP.  Returns (solution, meta)."""
    n = len(y0)
    N = int(round(T / dt))
    ntp = N + 1
    per_t = 3 * n
    nv = 1 + ntp * per_t

    def iy(t): return 1 + t * per_t
    def iI(t): return 1 + t * per_t + n
    def iK(t): return 1 + t * per_t + 2 * n

    eye = np.eye(n)
    ar = np.arange(n)
    rep_rows = np.repeat(ar, n)
    tile_cols = np.tile(ar, n)

    # ---------- inequality constraints ----------
    ub_rows, ub_cols, ub_data, b_ub = [], [], [], []
    r0 = 0
    for t in range(ntp):
        # material balance: (A - I) y[t] + inv_share * sum I[t] <= nm - c_fix
        # (I is gross investment; replacement enters via the transition only)
        blk = A - eye
        ub_rows.append(r0 + rep_rows)
        ub_cols.append(iy(t) + tile_cols)
        ub_data.append(blk.flatten())
        ub_rows.append(r0 + rep_rows)
        ub_cols.append(iI(t) + tile_cols)
        ub_data.append(np.repeat(inv_share, n))
        b_ub.append(nm - c_fix)
        r0 += n

        # capacity: y[t] - K[t]/k <= 0
        ub_rows.append(r0 + ar)
        ub_cols.append(iy(t) + ar)
        ub_data.append(np.ones(n))
        ub_rows.append(r0 + ar)
        ub_cols.append(iK(t) + ar)
        ub_data.append(-np.ones(n) / k)
        b_ub.append(np.zeros(n))
        r0 += n

    # maximin terminal condition: z * v*_j - y_j[N] <= 0
    ub_rows.append(r0 + ar)
    ub_cols.append(np.zeros(n, dtype=int))  # z is variable 0
    ub_data.append(v_star)
    ub_rows.append(r0 + ar)
    ub_cols.append(iy(N) + ar)
    ub_data.append(-np.ones(n))
    b_ub.append(np.zeros(n))
    r0 += n

    A_ub = sparse.coo_matrix(
        (np.concatenate(ub_data),
         (np.concatenate(ub_rows), np.concatenate(ub_cols))),
        shape=(r0, nv)).tocsr()
    b_ub = np.concatenate(b_ub)

    # ---------- equality constraints ----------
    eq_rows, eq_cols, eq_data, b_eq = [], [], [], []
    r0 = 0
    # initial capital: K_j[0] = k * y0_j
    eq_rows.append(r0 + ar)
    eq_cols.append(iK(0) + ar)
    eq_data.append(np.ones(n))
    b_eq.append(k * y0)
    r0 += n
    # transitions: K[t+1] - (1 - delta*dt) K[t] - dt I[t] = 0
    for t in range(N):
        eq_rows.append(r0 + ar)
        eq_cols.append(iK(t + 1) + ar)
        eq_data.append(np.ones(n))
        eq_rows.append(r0 + ar)
        eq_cols.append(iK(t) + ar)
        eq_data.append(-(1 - delta * dt) * np.ones(n))
        eq_rows.append(r0 + ar)
        eq_cols.append(iI(t) + ar)
        eq_data.append(-dt * np.ones(n))
        b_eq.append(np.zeros(n))
        r0 += n

    A_eq = sparse.coo_matrix(
        (np.concatenate(eq_data),
         (np.concatenate(eq_rows), np.concatenate(eq_cols))),
        shape=(r0, nv)).tocsr()
    b_eq = np.concatenate(b_eq)

    # ---------- objective: maximise z <=> minimise -z ----------
    c_obj = np.zeros(nv)
    c_obj[0] = -1.0

    bounds = [(0.0, None)] * nv

    res = linprog(c_obj, A_ub=A_ub, b_ub=b_ub, A_eq=A_eq, b_eq=b_eq,
                  bounds=bounds, method="highs")
    if not res.success:
        raise RuntimeError(f"LP failed: {res.message}")

    sol = res.x
    y_path = sol[[iy(t) + j for t in range(ntp) for j in range(n)]].reshape(ntp, n)
    meta = {"n": n, "N": N, "dt": dt, "z": float(sol[0])}
    return y_path, meta


def first_crossing(times, path, factor):
    hit = np.where(path >= factor * path[0])[0]
    return float(times[hit[0]]) if len(hit) else None


def run_scenario(name, m, variant, df, A, y0, codes, inv_share, c_fix, nm, kbar, delta, v_star, T, dt):
    k = kbar / m
    y_path, meta = solve_transition(A, y0, inv_share, c_fix, nm, k, delta, v_star, T, dt)
    times = np.arange(meta["N"] + 1) * dt

    print(f"\n--- {name} | {variant} (m={m}, k={k:.3f}) ---")
    print(f"terminal maximin scale z = {meta['z']:.2f}x initial composition")
    sector_results = {}
    for code, label in KEY_SECTORS.items():
        j = codes.index(code)
        path = y_path[:, j]
        dbl = {f"{f}x": first_crossing(times, path, f) for f in (2, 4, 8)}
        sector_results[label] = {
            "code": code,
            "initial_output": float(path[0]),
            "doubling_times_yr": dbl,
            "path_sampled": {
                f"{t:.2f}": float(path[np.argmin(np.abs(times - t))] / path[0])
                for t in [0, 1, 2, 3, 4, 5, 6, 8, 10]
            },
        }
        print(f"  {label:<15s} 2x: {dbl['2x'] if dbl['2x'] is not None else '>T':>5}  "
              f"4x: {dbl['4x'] if dbl['4x'] is not None else '>T':>5}  "
              f"8x: {dbl['8x'] if dbl['8x'] is not None else '>T':>5}  yr")
    return {
        "scenario": name, "resource_variant": variant,
        "utilization_m": m, "k_effective": k,
        "kbar": kbar, "delta": delta, "T_years": T, "dt": dt,
        "z_terminal": meta["z"], "sectors": sector_results,
    }


def main():
    df = load_summary_use(USE_FILE, YEAR)
    A, y0, codes, U = extract_io_system(df)
    n = len(codes)
    print(f"Loaded {n} summary industries for {YEAR}")

    kbar = 0.59   # reproduce_part2.py calibration (F02E+F02S bundle)
    delta = 0.06
    T, dt = 10.0, 0.25

    B = build_capital_matrix(df, codes, kbar)
    v_star = perron_composition(A, B)

    inv = column_bundle(df, codes, ["F02E", "F02S"])
    inv_share = inv / inv.sum()
    c_fix = column_bundle(df, codes, FIXED_COLS)
    G0 = inv.sum()
    # Baseline residual: net imports, inventory change, and non-E+S investment
    # demand, held fixed so the current economy is exactly feasible.
    nm = A @ y0 + inv_share * G0 + c_fix - y0
    print(f"Fixed absorption (PCE + net exports + govt consumption): "
          f"${c_fix.sum()/1e6:.1f}T of ${y0.sum()/1e6:.1f}T gross output")
    print(f"Current E+S gross investment G0: ${G0/1e6:.1f}T")
    k0 = kbar / 0.75
    base_slack = inv_share * (G0 - delta * k0 * y0.sum())
    print(f"Baseline slack at t=0 (min over commodities): ${base_slack.min()/1e3:.0f}B "
          f"(must be >= 0 for feasibility)")

    # Resource variants: conservative (only E+S investment redirectable) and
    # central (IPP + residential investment resources also released, matching
    # the paper's ~13%-of-GDP physical-investment seed argument).
    ipp = column_bundle(df, codes, ["F02N"])
    res = column_bundle(df, codes, ["F02R"])
    print(f"IPP investment: ${ipp.sum()/1e6:.1f}T, residential: ${res.sum()/1e6:.1f}T")
    variants = [("E+S investment only", nm),
                ("all investment redirected", nm + ipp + res)]

    results = {}
    for vname, nm_v in variants:
        for name, m in [("free labour, current utilisation", 0.75),
                        ("free labour, emergency utilisation", 1.0)]:
            key = f"{name} | {vname}"
            results[key] = run_scenario(name, m, vname, df, A, y0, codes,
                                        inv_share, c_fix, nm_v, kbar, delta, v_star, T, dt)

    print("\nPaper comparison (time to 2x / 4x / 8x utilities):")
    print("  free labour, current util:  4.1 / 5.8 / 7.2 yr")
    print("  priced labour, emergency:   2.4 / 3.8 / 4.9 yr")

    with open("part2_lp_results.json", "w") as f:
        json.dump(results, f, indent=2)
    print("\nResults saved to part2_lp_results.json")


if __name__ == "__main__":
    main()
