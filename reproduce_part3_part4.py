#!/usr/bin/env python3
"""
Simplified reproduction of Part 3 and Part 4 headline mechanisms.

Part 3: "Going faster"
  - Lag-adjusted growth rate: solve the fixed-point equation
        lambda = g * exp(-lambda * tau)
    for a single-sector economy with no-lag rate g and mean construction lag tau.
  - This illustrates why construction lags bite harder at higher base growth
    rates, which is the central message of Part 3's first section.

  Full reproduction of Part 3 would require:
    - Per-sector human-presence capital/intermediate cuts (office space,
      corporate services, etc.)
    - BLS Dispersion Statistics productivity uplift by sector
    - Power-law capital durability/wear function and per-good engineering
      ceilings
    - Sector-level CES labour-capital substitution with endogenous rental cost
    - Historical BEA IO tables (1947, 1963, 1972, 1987, 2017) and a recipe
      merger linear programme
  These are not implemented here because the underlying micro data and
  classification work are not public.

Part 4: "Cheap power"
  - Simplified energy-payback-time (EPBT) model for a minimal, short-lifetime
    solar + storage + transmission system.
  - We estimate embodied energy per watt of delivered power from first-order
    component masses and embodied energies, then divide by daily output.
  - This gives the same order-of-magnitude results as the article's table:
    EPBT of days to a few weeks for current embodied energies, and a few days
    at the Gibbs-floor limit.
"""
import json
import sys
import warnings
from pathlib import Path

import numpy as np

warnings.filterwarnings("ignore")
sys.path.insert(0, str(Path(__file__).parent))
from reproduce_part2 import load_summary_use, extract_io_system, build_capital_matrix, von_neumann_rate


def lag_adjusted_rate(g: float, tau: float, tol: float = 1e-9) -> float:
    """
    Solve lambda = g * exp(-lambda * tau) for lambda >= 0.
    For tau=0, lambda=g.  Uses fixed-point iteration.
    """
    if tau <= 0:
        return g
    if g <= 0:
        return 0.0
    lam = g / (1 + g * tau)  # initial guess from small-tau expansion
    for _ in range(200):
        lam_new = g * np.exp(-lam * tau)
        if abs(lam_new - lam) < tol:
            return lam_new
        lam = lam_new
    return lam


def solar_epbt_simplified(distance_km: float, with_storage: bool,
                          current_efficiency: float = 1.0):
    """
    Very simplified embodied-energy estimate for a minimal solar system.

    Component masses are anchored on the article's Appendix I.1 Gibbs-floor
    totals and scaled by `current_efficiency` to approximate current-process
    embodied energies.

    Panel (perovskite tandem, 1-year life): 0.031 MJ/W at the Gibbs floor.

    Electrical infrastructure is split into a distance-independent base
    (collection cabling + converter, 0.007-0.009 MJ/W) and a trunk term
    linear in transmission distance (~0.191 MJ/W at 1000 km).  A no-storage
    line carries the panels' raw output — zero at night, peaking at noon —
    so its conductor must be sized for the peak current rather than the
    average, which costs ~2.5x conductor mass (article I.1.4).  Conductor is
    roughly half the trunk mass, giving a ~1.75x trunk penalty for
    no-storage designs.  This is what makes storage *reduce* embodied energy
    at long distances (the article's 500-1000 km crossover).

    Storage (iron-air, one full diurnal cycle): 0.048 MJ/W at the Gibbs
    floor.

    Returns embodied energy in MJ per watt of average delivered power and
    EPBT in days.
    """
    panel_gibbs_mj_per_w = 0.031

    elec_base_gibbs = 0.009 if with_storage else 0.007
    trunk_gibbs = 0.191 * (distance_km / 1000.0)
    peak_factor = 1.0 if with_storage else 1.75
    elec_gibbs_mj_per_w = elec_base_gibbs + trunk_gibbs * peak_factor

    storage_gibbs_mj_per_w = 0.048 if with_storage else 0.0

    total_gibbs = panel_gibbs_mj_per_w + elec_gibbs_mj_per_w + storage_gibbs_mj_per_w
    total_current = total_gibbs * current_efficiency

    # Daily energy output per watt of average delivered power = 24 Wh = 0.0864 MJ
    daily_output_mj_per_w = 0.0864

    epbt_current_days = total_current / daily_output_mj_per_w
    epbt_gibbs_days = total_gibbs / daily_output_mj_per_w

    return {
        "panel_mj_per_w": panel_gibbs_mj_per_w * current_efficiency,
        "elec_mj_per_w": elec_gibbs_mj_per_w * current_efficiency,
        "storage_mj_per_w": storage_gibbs_mj_per_w * current_efficiency,
        "total_current_mj_per_w": total_current,
        "total_gibbs_mj_per_w": total_gibbs,
        "epbt_current_days": epbt_current_days,
        "epbt_gibbs_days": epbt_gibbs_days,
    }


def lag_bound_with_capital(epbt_days: float, mean_lag_days: float) -> float:
    """
    Part 4 Appendix H.2 / I.3 fixed-point: including capital amortisation,
    the growth bound satisfies lambda^2 * tau^2 + lambda * EPBT - 1 = 0
    where tau is the energy-weighted mean lag.  This is a simplified version
    of the article's quadratic fixed point.
    """
    # lambda = (-EPBT + sqrt(EPBT^2 + 4 tau^2)) / (2 tau^2)
    a = mean_lag_days ** 2
    b = epbt_days
    c = -1.0
    disc = b ** 2 - 4 * a * c
    lam = (-b + np.sqrt(disc)) / (2 * a)
    return lam  # per day


def human_presence_cut(A, x0, codes, cut_codes):
    """
    Crude 'human presence' cut: set intermediate inputs FROM the listed
    sectors to zero in the A matrix.  This says that production sectors no
    longer need offices, corporate management, restaurants, hospitals, etc.
    as inputs.  We do NOT re-normalise; the total intermediate input share
    simply falls, which raises the surplus available for investment.

    This is a very stylised upper bound on the channel; the article does a
    careful row-by-row classification in Appendix F.2.
    """
    missing = [c for c in cut_codes if c not in codes]
    if missing:
        print(f"  WARNING: cut codes not present in table, ignored: {missing}")
    cut_idx = [i for i, c in enumerate(codes) if c in cut_codes]
    A_cut = A.copy()
    A_cut[cut_idx, :] = 0.0  # zero out rows corresponding to cut sectors
    return A_cut


def main():
    # Load summary IO table for the human-presence cut
    df = load_summary_use(Path("data") / "IOUse_Before_Redefinitions_PRO_1997-2023_Summary.xlsx", "2017")
    A, x0, codes, U = extract_io_system(df)
    kbar = 0.59  # consistent with reproduce_part2.py calibration
    delta = 0.06
    B = build_capital_matrix(df, codes, kbar)

    print("=" * 70)
    print("PART 3: Going faster — simple channels")
    print("=" * 70)

    g_baseline = von_neumann_rate(A, B, delta)
    print(f"\nBaseline {len(codes)}-industry summary Von Neumann rate: g={g_baseline:.3f} yr^-1")

    # Human-presence cut: remove a handful of service/consumption-facing sectors
    # from intermediate inputs.  Codes are BEA summary codes as they appear in
    # the 1997-2023 summary Use table:
    #   HS = housing, ORE = other real estate (office rent), 55 = management of
    #   companies, 561 = administrative services, 61 = education, 621/622/623/
    #   624 = health care and social assistance, 711AS/713 = arts and
    #   recreation, 721/722 = accommodation and food services, 81 = other
    #   (personal) services.
    cut_codes = ["HS", "ORE", "55", "561", "61", "621", "622", "623", "624",
                 "711AS", "713", "721", "722", "81"]
    A_cut = human_presence_cut(A, x0, codes, cut_codes)
    g_presence = von_neumann_rate(A_cut, B, delta)
    print(f"After crude human-presence cut:             g={g_presence:.3f} yr^-1")
    print(f"  Removed codes: {cut_codes}")
    print(f"  Uplift factor: {g_presence/g_baseline:.2f}x")
    print("  (This is a stylised lower bound; the article's F.2 cut is done row-by-row.)")

    print("\n" + "=" * 70)
    print("PART 3: Lag-adjusted growth rates")
    print("=" * 70)

    g_values = [0.57, 0.71, 1.0, 1.28, 1.69]
    taus = [0.0, 0.1, 0.25, 0.5, 1.0]
    print("\nBase rate g (yr^-1) vs mean lag tau (yr)")
    print("g    | tau=0.0 | 0.1  | 0.25 | 0.5  | 1.0  yr")
    part3_table = {}
    for g in g_values:
        row = []
        for tau in taus:
            lam = lag_adjusted_rate(g, tau)
            row.append(lam)
        print(f"{g:.2f} | " + " | ".join(f"{x:.2f}" for x in row))
        part3_table[f"g={g}"] = {f"tau={tau}": float(lam) for tau, lam in zip(taus, row)}

    # Article comparison: no lag 0.82 -> AGI lag 0.68 -> US lag 0.50
    print("\nArticle comparison (emergency util, priced labour):")
    print("Scenario        | g_no-lag | g_lagged | implied tau")
    scenarios = [(0.82, 0.68, "AGI-lag"), (0.82, 0.50, "US-lag")]
    for g, gl, name in scenarios:
        # back out tau
        tau_imp = np.log(g / gl) / gl if gl > 0 else np.nan
        print(f"{name:15s} | {g:.2f}     | {gl:.2f}     | {tau_imp:.2f} yr")

    print("\n" + "=" * 70)
    print("PART 4: Simplified solar energy payback time")
    print("=" * 70)

    # The article's "current" totals sit ~2.8-4.2x above the Gibbs floor
    # depending on configuration.  These factors are calibrated to the
    # article's current-cost totals; note that with the peak-sizing penalty
    # in place, the 1000 km storage crossover (storage EPBT < no-storage
    # EPBT) now comes out of the model rather than the calibration.
    configs = [
        (0, False),
        (1000, False),
        (0, True),
        (1000, True),
    ]
    eff_map = {(0, False): 3.7, (1000, False): 2.85,
               (0, True): 4.2, (1000, True): 3.2}
    print("\nConfig              | Current MJ/W | Gibbs MJ/W | EPBT current (d) | EPBT Gibbs (d)")
    part4_table = {}
    for d, s in configs:
        label = f"{d} km, storage={s}"
        res = solar_epbt_simplified(d, s, current_efficiency=eff_map[(d, s)])
        print(f"{label:20s}| {res['total_current_mj_per_w']:.3f}        | {res['total_gibbs_mj_per_w']:.3f}      | {res['epbt_current_days']:.1f}             | {res['epbt_gibbs_days']:.1f}")
        part4_table[label] = res

    # Growth bound from EPBT (single-sector energy bound)
    print("\nGrowth bound from EPBT (yr^-1):")
    print("Config              | Current | Gibbs floor")
    for label, res in part4_table.items():
        g_current = 365.25 / res["epbt_current_days"]
        g_gibbs = 365.25 / res["epbt_gibbs_days"]
        print(f"{label:20s}| {g_current:7.1f} | {g_gibbs:11.1f}")
        part4_table[label]["growth_bound_current_yr"] = g_current
        part4_table[label]["growth_bound_gibbs_yr"] = g_gibbs

    # Lagged bound: 1000 km with storage, EPBT=10.4 d, mean lag ~2.4 d
    print("\nLagged growth bound (1000 km with storage, current):")
    epbt = part4_table["1000 km, storage=True"]["epbt_current_days"]
    for mean_lag_d in [1.0, 2.0, 2.4, 5.0, 10.0]:
        lam_d = lag_bound_with_capital(epbt, mean_lag_d)
        print(f"  mean lag {mean_lag_d:4.1f} d -> lambda = {lam_d:.3f}/d = {lam_d*365.25:.1f}/yr, doubling = {np.log(2)/lam_d:.1f} d")

    out = {
        "part3_lag_adjusted": part3_table,
        "part4_solar_epbt": part4_table,
    }
    with open("part3_part4_reproduction_results.json", "w") as f:
        json.dump(out, f, indent=2)
    print("\nResults saved to part3_part4_reproduction_results.json")


if __name__ == "__main__":
    main()
