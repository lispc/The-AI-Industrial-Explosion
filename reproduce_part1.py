#!/usr/bin/env python3
"""
Simplified reproduction of Part 1's Von Neumann growth-rate calculation.

Original study:
  Damon Binder, "The AI Industrial Explosion — Part 1: Maximum growth rates
  with current production methods" (LessWrong / defensesindepth.bio, 2026).

Original data/code status (as of this run): not publicly released by the author.

This script uses publicly available BEA data to reproduce the *qualitative*
methodology and show that the headline numbers are in the same ballpark.

Data:
  - BEA 2017 Detail Use Table Before Redefinitions (Producer Prices)
    from https://apps.bea.gov/industry/iTables%20Static%20Files/AllTablesIO.zip

Methodology (simplified):
  - 394 detail industries -> square A matrix (intermediate inputs / gross output).
  - Capital matrix B is approximated by:
      (a) economy-wide private nonresidential fixed-investment composition
          (F02E + F02S columns of the Use table, i.e. equipment and
          structures investment — the same codes the paper uses for its
          fallback investment-composition vector in Appendix A.4; IPP
          investment F02N is excluded),
      (b) an effective capital-output ratio kbar that is uniform across
          industries.  Because the Von Neumann ray over-weights low-k
          capital-goods sectors, the effective k is smaller than the
          economy-wide average capital-output ratio (~1.5).  We treat
          kbar as a calibrated parameter.
  - Depreciation matrix Delta = delta * B (scalar delta).
  - Von Neumann rate solves (I - A) x = (g B + Delta) x, i.e.
      g* = 1 / mu* - delta,
    where mu* is the dominant eigenvalue of (I - A)^{-1} B.
  - Capacity utilization enters by replacing B with B/m.

This is *not* a pixel-perfect replication.  The paper uses:
  - 398-sector detail (close to our 394),
  - BEA Fixed Assets capital stocks by asset type and industry,
  - asset-specific depreciation rates,
  - Census QPC capacity utilization by industry,
  - added robot and compute sectors,
  - construction lags and resource-depletion adjustments.
Those refinements are omitted here.
"""
import json
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

DATA_DIR = Path("data")
USE_FILE = DATA_DIR / "IOUse_Before_Redefinitions_PRO_2017_Detail.xlsx"
YEAR = "2017"

# Private nonresidential fixed investment columns in the BEA Use table:
# F02E = equipment, F02S = structures.  IPP investment (F02N) is excluded,
# matching the paper's Appendix A.4 fallback composition vector.
INV_CODES = ["F02E", "F02S"]


def load_detail_use(path: Path, year: str) -> pd.DataFrame:
    """Load the detail Use table.  Column/row codes are forced to strings."""
    df = pd.read_excel(path, sheet_name=year, header=None)
    # Row 5: industry/commodity codes (col 2 onwards)
    # Row 4: names (ignored here)
    # Data starts row 6
    col_codes = [str(c) if pd.notna(c) else c for c in df.iloc[5, 2:].tolist()]
    row_codes_raw = [str(c) if pd.notna(c) else c for c in df.iloc[6:, 0].tolist()]
    data = df.iloc[6:, 2:].replace("...", np.nan).astype(float)

    # Make row index unique (duplicate labels come from footer notes etc.)
    seen = set()
    unique_row_codes = []
    for c in row_codes_raw:
        if c in seen or pd.isna(c):
            c = f"{c}_{len(seen)}"
        unique_row_codes.append(c)
        seen.add(c)
    return pd.DataFrame(data.values, index=unique_row_codes, columns=col_codes)


def extract_io_system(df: pd.DataFrame):
    """
    Extract square intermediate input matrix A and gross output vector x
    for the industries that appear as both rows and columns.
    """
    all_cols = df.columns.tolist()
    industry_cols = []
    for c in all_cols:
        if isinstance(c, str) and (c.startswith("F") or c.startswith("G")):
            break
        if pd.notna(c) and c in df.index:
            industry_cols.append(c)

    U = df.loc[industry_cols, industry_cols].fillna(0.0)

    # Gross output = intermediate commodity inputs + value added (V001+V002+V003)
    va_rows = [r for r in df.index if isinstance(r, str) and r.startswith("V")]
    va = df.loc[va_rows, industry_cols].fillna(0.0).sum(axis=0) if va_rows else pd.Series(0.0, index=industry_cols)
    x = U.sum(axis=0) + va
    x = x.reindex(industry_cols).fillna(0.0)

    A = U.div(x, axis=1).fillna(0.0).values
    x = x.values
    codes = industry_cols
    return A, x, codes, U


def build_capital_matrix(df: pd.DataFrame, industry_codes: list, kbar: float):
    """
    Build a rough capital matrix B[i,j] = kbar * investment_share[i].
    """
    inv_cols = [c for c in df.columns if isinstance(c, str) and any(c.startswith(code) for code in INV_CODES)]
    if not inv_cols:
        raise ValueError(f"Investment columns {INV_CODES} not found")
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
    """g* = 1/mu* - delta, where mu* is the PF eigenvalue of (I-A)^{-1}B."""
    M = np.eye(A.shape[0]) - A
    C = np.linalg.solve(M, B)
    mu = np.linalg.eigvals(C).real.max()
    if mu <= 0:
        return np.nan
    return 1.0 / mu - delta


def main():
    df = load_detail_use(USE_FILE, YEAR)
    A, x, codes, U = extract_io_system(df)
    n = len(codes)
    print(f"Loaded {n} detail industries")
    print(f"Intermediate input share: min={A.sum(axis=0).min():.3f}, max={A.sum(axis=0).max():.3f}, mean={A.sum(axis=0).mean():.3f}")

    delta = 0.06
    print(f"\n--- Free-labor Von Neumann rates (delta={delta}) ---")
    print("kbar | g* (yr^-1) | doubling (yr)")
    for kbar in [0.5, 0.6, 0.7, 0.8, 1.0, 1.25, 1.5]:
        B = build_capital_matrix(df, codes, kbar)
        g = von_neumann_rate(A, B, delta)
        print(f"{kbar:.2f} | {g:.4f}      | {np.log(2)/g:.2f}" if g > 0 else f"{kbar:.2f} | {g:.4f}      | —")

    # Calibrated central case: kbar=0.55 (recalibrated after switching the
    # investment bundle to F02E+F02S) gives results close to the paper's
    # free-labor benchmark at current/emergency utilization.
    kbar = 0.55
    B = build_capital_matrix(df, codes, kbar)
    print(f"\n--- Utilization scenarios (kbar={kbar}, delta={delta}) ---")
    print(f"{'Scenario':<18s} {'m':>6s} {'g (yr^-1)':>10s} {'doubling (yr)':>14s}")
    for name, m in [
        ("current", 0.75),
        ("full production", 0.85),
        ("emergency", 1.0),
        ("168 hr/wk", 1.3),
    ]:
        g_base = von_neumann_rate(A, B, delta)
        g = m * (g_base + delta) - delta
        print(f"{name:<18s} {m:6.2f} {g:10.3f} {np.log(2)/g:14.2f}")

    # Report the maximum-growth composition (top sectors in eigenvector)
    M = np.eye(n) - A
    C = np.linalg.solve(M, B)
    ev, evec = np.linalg.eig(C)
    idx = ev.real.argmax()
    comp = evec[:, idx].real
    comp = comp / comp.sum()
    top_idx = np.argsort(comp)[-15:][::-1]
    print(f"\n--- Top 15 sectors in maximum-growth composition (kbar={kbar}) ---")
    for i in top_idx:
        print(f"  {codes[i]:>12s}  {comp[i]*100:6.2f}%")

    # Save results
    out = {
        "n_industries": n,
        "delta": delta,
        "uniform_kbar_scan": {
            str(kbar): float(von_neumann_rate(A, build_capital_matrix(df, codes, kbar), delta))
            for kbar in [0.5, 0.6, 0.7, 0.8, 1.0, 1.25, 1.5]
        },
        "central_case": {
            "kbar": kbar,
            "utilization": {
                name: float(m * (von_neumann_rate(A, B, delta) + delta) - delta)
                for name, m in [("current", 0.75), ("full production", 0.85), ("emergency", 1.0), ("168 hr/wk", 1.3)]
            }
        }
    }
    with open("part1_reproduction_results.json", "w") as f:
        json.dump(out, f, indent=2)
    print("\nResults saved to part1_reproduction_results.json")


if __name__ == "__main__":
    main()
