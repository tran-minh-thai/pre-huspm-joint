#!/usr/bin/env python3
"""Summary tables of the campaign, computed once and read by both the paper tables and the
scenario READMEs.

    python3 analysis/scenario_tables.py        # writes the CSV and LaTeX files below to OUT_DIR

make_figures.main() calls export_all(). Writes:

    table_static_summary.csv     SC1, SC3: HUSP-count agreement, cells where the proposal is
                                 fastest, the fastest baseline over the proposal per cell
    table_static_geomean.csv     SC1, SC3: geometric mean of each baseline's runtime over the
                                 proposal's, on all cells and at the default threshold
    table_static_joint_miner_uut.csv  SC1, SC3: the proposal's miner at UUT (Joint-miner@UUT)
                                 against HUSP-ULL and HUSP-SP at the same cutoff, per cell
    table_SC4_cells.csv          SC4: pre-large set, heap and runtime per database, floor, arm
    table_SC2_memory.csv         memory SC2: state after the last increment and peak live set
    table_SC5_cells.csv          SC5: total time per (database, K, shape, arm), the proposal's
                                 rescans, the fastest arm of the cell, and the fastest way of
                                 remining with its margin over the proposal
    table_PreHUSPM_fidelity.csv  Pre-HUSPM reimplemented, in its paper's setting: rescans, time
    table_SC6_by_op.csv          SC6: rescans and time by kind of operation, all seeds
    table_SC7_block_index.csv    SC7: the increments without a rescan, with and without the index
    table_agreement.csv          HUSP-count agreement of every finished arm in SC1, SC3, SC5
    paper_numbers.csv            every number the paper quotes, key -> value
    table_SC2_runtime.tex        the SC2 runtime table of the paper
    table_SC2_rule_a.tex         the rescan rule on SC2; analysis/summary_tables.py prints it as part (a)
                                 of table_SC2_rule.tex
    table_databases.tex          the databases and the thresholds of SC1 and SC3
"""
import glob
import json
import math
import os
import re
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rename_arms
import verify_records
import make_figures as mf  # noqa: E402

_STARTED = float(os.environ.get("HUSP_RUN_STARTED") or time.time())   # tables older than this were not written by this run

P = mf.PROPOSED
REM = "Remine-from-scratch"
INC_ARMS = [P, "Pre-HUSPM-SWUmax", "Pre-HUSPM-TSU", REM, "IncUSP-Miner+"]
# SC2's competitors: the incremental baselines and every way of remining. The arms that change
# one component of the proposal (ISOLATION_ARMS) are not competitors and appear in their own table.
SC2_ARMS = INC_ARMS + ["Remine-HUSP-ULL", "Remine-HUSP-SP"]
# Remining with the proposal's own miner at UUT: a control for how much of the lead comes from the
# maintenance and how much from the cutoff. It is a way of remining, so it takes part in every
# "fastest competitor" and runner-up count; the printed SC2 tables keep SC2_ARMS.
OWN_UUT = "Remine-own-UUT"
# Remining at the threshold with the proposal's own miner, reusing the per-sequence data an earlier
# operation built (the arm directory Remine-own-UUT, read with rivals=False). The paper's Remine-UUT-R;
# the rival Remine-UUT is the arm that rebuilds that data inside the clock (make_figures.RIVAL_SOURCE).
OWN_UUT_REUSE = "Remine-own-UUT-reuse"
SC2_COMPETITORS = SC2_ARMS + [OWN_UUT]
# the arms of the SC2 memory run: the incremental baselines, Remine, and remining with the proposal's
# own miner at UUT (Remine-HUSP-ULL and Remine-HUSP-SP have no memory run)
MEMORY_ARMS = INC_ARMS + [OWN_UUT]
# every way of remining: a new mine of the whole database after every operation
REMINE_ARMS = [REM, "Remine-HUSP-ULL", "Remine-HUSP-SP", OWN_UUT]
# The proposal with one maintenance component changed: Pre-HUSPM's rescan tests, Pre-HUSPM's
# tracking (alone and with its SWUmax test), and the discard floor L_ref + min_{i in X} A_i or L_ref
# alone instead of L_ref + max_{i in X} A_i.
PREHUSPM_TRACKING = "Joint-rule+PreHUSPM-tracking"
PREHUSPM_MAINTENANCE = "Joint-miner+SWUmax+PreHUSPM-tracking"
PREHUSPM_BASELINES = ("Pre-HUSPM-SWUmax", "Pre-HUSPM-TSU")
ISOLATION_ARMS = ["Joint-miner+SWUmax", "Joint-miner+TSU", PREHUSPM_TRACKING, PREHUSPM_MAINTENANCE,
                  "Joint-rule+min-floor", "Joint-rule+plain-floor"]
# In the incremental scenarios P is the method, the proposal with the rescan floor selection
# (arm Pre-HUSPM-Joint on disk); FIXED is the proposal at the
# fixed floor r_l, kept as an ablation row: a version of the method, not a competitor.
FIXED = mf.FIXED
FS = FIXED     # the version of the proposal that is not a competitor


def gmean(x):
    x = np.asarray(x, float)
    x = x[np.isfinite(x) & (x > 0)]
    return float(np.exp(np.log(x).mean())) if len(x) else float("nan")


# ------------------------------------------------------------------------------ static
def static_cells(df):
    """(database, threshold, algorithm) -> the row of that run. With several replicates per
    cell (SC1) the row carries the mean runtime of the replicates that finished, and the cell
    counts as finished when at least one did; the pattern count must agree over them."""
    df = mf.parse_su(df)
    cells = {}
    for key, g in df.groupby(["dataset", "su", "algorithm"]):
        ok = g[g["finished"]]
        r = (ok if len(ok) else g).iloc[0].copy()
        if len(ok):
            if ok["total_patterns_found"].nunique() != 1:
                raise ValueError(f"{key}: the replicates disagree on the pattern count")
            r["runtime_ms"] = float(ok["runtime_ms"].mean())
            r["runtime_min"] = float(ok["runtime_ms"].min())
            r["runtime_max"] = float(ok["runtime_ms"].max())
        r["replicates"] = len(ok)
        cells[(key[0], float(key[1]), key[2])] = r
    return cells


def static_summary(cells, default_only=False):
    """Agreement of the HUSP counts, and the proposal's runtime against each baseline."""
    pairs = sorted({(d, su) for d, su, _ in cells})
    if default_only:
        pairs = [(d, su) for d, su in pairs if np.isclose(su, mf.default_su(d))]
    agree = n_pairs = fastest = n_fast = 0
    separated, ties = [], []     # wins every run of which beats every run of the best baseline;
                                 # cells whose runs overlap those of the best baseline
    disagree, vs_best, excluded = [], [], []
    per_base = {a: [] for a in mf.STATIC_ORDER if a != P}
    faster_on = {a: [] for a in mf.STATIC_ORDER if a != P}   # cells where the baseline wins
    for d, su in pairs:
        fin = {a: cells[(d, su, a)] for a in mf.STATIC_ORDER
               if (d, su, a) in cells and bool(cells[(d, su, a)]["finished"])}
        if len(fin) >= 2:
            n_pairs += 1
            if len({int(r["total_patterns_found"]) for r in fin.values()}) == 1:
                agree += 1
            else:
                disagree.append(f"{d} at {su:g}")
        if P not in fin:
            continue
        pm_ = float(fin[P]["runtime_ms"])
        others = {a: float(r["runtime_ms"]) for a, r in fin.items() if a != P}
        if pm_ <= 0 or any(v <= 0 for v in others.values()):
            excluded.append(f"{d} at {su:g}")
            continue
        if others:
            n_fast += 1
            fastest += int(pm_ < min(others.values()))
            vs_best.append(min(others.values()) / pm_)
            best = min(others, key=others.get)
            p_r, b_r = fin[P], fin[best]
            if p_r.get("replicates", 1) >= 2 and b_r.get("replicates", 1) >= 2:
                if p_r["runtime_max"] < b_r["runtime_min"]:
                    separated.append(f"{d} at {su:g}")
                elif not b_r["runtime_max"] < p_r["runtime_min"]:
                    ties.append(f"{d} at {su:g} ({best})")
        for a, v in others.items():
            per_base[a].append(v / pm_)
            if v < pm_:
                faster_on[a].append((d, su, v / pm_))
    return dict(pairs=n_pairs, agree=agree, disagree=disagree, fastest=fastest, n_fast=n_fast,
                vs_best=vs_best, per_base=per_base, faster_on=faster_on, excluded=excluded,
                separated=separated, ties=ties)


def static_tables():
    summ_rows, geo_rows = [], []
    for sc in ("SC1", "SC3"):
        # SC1 and SC3 were measured three times in fresh JVMs; every comparison uses the mean
        # of the three, as the tables do
        df = mf.load_scenario(sc, replicates=True)
        if df is None:
            continue
        cells = static_cells(df)
        for scope, default_only in (("all thresholds", False), ("default threshold", True)):
            s = static_summary(cells, default_only)
            vb = np.asarray(s["vs_best"], float)
            summ_rows.append(dict(scenario=sc, scope=scope, pairs=s["pairs"], pairs_agree=s["agree"],
                                  cells=s["n_fast"], proposal_fastest=s["fastest"],
                                  proposal_fastest_separated=len(s["separated"]),
                                  ties=len(s["ties"]), tie_cells="; ".join(s["ties"]),
                                  separated_cells="; ".join(s["separated"]),
                                  best_over_proposal_median=float(np.median(vb)) if len(vb) else np.nan,
                                  best_over_proposal_min=float(vb.min()) if len(vb) else np.nan,
                                  best_over_proposal_max=float(vb.max()) if len(vb) else np.nan,
                                  excluded="; ".join(s["excluded"])))
            for a, v in s["per_base"].items():
                won = s["faster_on"][a]
                geo_rows.append(dict(scenario=sc, scope=scope, baseline=a, geomean_over_proposal=gmean(v),
                                     cells=len(v), cells_baseline_faster=int(sum(x < 1 for x in v)),
                                     baseline_faster_on="; ".join(
                                         f"{d}{'' if default_only else f' at {su:g}'} {x:.2f}" for d, su, x in won)))
    return pd.DataFrame(summ_rows), pd.DataFrame(geo_rows)


# ------------------------------------------------------------------------------ SC4
def sc4_cells():
    df = mf.load_scenario("SC4")
    if df is None:
        return pd.DataFrame()
    df = mf.parse_sl(df)
    rows = []
    for (d, sl, base), g in df.groupby(["dataset", "sl", "base_algo"]):
        r = g.iloc[-1]
        ok = bool(r["finished"])
        rows.append(dict(dataset=d, r_l=float(sl), algorithm=base,
                         status=r["status"], husps=int(r["total_patterns_found"]) if ok else np.nan,
                         prelarge=int(r["prelarge_count"]) if ok else np.nan,
                         peak_heap_mb=float(r["peak_heap_mb"]) if ok else np.nan,
                         runtime_s=float(r["runtime_ms"]) / 1000 if ok else np.nan))
    return pd.DataFrame(rows)


def sc4_ratio(cells):
    """Pre-HUSPM's pre-large set over the proposal's, on the cells where both completed."""
    t = cells.pivot_table(index=["dataset", "r_l"], columns="algorithm", values="prelarge")
    if not {"Pre-HUSPM", "Pre-HUSPM-Joint"} <= set(t.columns):
        return np.array([])
    r = (t["Pre-HUSPM"] / t["Pre-HUSPM-Joint"]).dropna()
    return r[np.isfinite(r)].to_numpy()


# ------------------------------------------------------------------------------ memory SC2
def sc2_memory():
    df = mf.load_scenario("SC2", tree=mf.MEMORY_TREE)
    if df is None:
        return pd.DataFrame()
    rows = []
    for d in [x for x in mf.SC2_DATASETS if x in set(df["dataset"])]:
        for a in MEMORY_ARMS + [FS]:
            g = df[(df["dataset"] == d) & (df["algorithm"] == a)].sort_values("iteration")
            if g.empty:
                continue
            ok = g[g["finished"]]
            inc = g[mf.is_inc(g)]
            done = int(inc["finished"].sum())
            last = ok.iloc[-1] if len(ok) else None
            rows.append(dict(dataset=d, algorithm=a, increments_done=done, increments=len(inc),
                             retained_after_last_mb=float(last["mem_retained_mb"]) if last is not None else np.nan,
                             peak_live_mb=float(ok["mem_live_mb"].max()) if len(ok) else np.nan))
    t = pd.DataFrame(rows)
    # the least state among the competitors; the floor selection is a version of the proposal
    full = t[(t["increments_done"] == t["increments"]) & t["algorithm"].isin(MEMORY_ARMS)]
    # every arm at the least value of its database (a tie marks each of them)
    low = full.groupby("dataset")["retained_after_last_mb"].min()
    least = full[full["retained_after_last_mb"] == full["dataset"].map(low)][["dataset", "algorithm"]]
    t["least_retained"] = [bool(((least["dataset"] == r.dataset) & (least["algorithm"] == r.algorithm)).any())
                           for r in t.itertuples()]
    return t


# ------------------------------------------------------------------------------ SC5
def sc2_memory_keys(put, m2):
    """The memory run of SC2: per database and arm, the state held after the last increment and
    the peak live set during an increment; for each arm, the range over the databases it
    completes; and, for an arm that stopped early, the state it held at its last increment."""
    src = "table_SC2_memory.csv"
    for r in m2.itertuples():
        k = f"SC2_mem_{r.dataset}_{r.algorithm}"
        if r.increments_done == r.increments:
            put(f"{k}_retained_mb", f"{r.retained_after_last_mb:,.0f}", src)
            put(f"{k}_peak_mb", f"{r.peak_live_mb:,.0f}", src)
        elif pd.notna(r.retained_after_last_mb):
            put(f"{k}_increments_done", int(r.increments_done), src)
            put(f"{k}_retained_at_stop_mb", f"{r.retained_after_last_mb:,.0f}", src)
            # GB as the heap size is written: 48 GB is 49,152 MB
            put(f"{k}_retained_at_stop_gb", half_up(r.retained_after_last_mb / 1024, 1), src)
    full = m2[m2["increments_done"] == m2["increments"]]
    groups = {a: [a] for a in MEMORY_ARMS}
    groups["Pre-HUSPM-both"] = ["Pre-HUSPM-SWUmax", "Pre-HUSPM-TSU"]
    for name, arms in groups.items():
        g = full[full["algorithm"].isin(arms)]
        if len(g):
            lo, hi = g.loc[g["retained_after_last_mb"].idxmin()], g.loc[g["retained_after_last_mb"].idxmax()]
            put(f"SC2_mem_{name}_retained_range", f"{lo.retained_after_last_mb:,.0f} ({lo.dataset}) to "
                f"{hi.retained_after_last_mb:,.0f} ({hi.dataset})", src)
    # the method against the proposal at the fixed floor: the largest difference of the state held
    # after the last increment, in MB and relative to the fixed floor
    pairs = [(d, g[g["algorithm"] == P], g[g["algorithm"] == FIXED]) for d, g in m2.groupby("dataset")]
    diffs = [(d, float(a.iloc[0]["retained_after_last_mb"]), float(b.iloc[0]["retained_after_last_mb"]))
             for d, a, b in pairs if len(a) and len(b)]
    if diffs:
        da = max(diffs, key=lambda x: abs(x[1] - x[2]))
        dr = max(diffs, key=lambda x: abs(x[1] - x[2]) / x[2] if x[2] else 0)
        put("SC2_mem_selection_vs_fixed_floor_max_abs_mb",
            f"{abs(da[1] - da[2]):,.0f} ({da[0]}: {da[1]:,.0f} vs {da[2]:,.0f})", src)
        put("SC2_mem_selection_vs_fixed_floor_max_pct",
            f"{100 * abs(dr[1] - dr[2]) / dr[2]:.1f} ({dr[0]}: {dr[1]:,.0f} vs {dr[2]:,.0f})", src)
        put("SC2_mem_selection_vs_fixed_floor_databases", len(diffs), src)
    # where an arm holds less than the proposal at its peak, or comes within 10% of it after the
    # last increment
    for d, g in full.groupby("dataset"):
        pr = g[g["algorithm"] == P]
        if pr.empty:
            continue
        pr = pr.iloc[0]
        for r in g[g["algorithm"] != P].itertuples():
            if r.peak_live_mb < pr.peak_live_mb:
                put(f"SC2_mem_{d}_{r.algorithm}_peak_below_proposal", f"{r.peak_live_mb:,.0f} vs {pr.peak_live_mb:,.0f}", src)
            if r.retained_after_last_mb < 1.10 * pr.retained_after_last_mb:
                put(f"SC2_mem_{d}_{r.algorithm}_retained_within_10pct",
                    f"{r.retained_after_last_mb:,.0f} vs {pr.retained_after_last_mb:,.0f}", src)


def sc5_run_totals():
    """(database, K, shape, algorithm) -> the time summed over the increments, one value per
    replicate that finished every increment."""
    df = mf.load_scenario("SC5", replicates=True)
    if df is None:
        return {}
    df = mf.parse_batch(df)
    inc = df[df["phase"] == "INC"]
    out = {}
    for (d, k, s, a, r), g in inc.groupby(["dataset", "K", "strat", "algorithm", "replicate"]):
        if g["finished"].all():
            out.setdefault((d, int(k), s, a), []).append(float(mf.ms_to_s(g["runtime_ms"]).sum()))
    return out


def sc5_cells():
    df = mf.load_mean("SC5")
    if df is None:
        return pd.DataFrame()
    df = mf.parse_batch(df)
    inc = df[df["phase"] == "INC"]
    runs = sc5_run_totals()
    # Remine-UUT-R: the arm directory Remine-own-UUT read with rivals=False, mean over its runs as above
    keep = mf.parse_batch(mf.load_mean("SC5", rivals=False))
    keep = keep[(keep["phase"] == "INC") & (keep["algorithm"] == OWN_UUT)]
    reuse = {(d, int(k), s): (mf.ms_to_s(g["runtime_ms"]).sum() if g["finished"].all() else np.nan)
             for (d, k, s), g in keep.groupby(["dataset", "K", "strat"])}
    reuse_runs = {(d, int(k), s): int(g["runs"].min()) for (d, k, s), g in keep.groupby(["dataset", "K", "strat"])}
    rows = []
    for (d, k, s), g in inc.groupby(["dataset", "K", "strat"]):
        tot = {}
        for a, ga in g.groupby("algorithm"):
            tot[a] = mf.ms_to_s(ga["runtime_ms"]).sum() if ga["finished"].all() else np.nan
        tr = reuse.get((d, int(k), s), np.nan)
        # the arms other than the proposal's versions that are faster than Remine-UUT, with Remine-UUT-R
        cand = {a: v for a, v in tot.items() if np.isfinite(v) and a not in (P, FS) and a not in ISOLATION_ARMS}
        if np.isfinite(tr):
            cand[OWN_UUT_REUSE] = tr
        faster_than_uut = sorted(a for a, v in cand.items() if OWN_UUT in cand and a != OWN_UUT and v < cand[OWN_UUT])
        # competitors only: the versions of the proposal (FS, ISOLATION_ARMS) are not rivals
        done = {a: v for a, v in tot.items() if np.isfinite(v) and a != FS and a not in ISOLATION_ARMS}
        fastest = min(done, key=done.get) if done else ""
        # the closest other arm, and whether every run of the proposal beats every run of it
        others = {a: v for a, v in done.items() if a != P}
        close = min(others, key=others.get) if others else ""
        rp, rc = runs.get((d, int(k), s, P), []), runs.get((d, int(k), s, close), [])
        runs_vs_closest = ("one run" if len(rp) < 2 or len(rc) < 2 else
                           "separated" if max(rp) < min(rc) else
                           "behind" if max(rc) < min(rp) else "overlapping")
        # the fastest way of remining (mean over the runs), and the margin no run undoes: its
        # fastest run over the proposal's slowest
        rem = {a: v for a, v in done.items() if a in REMINE_ARMS}
        crem = min(rem, key=rem.get) if rem else ""
        rr = runs.get((d, int(k), s, crem), [])
        pr = g[g["algorithm"] == P]
        rows.append(dict(dataset=d, K=int(k), shape=s,
                         **{f"total_s_{a}": tot.get(a, np.nan) for a in INC_ARMS + REMINE_ARMS[1:]},
                         proposal_rescans=int(pr["rescan_count"].max()) if len(pr) else np.nan,
                         proposal_rescan_share=float(pr["rescan_count"].max()) / int(k) if len(pr) else np.nan,
                         remine_over_proposal=tot.get(REM, np.nan) / tot.get(P, np.nan)
                         if tot.get(P) else np.nan,
                         fastest=fastest, closest=close,
                         closest_over_proposal=others[close] / tot[P] if close and tot.get(P) else np.nan,
                         reuse_s=tr, reuse_over_proposal=tr / tot[P] if tot.get(P) else np.nan,
                         runs_reuse=reuse_runs.get((d, int(k), s), 0),
                         faster_than_remine_uut=" ".join(faster_than_uut),
                         runs_proposal=len(rp), runs_closest=len(rc), runs_vs_closest=runs_vs_closest,
                         proposal_s_min=min(rp) if rp else np.nan, proposal_s_max=max(rp) if rp else np.nan,
                         closest_s_min=min(rc) if rc else np.nan, closest_s_max=max(rc) if rc else np.nan,
                         closest_remine=crem, runs_closest_remine=len(rr),
                         closest_remine_over_proposal=rem[crem] / tot[P] if crem and tot.get(P) else np.nan,
                         closest_remine_fastest_over_proposal_slowest=min(rr) / max(rp) if rr and rp else np.nan,
                         runs_vs_closest_remine=("one run" if len(rp) < 2 or len(rr) < 2 else
                                                 "separated" if max(rp) < min(rr) else
                                                 "behind" if max(rr) < min(rp) else "overlapping")))
    return pd.DataFrame(rows)


def sc5_floor_selection(put):
    """SC5 for the proposal with the floor selection: per cell its time over the proposal's and
    over the fastest competitor's (means over the runs), and whether every run of it is faster
    than every run of that competitor. Keys per database: the median and range of the ratio to the
    proposal, and the cells where the selection is faster, overlapping or slower."""
    runs = sc5_run_totals()
    src = "table_SC5_floor_selection.csv"
    rows = []
    for (d, k, sh, a), v in runs.items():
        if a != P:
            continue
        p = runs.get((d, k, sh, FIXED), [])
        comp = {b: w for (d2, k2, s2, b), w in runs.items()
                if (d2, k2, s2) == (d, k, sh) and b not in (P, FIXED) and b not in ISOLATION_ARMS and w}
        if not p or not comp:
            continue
        best = min(comp, key=lambda b: np.mean(comp[b]))
        bw = comp[best]
        side = ("faster" if max(v) < min(bw) else "slower" if max(bw) < min(v) else "overlapping")
        rows.append(dict(dataset=d, K=k, shape=sh, selection_s=np.mean(v), runs=len(v),
                         fixed_floor_s=np.mean(p), selection_over_fixed_floor=np.mean(v) / np.mean(p),
                         best_competitor=best, selection_over_best=np.mean(v) / np.mean(bw), vs_best=side))
    t = pd.DataFrame(rows)
    if not len(t):
        return t
    for d, g in t.groupby("dataset"):
        r = g["selection_over_fixed_floor"]
        put(f"SC5_FloorSelect_{d}_over_fixed_floor", f"median {r.median():.3f}, {r.min():.3f} to {r.max():.3f}", src)
        put(f"SC5_FloorSelect_{d}_vs_best_competitor",
            f"faster {int((g['vs_best'] == 'faster').sum())}, overlapping {int((g['vs_best'] == 'overlapping').sum())}, "
            f"slower {int((g['vs_best'] == 'slower').sum())} of {len(g)}", src)
    put("SC5_FloorSelect_faster_than_best", f"{int((t['vs_best'] == 'faster').sum())}/{len(t)}", src)
    return t


# ------------------------------------------------------------------------------ SC6
def sc6_by_op():
    df = mf.load_scenario("SC6", replicates=True)
    if df is None:
        return pd.DataFrame()
    ops = df[~df["op_type"].astype(str).str.contains("INIT")].copy()
    ops["kind"] = ops["op_type"].astype(str).str.extract(r"SC6_(INS|DEL_BIG|DEL|MOD)")[0]
    name = {"INS": "insertion", "DEL": "deletion", "MOD": "modification"}
    rows = []
    for d, g in ops.groupby("dataset", sort=False):
        p = g[g["algorithm"] == P].sort_values(["replicate", "iteration"])
        p = p.assign(rescanned=p.groupby("replicate")["rescan_count"].diff().fillna(p["rescan_count"]) > 0)
        for k in ["INS", "DEL", "MOD"]:
            pk = p[p["kind"] == k]
            qk = g[(g["algorithm"] == REM) & (g["kind"] == k)]
            a, b = mf.ms_to_s(pk["runtime_ms"]).sum(), mf.ms_to_s(qk["runtime_ms"]).sum()
            rows.append(dict(dataset=d, kind=name[k], operations=len(pk), rescans=int(pk["rescanned"].sum()),
                             proposal_s=a, remine_s=b, remine_over_proposal=b / a if a > 0 else np.nan))
    return pd.DataFrame(rows)


# Remining arms of the mixed streams (AutomatedExperimentRunner.MIXED_ARMS after the proposal)
MIXED_REMINE = ["Remine-from-scratch", "Remine-HUSP-ULL", "Remine-HUSP-SP", OWN_UUT, FIXED]
MIXED_KINDS = {"INS": "insertion", "DEL": "deletion", "MOD": "modification",
               "DEL_BIG": "deletion beyond the budget"}


def mixed_by_op(sc):
    """SC6, SC6D or SC6B by kind of operation, one row per (database, kind), the seeds as
    replicates. For the proposal: operations over all seeds, how many rescanned and how many
    took the direct update, and its time per seed. For each remining arm: the ratio of its time
    to the proposal's on that kind, computed per seed and reported as mean and sample standard
    deviation over the seeds where both arms finished every operation of the kind (seeds), and
    its time per seed. A row of kind "stream" does the same over every operation after the
    initial mine, with the proposal's time over the arm's as the ticket asks."""
    df = mf.load_scenario(sc, replicates=True)
    if df is None:
        return pd.DataFrame()
    ops = df[~df["op_type"].astype(str).str.contains("INIT")].copy()
    ops["kind"] = ops["op_type"].astype(str).str.extract(r"SC6_(INS|DEL_BIG|DEL|MOD)")[0]
    ops = ops[ops["kind"].notna()]
    rows = []
    for d in [x for x in mf.ALL_DATASETS if x in set(ops["dataset"])]:
        g = ops[ops["dataset"] == d]
        p = g[g["algorithm"] == P].sort_values(["replicate", "iteration"])
        # rescan_count is cumulative within a replicate: an operation rescanned when it grew
        p = p.assign(rescanned=p.groupby("replicate")["rescan_count"].diff().fillna(p["rescan_count"]) > 0)
        kinds = [k for k in ["INS", "DEL", "MOD", "DEL_BIG"] if k in set(p["kind"])] + ["stream"]
        for k in kinds:
            pk = p if k == "stream" else p[p["kind"] == k]
            row = dict(dataset=d, kind="stream" if k == "stream" else MIXED_KINDS[k],
                       operations=len(pk), seeds=pk["replicate"].nunique(),
                       rescans=int(pk["rescanned"].sum()), direct=int((~pk["rescanned"]).sum()))
            per_p = {r: mf.ms_to_s(x["runtime_ms"]).sum() for r, x in pk.groupby("replicate")
                     if x["finished"].all()}
            row["proposal_s_mean"] = np.mean(list(per_p.values())) if per_p else np.nan
            for arm in MIXED_REMINE:
                q = g[g["algorithm"] == arm]
                qk = q if k == "stream" else q[q["kind"] == k]
                per_q = {r: mf.ms_to_s(x["runtime_ms"]).sum() for r, x in qk.groupby("replicate")
                         if x["finished"].all() and len(x) == len(pk[pk["replicate"] == r])}
                common = sorted(set(per_p) & set(per_q))
                if k == "stream":
                    ratios = [per_p[r] / per_q[r] for r in common if per_q[r] > 0]
                    key = "proposal_over"
                else:
                    ratios = [per_q[r] / per_p[r] for r in common if per_p[r] > 0]
                    key = "over_proposal"
                tag = arm.replace("Remine-from-scratch", "Remine").replace(FIXED, "FixedFloor")
                row[f"{tag}_s_mean"] = np.mean([per_q[r] for r in common]) if common else np.nan
                row[f"{key}_{tag}_mean"] = np.mean(ratios) if ratios else np.nan
                row[f"{key}_{tag}_sd"] = np.std(ratios, ddof=1) if len(ratios) > 1 else np.nan
                row[f"{key}_{tag}_seeds"] = len(ratios)
            rows.append(row)
    return pd.DataFrame(rows)


# Arms of the seed-spread table of the mixed streams, in its row order, with their labels.
MIXED_SPREAD_ARMS = [(P, mf.ALGO_LABEL[P]), ("Remine-from-scratch", "Remine"), (OWN_UUT, "Remine-UUT"),
                     ("Remine-HUSP-ULL", "Remine-HUSP-ULL"), ("Remine-HUSP-SP", "Remine-HUSP-SP"),
                     ("Joint-rule+min-floor", "min floor"), ("Joint-rule+plain-floor", "plain floor")]


def mixed_seed_spread(put, out):
    """SC6, SC6D and SC6B over the five seeds. For every (scenario, database, arm): the time of
    the stream (the operations after the initial mine, summed) per seed, as mean, sample standard
    deviation, min and max over the seeds where the arm finished every operation; for the
    remining arms and the two floors also the ratio of that time to the proposal's, seed by
    seed, and the seeds where the arm is faster. For the proposal: rescans and operations taking
    the direct update by kind, mean and range over the seeds. Writes
    table_SC6_seed_spread.csv, table_SC6_seed_spread.tex and table_SC6_seed_branches.tex."""
    rows, branch = [], []
    src = "table_SC6_seed_spread.csv"
    for sc in ("SC6", "SC6D", "SC6B"):
        df = mf.load_scenario(sc, replicates=True)
        if df is None:
            continue
        ops = df[~df["op_type"].astype(str).str.contains("INIT")].copy()
        ops["kind"] = ops["op_type"].astype(str).str.extract(r"SC6_(INS|DEL_BIG|DEL|MOD)")[0]
        ops = ops[ops["kind"].notna()]
        for d in [x for x in mf.ALL_DATASETS if x in set(ops["dataset"])]:
            g = ops[ops["dataset"] == d]
            per = {}
            for arm, _ in MIXED_SPREAD_ARMS:
                q = g[g["algorithm"] == arm]
                per[arm] = {r: mf.ms_to_s(x["runtime_ms"]).sum() for r, x in q.groupby("replicate")
                            if x["finished"].all() and len(x) == 20}
            pp = per[P]
            for arm, label in MIXED_SPREAD_ARMS:
                v = per[arm]
                if not v:
                    continue
                vals = list(v.values())
                row = dict(scenario=sc, dataset=d, arm=label, seeds=len(v), mean_s=np.mean(vals),
                           sd_s=np.std(vals, ddof=1) if len(vals) > 1 else np.nan,
                           min_s=min(vals), max_s=max(vals))
                common = sorted(set(v) & set(pp))
                if arm != P and common:
                    ratio = [v[r] / pp[r] for r in common]
                    row.update(seeds_compared=len(common), over_proposal_mean=np.mean(ratio),
                               over_proposal_min=min(ratio), over_proposal_max=max(ratio),
                               seeds_faster_than_proposal=sum(v[r] < pp[r] for r in common))
                rows.append(row)
            # By kind of operation: the time of a remining arm over the proposal's, seed by seed.
            for k, name in (("INS", "insertion"), ("DEL", "deletion"), ("MOD", "modification")):
                pk = {r: mf.ms_to_s(x["runtime_ms"]).sum() for r, x in g[(g["algorithm"] == P) & (g["kind"] == k)]
                      .groupby("replicate") if x["finished"].all()}
                for arm, label in MIXED_SPREAD_ARMS[1:3]:
                    qk = {r: mf.ms_to_s(x["runtime_ms"]).sum() for r, x in g[(g["algorithm"] == arm) & (g["kind"] == k)]
                          .groupby("replicate") if x["finished"].all()}
                    ratio = [qk[r] / pk[r] for r in sorted(set(pk) & set(qk)) if pk[r] > 0]
                    if ratio:
                        put(f"{sc}_{d}_{name}_{label}_over_proposal_by_seed",
                            f"{np.mean(ratio):.2f} ({min(ratio):.2f} to {max(ratio):.2f}; faster than the proposal "
                            f"in {sum(x < 1 for x in ratio)} of {len(ratio)} seeds)", src)
            p = g[g["algorithm"] == P].sort_values(["replicate", "iteration"])
            p = p.assign(rescanned=p.groupby("replicate")["rescan_count"].diff().fillna(p["rescan_count"]) > 0)
            b = dict(scenario=sc, dataset=d, seeds=p["replicate"].nunique())
            per_seed = p.groupby("replicate")
            b["rescans_mean"] = per_seed["rescanned"].sum().mean()
            b["rescans_min"], b["rescans_max"] = int(per_seed["rescanned"].sum().min()), int(per_seed["rescanned"].sum().max())
            for k, name in (("INS", "insertion"), ("DEL", "deletion"), ("MOD", "modification"),
                            ("DEL_BIG", "deletion_beyond_budget")):
                pk = p[p["kind"] == k]
                if not len(pk):
                    continue
                n = pk.groupby("replicate").size()
                dr = (~pk["rescanned"]).groupby(pk["replicate"]).sum()
                b[f"{name}_operations_per_seed"] = int(n.iloc[0])
                b[f"{name}_direct_mean"] = dr.mean()
                b[f"{name}_direct_min"], b[f"{name}_direct_max"] = int(dr.min()), int(dr.max())
            branch.append(b)
    t = pd.DataFrame(rows)
    br = pd.DataFrame(branch)
    tex_path, btex_path = os.path.join(out, "table_SC6_seed_spread.tex"), os.path.join(out, "table_SC6_seed_branches.tex")
    if not len(t):
        for path in (os.path.join(out, src), tex_path, btex_path):
            if os.path.exists(path):
                os.remove(path)
        print("[not written] table_SC6_seed_spread: no finished arm of SC6, SC6D or SC6B")
        return t
    mf.write_csv(t, os.path.join(out, src))
    mf.write_csv(br, os.path.join(out, "table_SC6_seed_branches.csv"))
    for _, r in t.iterrows():
        base = f"{r['scenario']}_{r['dataset']}_{r['arm'].replace(' ', '_')}_seed"
        put(f"{base}_time", f"{r['mean_s']:.2f} ± {r['sd_s']:.2f} ({r['min_s']:.2f} to {r['max_s']:.2f}, {int(r['seeds'])} seeds)", src)
        if pd.notna(r.get("seeds_compared")):
            put(f"{base}_over_proposal", f"{r['over_proposal_mean']:.2f} ({r['over_proposal_min']:.2f} to "
                f"{r['over_proposal_max']:.2f})", src)
            put(f"{base}_faster_than_proposal", f"{int(r['seeds_faster_than_proposal'])}/{int(r['seeds_compared'])}", src)
    for _, r in br.iterrows():
        base = f"{r['scenario']}_{r['dataset']}_proposal_seed"
        put(f"{base}_rescans", f"{r['rescans_mean']:.1f} ({r['rescans_min']} to {r['rescans_max']})", "table_SC6_seed_branches.csv")
        for name in ("insertion", "deletion", "modification", "deletion_beyond_budget"):
            if pd.notna(r.get(f"{name}_direct_mean")):
                put(f"{base}_{name}_direct", f"{r[f'{name}_direct_mean']:.1f} ({int(r[f'{name}_direct_min'])} to "
                    f"{int(r[f'{name}_direct_max'])}) of {int(r[f'{name}_operations_per_seed'])}", "table_SC6_seed_branches.csv")
    # Over every (scenario, database): the seeds in which an arm is faster than the proposal.
    for label in ("Remine", "Remine-UUT", "Remine-HUSP-ULL", "Remine-HUSP-SP"):
        s = t[(t["arm"] == label) & t["seeds_compared"].notna()]
        put(f"SC6_all_{label}_faster_than_proposal_seeds",
            f"{int(s['seeds_faster_than_proposal'].sum())}/{int(s['seeds_compared'].sum())}", src)

    names = {"SC6": "SC6", "SC6D": "SC6-D", "SC6B": "SC6-B"}
    dbs = [d for d in mf.ALL_DATASETS if d in set(t["dataset"])]
    # Each cell on two lines (mean and standard deviation over [min, max]) and each scenario as a
    # group row, so that four databases fit the text width at the text size.
    # "{}" after the line break, or "[min, max]" is read as its optional vertical space
    two = lambda a, b: f"\\begin{{tabular}}[t]{{@{{}}r@{{}}}}{a}\\\\{{}}{b}\\end{{tabular}}"
    lines = ["\\begin{table}[htbp]\\centering",
             "\\caption{Stream time (s) of SC6, SC6-D and SC6-B over five seeds}\\label{tab:sc6_seeds}",
             "\\begin{tabular*}{\\textwidth}{@{\\extracolsep\\fill}l" + "r" * len(dbs) + "}\\toprule",
             "Arm & " + " & ".join(dbs) + " \\\\"]
    for sc in ("SC6", "SC6D", "SC6B"):
        ts = t[t["scenario"] == sc]
        if not len(ts):
            continue
        lines.append(f"\\midrule\\multicolumn{{{len(dbs) + 1}}}{{l}}{{{names[sc]}}} \\\\")
        for _, label in MIXED_SPREAD_ARMS:
            cells = []
            for d in dbs:
                r = ts[(ts["dataset"] == d) & (ts["arm"] == label)]
                if not len(r):
                    cells.append("--")
                    continue
                r = r.iloc[0]
                cells.append(two(f"{r['mean_s']:.2f} $\\pm$ {r['sd_s']:.2f}", f"[{r['min_s']:.2f}, {r['max_s']:.2f}]"))
            if all(c == "--" for c in cells):
                continue
            lines.append(f"{label} & " + " & ".join(cells) + " \\\\")
    lines += ["\\bottomrule\\end{tabular*}", "\\end{table}", ""]
    open(tex_path, "w", encoding="utf-8").write("\n".join(lines))

    rng = lambda r, c: (f"{r[c + '_mean']:.1f} [{int(r[c + '_min'])}, {int(r[c + '_max'])}]"
                        if pd.notna(r.get(c + "_mean")) else "--")
    bl = ["\\begin{table}[htbp]\\centering",
          "\\caption{Rescans and direct updates of the proposal over five seeds}\\label{tab:sc6_branches}",
          "\\begin{tabular*}{\\textwidth}{@{\\extracolsep\\fill}lrrrrr}\\toprule",
          "Database & Rescans & \\multicolumn{4}{c}{Direct updates} \\\\\\cmidrule{3-6}",
          " & & Insertion & Deletion & \\begin{tabular}[b]{@{}r@{}}Deletion beyond\\\\the budget\\end{tabular} & Modification \\\\"]
    for sc in ("SC6", "SC6D", "SC6B"):
        bs = br[br["scenario"] == sc]
        if not len(bs):
            continue
        r0 = bs.iloc[0]
        per = ", ".join(f"{int(r0[f'{k}_operations_per_seed'])} {k.replace('_', ' ')}{'s' if int(r0[f'{k}_operations_per_seed']) > 1 else ''}"
                        for k in ("insertion", "deletion", "deletion_beyond_budget", "modification")
                        if pd.notna(r0.get(f"{k}_operations_per_seed")))
        bl.append(f"\\midrule\\multicolumn{{6}}{{l}}{{{names[sc]}: {per} per seed}} \\\\")
        for _, r in bs.iterrows():
            bl.append(f"{r['dataset']} & {r['rescans_mean']:.1f} [{r['rescans_min']}, {r['rescans_max']}] & "
                      f"{rng(r, 'insertion_direct')} & {rng(r, 'deletion_direct')} & "
                      f"{rng(r, 'deletion_beyond_budget_direct')} & {rng(r, 'modification_direct')} \\\\")
    bl += ["\\bottomrule\\end{tabular*}", "\\end{table}", ""]
    open(btex_path, "w", encoding="utf-8").write("\n".join(bl))
    return t


def mixed_floor_keys(put):
    """The mixed streams: the fixed-floor proposal's rescans by kind of operation; for the method,
    the deletions that came right after a rescan mined at UUT (budget 0) and how many of them
    rescanned; and, in SC6B, the positions of the deletion beyond the budget."""
    for sc in ("SC6", "SC6D", "SC6B"):
        df = mf.load_scenario(sc, replicates=True)
        if df is None:
            continue
        df = df.copy()
        df["kind"] = df["op_type"].astype(str).str.extract(r"SC6_(INS|DEL_BIG|DEL|MOD|INIT)")[0]
        src = "table_" + ("SC6_by_op_arms" if sc == "SC6" else sc + "_by_op") + ".csv"
        for d in [x for x in mf.ALL_DATASETS if x in set(df["dataset"])]:
            for arm, tag in ((FIXED, "fixed_floor"),):
                g = df[(df["dataset"] == d) & (df["algorithm"] == arm)].sort_values(["replicate", "iteration"])
                if g.empty:
                    continue
                g = g.assign(rescanned=g.groupby("replicate")["rescan_count"].diff().fillna(0) > 0)
                for k, name in (("INS", "insertion"), ("DEL", "deletion"), ("MOD", "modification"),
                                ("DEL_BIG", "deletion_beyond_the_budget")):
                    gk = g[g["kind"] == k]
                    if len(gk):
                        put(f"{sc}_{d}_{name}_{tag}_rescans", f"{int(gk['rescanned'].sum())}/{len(gk)}", src)
            m = df[(df["dataset"] == d) & (df["algorithm"] == P)].sort_values(["replicate", "iteration"])
            if len(m):
                m = m.assign(rescanned=m.groupby("replicate")["rescan_count"].diff().fillna(0) > 0,
                             floor_before=m.groupby("replicate")["sl_min_eff"].shift(1))
                after = m[(m["kind"] == "DEL") & (m["floor_before"] >= 1 - 1e-12)]
                put(f"{sc}_{d}_deletions_after_a_mine_at_uut", f"{int(after['rescanned'].sum())} of {len(after)} rescanned",
                    src)
                dels = m[m["kind"] == "DEL"]
                put(f"{sc}_{d}_deletions_rescanned_total", f"{int(dels['rescanned'].sum())}/{len(dels)}", src)
        if sc == "SC6B":
            big = df[(df["kind"] == "DEL_BIG") & (df["algorithm"] == P)]
            if len(big):
                pos = sorted(int(x) for x in big["iteration"])
                put("SC6B_large_deletion_positions", f"{pos[0]} to {pos[-1]} ({len(pos)} database and seed pairs)",
                    "table_SC6B_by_op.csv")


# ------------------------------------------------------------------------------ SC7
def sc7_block_index():
    df = mf.load_scenario("SC7")
    if df is None:
        return pd.DataFrame()
    inc = df[df["algorithm"].isin([P + "-rescan-rule", P + "-no-block-index"]) & mf.is_inc(df)]
    rows = []
    for d in [x for x in mf.ALL_DATASETS if x in set(inc["dataset"])]:
        on = inc[(inc["dataset"] == d) & (inc["algorithm"] == P + "-rescan-rule")]
        nb = inc[(inc["dataset"] == d) & (inc["algorithm"] == P + "-no-block-index")]
        d_on = on[on["cub_triggered"].astype(str).str.lower() == "false"]
        d_nb = nb[nb["cub_triggered"].astype(str).str.lower() == "false"]
        rows.append(dict(dataset=d, increments_without_rescan=len(d_on),
                         with_index_ms=float(d_on["runtime_ms"].sum()), without_index_ms=float(d_nb["runtime_ms"].sum()),
                         sequences_read_with=int(d_on["blocks_read"].sum()),
                         sequences_read_without=int(d_nb["blocks_read"].sum()),
                         total_with_s=float(mf.ms_to_s(on["runtime_ms"]).sum()),
                         total_without_s=float(mf.ms_to_s(nb["runtime_ms"]).sum())))
    return pd.DataFrame(rows)


def sc7_block_size():
    """Block-size sweep of the block index on the SC2 stream. Pre-HUSPM-Joint-rescan-rule is the default
    block size; Pre-HUSPM-Joint-bsz-<n> the others. Sequences read and time are summed over the
    increments that took the direct update; the rescan decisions do not read the index, so
    every arm has the same set of such increments; total_s is the time of the 100 increments, without
    the initial mine (until 2026-12-02 it included it, unlike the stream times it was printed next to).
    counts_equal compares HUSP and pre-large
    counts with the default arm row by row."""
    df = mf.load_scenario("SC7")
    if df is None:
        return pd.DataFrame()
    arms = {P + "-rescan-rule": None}
    arms.update({a: int(a.rsplit("-", 1)[1]) for a in set(df["algorithm"]) if str(a).startswith(P + "-bsz-")})
    if len(arms) == 1:
        return pd.DataFrame()
    rows = []
    for d in [x for x in mf.ALL_DATASETS if x in set(df["dataset"])]:
        ref = df[(df["dataset"] == d) & (df["algorithm"] == P + "-rescan-rule")]
        if ref.empty:
            continue
        default_bsz = int(ref["block_size"].iloc[0])
        ref_sig = list(zip(ref["total_patterns_found"], ref["prelarge_count"]))
        ref_direct = set(ref.loc[mf.is_inc(ref) & (ref["cub_triggered"].astype(str).str.lower() == "false"),
                                 "iteration"])
        for arm, bsz in arms.items():
            g = df[(df["dataset"] == d) & (df["algorithm"] == arm)]
            if g.empty:
                continue
            inc = g[mf.is_inc(g)]
            direct = inc[inc["cub_triggered"].astype(str).str.lower() == "false"]
            sig = list(zip(g["total_patterns_found"], g["prelarge_count"]))
            rows.append(dict(dataset=d, block_size=default_bsz if bsz is None else bsz,
                             default=bsz is None,
                             increments_without_rescan=len(direct),
                             same_direct_increments=set(direct["iteration"]) == ref_direct,
                             sequences_read=int(direct["blocks_read"].sum()),
                             direct_ms=float(direct["runtime_ms"].sum()),
                             # the 100 increments, without the initial mine, as the stream times of
                             # sc7 (SC7_stream_*_s) and the SC2 replicates are summed
                             total_s=float(mf.ms_to_s(inc["runtime_ms"]).sum()),
                             counts_equal=f"{sum(a == b for a, b in zip(sig, ref_sig))}/{len(ref_sig)}"))
    order = {d: i for i, d in enumerate(mf.ALL_DATASETS)}
    out = pd.DataFrame(rows)
    out = out.sort_values(["dataset", "block_size"], key=lambda c: c.map(order) if c.name == "dataset" else c)
    out = out.reset_index(drop=True)
    # Nested blocks: if a block size divides the next one, the smaller blocks refine the larger
    # ones and the sequences read cannot decrease. Checked on every consecutive pair that nests.
    checks = []
    for d, g in out.groupby("dataset"):
        g = g.sort_values("block_size")
        for (_, a), (_, b) in zip(g.iterrows(), g.iloc[1:].iterrows()):
            if b["block_size"] % a["block_size"] == 0:
                checks.append(a["sequences_read"] <= b["sequences_read"])
    out.attrs["nested_pairs"] = len(checks)
    out.attrs["nested_pairs_monotone"] = sum(checks)
    return out


# ------------------------------------------------------------------------------ explored nodes, one convention
ROOT_ITEMS = os.path.join(mf.DATA_DIR, "invariant-root-items", "root_items.csv")


def root_stopped():
    """(scenario, database, threshold, ips) -> root items that receive a list and are stopped
    at once by the node bound (analysis/root_items.py); empty when the file is missing."""
    if not os.path.exists(ROOT_ITEMS):
        return {}
    r = pd.read_csv(ROOT_ITEMS)
    if "arm" not in r.columns:
        r["arm"] = P
    return {(x["scenario"], x["dataset"], round(float(x["su"]), 9), x["ips"]) + (() if x["arm"] == P else (x["arm"],)):
            int(x["root_stopped"]) for _, x in r.iterrows()}


def explored_one_convention():
    """Explored nodes of SC1 and SC3 with the proposal counted as the baselines count: a node only
    when it passes the bound, i.e. explored_nodes minus the root items stopped at once. Ratios of
    each baseline's count over the proposal's, per database and threshold; a cell whose root count
    is missing is named in `missing`, not dropped."""
    stop = root_stopped()
    rows = []
    for sc in ("SC1", "SC3"):
        df = mf.load_scenario(sc)
        if df is None:
            continue
        cells = static_cells(df)
        for d, su in sorted({(d, su) for d, su, _ in cells}):
            pr = cells.get((d, su, P))
            if pr is None or not bool(pr["finished"]):
                continue
            k = (sc, d, round(su, 9), "once")
            row = dict(scenario=sc, dataset=d, su=f"{su:g}", default=bool(np.isclose(su, mf.default_su(d))),
                       proposal_explored=int(pr["explored_nodes"]),
                       root_stopped=stop.get(k), missing=k not in stop)
            row["proposal_explored_bound"] = (row["proposal_explored"] - row["root_stopped"]
                                              if row["root_stopped"] is not None else None)
            for a in mf.STATIC_ORDER:
                if a == P:
                    continue
                r = cells.get((d, su, a))
                ok = r is not None and bool(r["finished"])
                row[f"explored_{a}"] = int(r["explored_nodes"]) if ok else None
                pb = row["proposal_explored_bound"]
                row[f"ratio_{a}"] = (int(r["explored_nodes"]) / pb) if ok and pb else None
            rows.append(row)
    return pd.DataFrame(rows)


# ------------------------------------------------------------------------------ miner at UUT
AT_UUT = "Joint-miner@UUT"     # the proposal's miner with its cutoff at UUT, as HUSP-ULL and HUSP-SP
AT_UUT_RIVALS = ("HUSP-ULL", "HUSP-SP")


def _separation(a, b):
    """'<x> faster separated' when every run of one side beats every run of the other, else
    'overlapping'; 'one run' when a side has fewer than two runs."""
    if len(a) < 2 or len(b) < 2:
        return "one run"
    if max(a) < min(b):
        return "first faster separated"
    if max(b) < min(a):
        return "second faster separated"
    return "overlapping"


def static_at_uut():
    """SC1 and SC3, the proposal's miner at UUT (AT_UUT) against HUSP-ULL and HUSP-SP at the same
    cutoff, per (database, threshold): runtime over the replicates (mean, sample deviation, min,
    max), the HUSP count against HUSP-ULL's, explored nodes counted both ways (with and without the
    root items the node bound stops at once), the SC1 live set (every measurement), and each rival's
    mean runtime, explored nodes and live set over AT_UUT's with the separation of the runs. The
    proposal at r_l * UUT is the last column group, as the cost of its lower cutoff."""
    stop = root_stopped()
    live = {}
    mem = mf.load_scenario("SC1", tree=mf.memory_tree("SC1"))
    trees = [mem] + [mf.load_scenario("SC1", tree=os.path.relpath(rd, mf.DATA_DIR))
                     for rd in mf.memory_replicate_dirs("SC1")]
    for t in trees:
        if t is None:
            continue
        for x in mf.parse_su(t).itertuples():
            if x.finished:
                live.setdefault((x.dataset, round(x.su, 9), x.algorithm), []).append(float(x.mem_live_mb))
    rows = []
    for sc in ("SC1", "SC3"):
        df = mf.load_scenario(sc, replicates=True)
        if df is None:
            continue
        df = mf.parse_su(df)
        for (d, su), g in df.groupby(["dataset", "su"]):
            j = g[g["algorithm"] == AT_UUT]
            if j.empty:
                continue
            ok = j[j["finished"]]
            t = mf.ms_to_s(ok["runtime_ms"])
            row = dict(scenario=sc, dataset=d, su=f"{su:g}", default=bool(np.isclose(su, mf.default_su(d))),
                       runs=len(ok), failed=int((~j["finished"]).sum()),
                       time_s_mean=float(t.mean()) if len(t) else np.nan,
                       time_s_sd=float(t.std(ddof=1)) if len(t) >= 2 else np.nan,
                       time_s_min=float(t.min()) if len(t) else np.nan,
                       time_s_max=float(t.max()) if len(t) else np.nan)
            for col in ("total_patterns_found", "explored_nodes"):
                if ok[col].nunique() > 1:
                    raise ValueError(f"{sc} {d} {su:g}: the replicates of {AT_UUT} disagree on {col}")
            row["husps"] = int(ok["total_patterns_found"].iloc[0]) if len(ok) else np.nan
            row["explored_with_root"] = int(ok["explored_nodes"].iloc[0]) if len(ok) else np.nan
            k = (sc, d, round(su, 9), "once", AT_UUT)
            row["root_stopped"] = stop.get(k)
            row["explored"] = (row["explored_with_root"] - row["root_stopped"]
                               if row["root_stopped"] is not None and len(ok) else np.nan)
            lv = live.get((d, round(su, 9), AT_UUT), []) if sc == "SC1" else []
            row["live_mb"] = ";".join(f"{v:g}" for v in lv)
            row["live_mb_mean"] = float(np.mean(lv)) if lv else np.nan
            for a in AT_UUT_RIVALS + (P,):
                b = g[(g["algorithm"] == a) & g["finished"]]
                tb = mf.ms_to_s(b["runtime_ms"])
                tag = "proposal" if a == P else a
                row[f"{tag}_runs"] = len(b)
                row[f"{tag}_time_s_mean"] = float(tb.mean()) if len(b) else np.nan
                row[f"{tag}_over_jm"] = (float(tb.mean()) / row["time_s_mean"]
                                         if len(b) and row["time_s_mean"] > 0 else np.nan)
                sep = _separation(list(t), list(tb)) if len(b) else "absent"
                row[f"{tag}_separation"] = sep.replace("first", "jm").replace("second", tag)
                if a == P:
                    continue
                row[f"{a}_husps"] = int(b["total_patterns_found"].iloc[0]) if len(b) else np.nan
                row[f"{a}_explored"] = int(b["explored_nodes"].iloc[0]) if len(b) else np.nan
                row[f"{a}_explored_over_jm"] = (row[f"{a}_explored"] / row["explored"]
                                                if len(b) and row["explored"] and row["explored"] > 0 else np.nan)
                lb = live.get((d, round(su, 9), a), []) if sc == "SC1" else []
                row[f"{a}_live_mb_mean"] = float(np.mean(lb)) if lb else np.nan
                row[f"{a}_live_over_jm"] = (float(np.mean(lb)) / row["live_mb_mean"]
                                            if lb and row["live_mb_mean"] > 0 else np.nan)
            row["husps_equal_HUSP-ULL"] = (bool(row["husps"] == row["HUSP-ULL_husps"])
                                           if len(ok) and row["HUSP-ULL_runs"] else None)
            rows.append(row)
    order = {d: i for i, d in enumerate(mf.ALL_DATASETS)}
    out = pd.DataFrame(rows)
    if len(out):
        out = out.sort_values(["scenario", "dataset", "su"], key=lambda s: s.map(order) if s.name == "dataset"
                              else (s.astype(float) if s.name == "su" else s)).reset_index(drop=True)
    return out


def static_at_uut_keys(put, t, src="table_static_joint_miner_uut.csv"):
    """Keys of static_at_uut(), per scenario and scope (default threshold, all thresholds): the
    geometric mean of each rival's runtime, explored nodes and live set over AT_UUT's, with min
    and max of the runtime ratio; the cells where AT_UUT is faster, faster with every run
    separated, or slower with every run separated; the HUSP agreement with HUSP-ULL; and, at the
    default threshold, AT_UUT's runtime and explored nodes per database."""
    for sc, gs in t.groupby("scenario"):
        n_cmp = int(gs["husps_equal_HUSP-ULL"].notna().sum())
        n_eq = int(gs["husps_equal_HUSP-ULL"].eq(True).sum())
        put(f"{sc}_{AT_UUT}_husps_equal_HUSP-ULL", f"{n_eq}/{n_cmp}", src)
        put(f"{sc}_{AT_UUT}_runs", int(gs["runs"].sum()), src)
        # HUSP-SP counts a node below the root only when its PEU passes, as AT_UUT does once the
        # root items its node bound stops at once are taken off: equal counts check those items
        both = gs[gs["HUSP-SP_explored"].notna() & gs["explored"].notna()]
        put(f"{sc}_{AT_UUT}_nodes_equal_HUSP-SP", f"{int((both['HUSP-SP_explored'] == both['explored']).sum())}/{len(both)}", src)
        put(f"{sc}_{AT_UUT}_runs_failed", int(gs["failed"].sum()), src)
        for scope, g in (("default", gs[gs["default"]]), ("all", gs)):
            for a in AT_UUT_RIVALS + ("proposal",):
                k = f"{sc}_{scope}_{a}_over_{AT_UUT}"
                v = g[f"{a}_over_jm"].dropna()
                put(f"{k}_geomean", f"{gmean(v):.2f}", src)
                put(f"{k}_cells", len(v), src)
                if len(v):
                    put(f"{k}_min", f"{v.min():.2f}", src)
                    put(f"{k}_max", f"{v.max():.2f}", src)
                put(f"{k}_miner_faster", f"{int((v > 1).sum())}/{len(v)}", src)
                put(f"{k}_miner_faster_separated", f"{int((g[f'{a}_separation'] == 'jm faster separated').sum())}/{len(v)}", src)
                put(f"{k}_miner_slower_separated", f"{int((g[f'{a}_separation'] == f'{a} faster separated').sum())}/{len(v)}", src)
                slower = g[g[f"{a}_over_jm"] < 1]
                if len(slower):
                    put(f"{k}_miner_slower_on", "; ".join(
                        f"{r['dataset']}{'' if scope == 'default' else ' at ' + r['su']} {r[f'{a}_over_jm']:.2f}"
                        for _, r in slower.iterrows()), src)
                if a == "proposal":
                    continue
                e = g[f"{a}_explored_over_jm"].dropna()
                put(f"{sc}_{scope}_nodes_{a}_over_{AT_UUT}_geomean", f"{gmean(e):.2f}", src)
                put(f"{sc}_{scope}_nodes_{a}_over_{AT_UUT}_miner_fewer", f"{int((e > 1).sum())}/{len(e)}", src)
                lv = g[f"{a}_live_over_jm"].dropna()
                if len(lv):
                    put(f"{sc}_{scope}_live_{a}_over_{AT_UUT}_geomean", f"{gmean(lv):.3g}", src)
                    put(f"{sc}_{scope}_live_{a}_over_{AT_UUT}_miner_less", f"{int((lv > 1).sum())}/{len(lv)}", src)
        for _, r in gs[gs["default"]].iterrows():
            k = f"{sc}_{AT_UUT}_{r['dataset']}"
            put(f"{k}_time_s", f"{r['time_s_mean']:.{mf.pm_digits(r['time_s_mean'])}f}", src)
            put(f"{k}_explored", int(r["explored"]), src)
            put(f"{k}_explored_with_root", int(r["explored_with_root"]), src)


# ------------------------------------------------------------------------------ joint-rule tightness
TIGHTNESS = os.path.join(mf.DATA_DIR, "invariant-joint-rule-tightness", "console.txt")


def tightness_keys(put, src="invariant-joint-rule-tightness/console.txt"):
    """Keys of the brute-force check of the discard floors and of the two tightness constructions
    (analysis/joint_rule_tightness.py): per regime the states, discards and mismatching states of
    each floor, the trigger construction on both sides of beta, the max-floor construction on both
    sides of the floor, and the faults caught. A line that is missing ends the export."""
    if not os.path.exists(TIGHTNESS):
        print(f"[not written] tightness keys: {TIGHTNESS} is missing")
        return
    text = open(TIGHTNESS, encoding="utf-8").read()

    def need(pattern, where):
        m = re.search(pattern, where, flags=re.M)
        if m is None:
            sys.exit(f"{TIGHTNESS}: no line matches {pattern!r}")
        return m

    blocks = re.split(r"^== ", text, flags=re.M)[1:]
    for b in blocks:
        head = b.splitlines()[0]
        if head.startswith("self-test"):
            faults = re.findall(r"^fault: (.+) -> (caught|missed)$", b, flags=re.M)
            put("tight_selftest_faults_caught", f"{sum(1 for _, r in faults if r == 'caught')}/{len(faults)}", src)
            continue
        m = need(r"regime (\w+): (\d+) random streams of (\d+) operations", head)
        reg = m.group(1)
        put(f"tight_{reg}_streams", int(m.group(2)), src)
        put(f"tight_{reg}_operations_per_stream", int(m.group(3)), src)
        for name, states, disc, above, mis in re.findall(
                r"^floor (\w+)\s+\(.*?\): states (\d+), discards (\d+) \(at or above the min floor: (\d+)\), "
                r"mismatching states (\d+)", b, flags=re.M):
            k = f"tight_{reg}_floor_{name}"
            put(f"{k}_states", int(states), src)
            put(f"{k}_discards", int(disc), src)
            put(f"{k}_discards_at_or_above_min_floor", int(above), src)
            put(f"{k}_mismatching_states", int(mis), src)
        t = need(r"^trigger: states with Phi > beta (\d+), construction gives an untracked HUSP (\d+); states with "
                 r"Phi <= beta (\d+), succeeded (\d+); outside U- <= \(1 - lambda\) TU_ref (\d+)", b)
        for key, v in zip(("above_beta", "above_beta_constructed", "at_or_below_beta",
                           "at_or_below_beta_constructed", "outside_condition"), t.groups()):
            put(f"tight_{reg}_trigger_{key}", int(v), src)
        f = need(r"^max floor: patterns at or above it (\d+), made HUSPs (\d+); below it (\d+), made HUSPs (\d+); "
                 r"excluded states \(no insertion, Phi = beta\) (\d+)", b)
        for key, v in zip(("at_or_above", "at_or_above_made_husps", "below", "below_made_husps", "excluded_states"),
                          f.groups()):
            put(f"tight_{reg}_maxfloor_{key}", int(v), src)
    for name, n, r in re.findall(r"^faulty floor (\w+): mismatching states over all regimes (\d+) -> (\w+)$", text,
                                 flags=re.M):
        put(f"tight_fault_{name}_mismatching_states", int(n), src)
        put(f"tight_fault_{name}", r, src)
    # totals over the regimes, as one sentence of the paper states them
    tot = {}
    for b in blocks:
        if not b.startswith("regime"):
            continue
        fm = need(r"^floor max\s+\(.*?\): states (\d+), discards (\d+)", b)
        tr = need(r"construction gives an untracked HUSP (\d+)", b)
        mf_ = need(r"patterns at or above it \d+, made HUSPs (\d+)", b)
        for name, v in (("states", fm.group(1)), ("floor_max_discards", fm.group(2)),
                        ("trigger_constructed", tr.group(1)), ("maxfloor_made_husps", mf_.group(1))):
            tot[name] = tot.get(name, 0) + int(v)
    for name, v in tot.items():
        put(f"tight_total_{name}", f"{v:,}", src)
    put("tight_all_claims_hold", "yes" if re.search(r"^all claims hold and every fault is caught$", text, flags=re.M)
        else "no", src)


# ------------------------------------------------------------------------------ static warm-up
WARMUP_EFFECT = os.path.join(mf.DATA_DIR, "static-warmup-effect")


def warmup_effect_keys(put, src="static-warmup-effect/warmup_effect_summary.csv"):
    """Each algorithm's static runtime with the warm-up over its runtime without it
    (analysis/warmup_effect.py): geometric mean, minimum and maximum over the cells, per scenario;
    and the counter values compared between the two, which must agree."""
    f = os.path.join(WARMUP_EFFECT, "warmup_effect_summary.csv")
    if not os.path.exists(f):
        print(f"[not written] warm-up keys: {f} is missing")
        return
    for r in pd.read_csv(f).itertuples():
        k = f"warmup_{r.scenario}_{r.algorithm}"
        put(f"{k}_cells", int(r.cells), src)
        put(f"{k}_warm_over_cold_geomean", f"{r.geomean_warm_over_cold:.2f}", src)
        put(f"{k}_warm_over_cold_range", f"{r.min:.2f} to {r.max:.2f}", src)
    # the smallest and largest geometric mean over the baselines (the static algorithms other than
    # the proposal), per scenario, with the algorithms at the two ends
    summ = pd.read_csv(f)
    for sc, g in summ.groupby("scenario"):
        b = g[g["algorithm"].isin([a for a in mf.STATIC_ORDER if a != mf.PROPOSED])]
        if b.empty:
            continue
        lo, hi = b.loc[b["geomean_warm_over_cold"].idxmin()], b.loc[b["geomean_warm_over_cold"].idxmax()]
        k = f"warmup_{sc}_baselines_warm_over_cold_geomean"
        put(f"{k}_range", f"{lo.geomean_warm_over_cold:.2f} to {hi.geomean_warm_over_cold:.2f}", src)
        put(f"{k}_min_algorithm", lo.algorithm, src)
        put(f"{k}_max_algorithm", hi.algorithm, src)
        put(f"{k}_baselines", len(b), src)
        # the two baselines with the item pruning of the proposal, whose clock did not change after their
        # runs without the warm-up (USpan, IncUSP-Miner+ and Pre-HUSPM were measured again afterwards)
        q = g[g["algorithm"].isin(["HUSP-ULL", "HUSP-SP"])]
        if len(q) == 2:
            put(f"warmup_{sc}_pruning_baselines_warm_over_cold_geomean_range",
                f"{q['geomean_warm_over_cold'].min():.2f} to {q['geomean_warm_over_cold'].max():.2f}", src)
    con = open(os.path.join(WARMUP_EFFECT, "console.txt"), encoding="utf-8").read()
    m = re.search(r"counter values compared: (\d+); differing: (\d+)", con)
    if m is None:
        sys.exit(f"{WARMUP_EFFECT}/console.txt: no counter comparison line")
    put("warmup_counters_compared", int(m.group(1)), "static-warmup-effect/console.txt")
    put("warmup_counters_differing", int(m.group(2)), "static-warmup-effect/console.txt")


# ------------------------------------------------------------------------------ fidelity
FIDELITY_DIR = os.path.join(mf.DATA_DIR, mf.TIMING_TREE, "FIDELITY")
FIDELITY_VARIANTS = {"Pre-HUSPM-SWUmax": "swumax", "Pre-HUSPM-TSU": "tsu"}


def fidelity():
    """The reimplemented Pre-HUSPM in the setting of its paper (Su, Sl, sequences per increment and
    the original database of the paper's Figure 2 and Table 16), from results/campaign/FIDELITY.
    Returns (summary, increments): per database and variant the increments run, rescans and the
    final cumulative time, with TSU's final time over SWUmax's; and per increment the rescan flag
    and cumulative time of both variants side by side."""
    rows, inc = [], []
    if not os.path.isdir(FIDELITY_DIR):
        return pd.DataFrame(), pd.DataFrame()
    for d in sorted(os.listdir(FIDELITY_DIR)):
        per = {}
        for arm, tag in FIDELITY_VARIANTS.items():
            f = os.path.join(FIDELITY_DIR, d, arm, "fidelity_increments.csv")
            if not os.path.exists(f):
                continue
            t = pd.read_csv(f)
            if t["increment"].duplicated().any() or list(t["increment"]) != list(range(len(t))):
                raise ValueError(f"{f}: increments are not 0..n-1 once each")
            last = t.iloc[-1]
            rescans = int(t["rescanned"].astype(str).str.lower().eq("true").sum())
            if rescans != int(last["rescans"]):
                raise ValueError(f"{f}: {rescans} rescan flags but the counter ends at {int(last['rescans'])}")
            per[tag] = t
            rows.append(dict(dataset=d, variant=tag, su=float(last["su"]), sl=float(last["sl"]),
                             od_num=int(t["od_num"].iloc[0]), per_increment=int(t["per_increment"].iloc[0]),
                             increments=int(last["increment"]), sequences_final=int(last["sequences"]),
                             rescans=rescans, final_s=float(last["cumulative_ms"]) / 1000.0,
                             husps_final=int(last["husps"]), prelarge_final=int(last["prelarge"])))
        if len(per) == 2:
            a_, b_ = per["swumax"], per["tsu"]
            if list(a_["sequences"]) != list(b_["sequences"]):
                raise ValueError(f"{d}: the two variants did not replay the same increments")
            for (_, x), (_, y) in zip(a_.iterrows(), b_.iterrows()):
                inc.append(dict(dataset=d, increment=int(x["increment"]), sequences=int(x["sequences"]),
                                swumax_rescanned=str(x["rescanned"]).lower() == "true",
                                swumax_cumulative_s=float(x["cumulative_ms"]) / 1000.0,
                                tsu_rescanned=str(y["rescanned"]).lower() == "true",
                                tsu_cumulative_s=float(y["cumulative_ms"]) / 1000.0,
                                husps_any=int(x["husps"]) > 0 or int(y["husps"]) > 0,
                                husps_equal=int(x["husps"]) == int(y["husps"])))
    summ = pd.DataFrame(rows)
    if len(summ):
        fin = summ.pivot(index="dataset", columns="variant", values="final_s")
        summ["tsu_over_swumax"] = summ["dataset"].map((fin["tsu"] / fin["swumax"]).to_dict())
    return summ, pd.DataFrame(inc)


def fidelity_keys(put, summ, inc, src="table_PreHUSPM_fidelity.csv"):
    for _, r in summ.iterrows():
        k = f"fidelity_{r['dataset']}_{r['variant']}"
        put(f"{k}_rescans", int(r["rescans"]), src)
        put(f"{k}_final_s", f"{r['final_s']:.3f}", src)
        put(f"{k}_increments", int(r["increments"]), src)
    for d, g in summ.groupby("dataset"):
        if g["tsu_over_swumax"].notna().any():
            put(f"fidelity_{d}_tsu_over_swumax", f"{g['tsu_over_swumax'].iloc[0]:.2f}", src)
    if len(inc):
        # at the paper's thresholds no pattern may reach Su: then the two variants' outputs cannot
        # differ and their agreement checks nothing, so the key gives the increments that had any
        # HUSP to compare, not an agreement count
        src_i = "table_PreHUSPM_fidelity_increments.csv"
        put("fidelity_increments_with_a_husp", f"{int(inc['husps_any'].sum())}/{len(inc)}", src_i)
        if inc["husps_any"].any():
            sub = inc[inc["husps_any"]]
            put("fidelity_husps_equal_increments", f"{int(sub['husps_equal'].sum())}/{len(sub)}", src_i)
    put("fidelity_prelarge_final_range", f"{int(summ['prelarge_final'].min())} to {int(summ['prelarge_final'].max())}", src)
    put("fidelity_databases", summ["dataset"].nunique(), src)


# ------------------------------------------------------------------------------ verification
VERIFY_DIR = os.path.join(mf.DATA_DIR, "verify-joint")
CAPTION_RUNS = []          # (key, account of the runs behind a table's means), filled as the tables are written
SC2_RUNTIME_CELLS = []     # (part, database, arm) -> n, mean, min, max of the SC2 runtime table, filled by sc2_tex
DATA_AVAILABILITY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data_availability.json")


def _record(name):
    """The directory of the current record of a check: a rerun in a later generation of the
    tree once it has finished, else the record at the top (analysis/verify_records.py)."""
    return verify_records.record_dir(name, VERIFY_DIR)


def _console(name):
    path = os.path.join(_record(name), "console.txt")
    return open(path, encoding="utf-8").read() if os.path.exists(path) else None


def _status(name):
    """From the run record that analysis/record_run.py writes when the command ends: 'missing'
    with no output, 'not finished' while the record is absent, 'exit <n>' on a non-zero exit."""
    meta = os.path.join(_record(name), "run_meta.json")
    if not os.path.isdir(_record(name)):
        return "missing"
    if not os.path.exists(meta):
        return "not finished"
    code = json.load(open(meta, encoding="utf-8")).get("exit_code")
    return "finished" if code == 0 else f"exit {code}"


def _heap_stops(console):
    """(count, detail) of the databases a DirectPathVerifier run stopped because a mine did not
    fit in the heap; (None, None) when the console does not report it."""
    m = re.search(r"^databases stopped by the heap: (\d+)(?: \[(.*)\])?$", console or "", flags=re.M)
    return (int(m.group(1)), m.group(2) or "none") if m else (None, None)


def verification():
    """The correctness checks of results/verify-joint, read from their outputs.

    Returns (summary, by_database). summary has one row per check; a check whose output is
    missing or did not finish is a row with status 'missing' or 'did not finish', never left
    out. by_database counts the operations of the two DirectPathVerifier runs per database,
    kind and path."""
    rows, per_db = [], []
    fuzz = _console("fuzz")
    if _status("fuzz") != "finished":
        rows.append(dict(check="random streams (MixedBudgetFuzz)", status=_status("fuzz")))
    else:
        for rule in ("joint", "iaumax"):
            lines = [l for l in fuzz.splitlines() if l.startswith(f"rule={rule} ")]
            num = lambda pat: sum(int(re.search(pat, l).group(1)) for l in lines)
            rows.append(dict(check=f"random streams (MixedBudgetFuzz), rule {rule}", status=_status("fuzz"),
                             runs=len(lines), operations=num(r"ops=(\d+)"),
                             direct_delete=num(r"direct-update=\{delete=(\d+)"),
                             direct_insert=num(r"direct-update=\{[^}]*insert=(\d+)"),
                             direct_modify=num(r"direct-update=\{[^}]*modify=(\d+)"),
                             mismatches=num(r"mismatching-ops=(\d+)")))
        probes = [l for l in fuzz.splitlines() if "total mismatching patterns over" in l]
        for rule, l in zip(("joint", "iaumax"), probes):
            m = re.search(r"over (\d+) checks = (\d+)", l)
            rows.append(dict(check=f"hand-built cases (MixedBudgetProbe), rule {rule}", status=_status("fuzz"),
                             operations=int(m.group(1)), mismatches=int(m.group(2))))
    acc = _console("acceptance")
    m = re.search(r"acceptance: (\d+) passed, (\d+) failed", acc or "")
    rows.append(dict(check="rescan rule acceptance (RescanRuleAcceptanceTest)",
                     status=_status("acceptance") if m else "missing",
                     operations=int(m.group(1)) + int(m.group(2)) if m else None,
                     mismatches=int(m.group(2)) if m else None))
    # The later runs of the same checks, found by their directory names: the acceptance test
    # (its latest version has the most cases), the random streams of the new rules and of the
    # floor selection, and the pattern checks of the runner (-Dverify.husps=true).
    # A check still running has no run_meta.json yet (analysis/record_run.py writes it at the end):
    # it is left out, so no key is read from a partial output.
    later = verify_records.names(VERIFY_DIR)
    for name in [n for n in later if n.endswith("-acceptance")]:
        m = re.search(r"acceptance: (\d+) passed, (\d+) failed", _console(name) or "")
        rows.append(dict(check=f"rescan rule acceptance, {name}", status=_status(name) if m else "missing",
                         operations=int(m.group(1)) + int(m.group(2)) if m else None,
                         mismatches=int(m.group(2)) if m else None,
                         runs=len(re.findall(r"^T\d+ ", _console(name) or "", flags=re.M)) if m else None))
    for name in [n for n in later if n.endswith("-fuzz")]:
        out = _console(name) or ""
        every = [l for l in out.splitlines() if l.startswith("rule=")]
        for rule in sorted({re.match(r"rule=(\S+)", l).group(1) for l in every}):
            lines = [l for l in every if l.startswith(f"rule={rule} ")]
            num = lambda pat: sum(int(re.search(pat, l).group(1)) for l in lines if re.search(pat, l))
            rows.append(dict(check=f"random streams (MixedBudgetFuzz), {name}, rule {rule}", status=_status(name),
                             runs=len(lines), operations=num(r"ops=(\d+)"),
                             direct_delete=num(r"direct-update=\{delete=(\d+)"),
                             direct_insert=num(r"direct-update=\{[^}]*insert=(\d+)"),
                             direct_modify=num(r"direct-update=\{[^}]*modify=(\d+)"),
                             mismatches=num(r"mismatching-ops=(\d+)")))
        inv = re.findall(r"bound invariant B\(X\) >= u\(X\): (\d+) tracked patterns checked, (\d+) operations", out)
        if inv:
            rows.append(dict(check=f"bound invariant B(X) >= u(X), {name}", status=_status(name), runs=len(inv),
                             operations=sum(int(a) for a, _ in inv), mismatches=sum(int(b) for _, b in inv)))
    for name in [n for n in later if n.startswith("husps-")]:
        found = re.findall(r"HUSP check: (\d+) comparisons with the proposal, (\d+) mismatching, (\d+) without",
                           _console(name) or "")
        # a row without a reference (the reference arm stopped before that operation) is not a
        # mismatch: it is counted on its own, and a record whose README says why it is kept names it
        readme = os.path.join(_record(name), "README.md")
        note = ""
        if os.path.exists(readme):
            first = open(readme, encoding="utf-8").readline().strip().lstrip("# ").strip()
            note = f"{first} ({os.path.relpath(readme, mf.REPO_DIR).replace(os.sep, '/')})"
        rows.append(dict(check=f"patterns against the proposal after every operation, {name}",
                         status=_status(name) if found else "missing", runs=len(found),
                         operations=sum(int(a) for a, _, _ in found),
                         mismatches=sum(int(b) for _, b, _ in found),
                         without_reference=sum(int(c) for _, _, c in found), note=note))
    # Streams through an empty database (verify.EmptyDatabaseCheck): the counterexample of a rescan of
    # an empty database followed by two insertions, then random streams that delete every sequence
    out = _console("empty-database")
    if out is not None:
        cx = re.findall(r"^counterexample config=\S+ rescans=\d+ (\w+)", out, flags=re.M)
        rs = re.findall(r"^random config=\S+ .*?ops=(\d+) emptied=(\d+) inserts-with-reference-0=(\d+) mismatching-ops=(\d+)",
                        out, flags=re.M)
        rows.append(dict(check="streams through an empty database (EmptyDatabaseCheck)",
                         status=_status("empty-database") if cx and rs else "missing", runs=len(rs),
                         operations=sum(int(a) for a, _, _, _ in rs),
                         mismatches=sum(int(d) for _, _, _, d in rs) + sum(x != "match" for x in cx)))
    # Irrelevant item pruning against exhaustive enumeration, and with the pruning on and off.
    out = _console("ips-random")
    if _status("ips-random") != "finished":
        rows.append(dict(check="item pruning against exhaustive enumeration (ItemRemovalCheck random)",
                         status=_status("ips-random")))
    else:
        m = re.search(r"trials=(\d+).*databases-with->=1-pattern=(\d+)", out)
        bad = sum(int(x) for x in re.findall(r"^  (?:once|fixpoint)\s+mismatching-databases=(\d+)", out, flags=re.M))
        nodes = re.search(r"^  once .*dbs-with-node-removal=(\d+)", out, flags=re.M)
        rows.append(dict(check="item pruning against exhaustive enumeration (ItemRemovalCheck random)",
                         status="finished", runs=int(m.group(1)), operations=int(m.group(2)),
                         with_target=int(nodes.group(1)) if nodes else None, mismatches=bad))
    # The static baselines, as measured, against exhaustive enumeration on the same small databases
    # (verify.BaselineExhaustiveCheck), as generated and with every utility 0 set to 1.
    for rec, tag in (("baseline-exhaustive", ""), ("baseline-exhaustive-zero-to-one", ", utilities 0 set to 1")):
        name = f"static baselines against exhaustive enumeration (BaselineExhaustiveCheck{tag})"
        out = _console(rec)
        if _status(rec) != "finished" or out is None:
            rows.append(dict(check=name, status=_status(rec)))
            continue
        m = re.search(r"comparisons=(\d+) .*databases-with->=1-pattern=(\d+)", out)
        bad = sum(int(x) for x in re.findall(r"^  \S+\s+measured\s+mismatching-comparisons=(\d+)", out, flags=re.M))
        if len(re.findall(r"^  \S+\s+measured\s", out, flags=re.M)) != 3:
            raise ValueError(f"{rec}: expected the three measured baselines in the console")
        rows.append(dict(check=name, status="finished", runs=int(m.group(1)), operations=int(m.group(2)), mismatches=bad))
    out = _console("ips-real")
    if _status("ips-real") != "finished":
        rows.append(dict(check="item pruning on and off on real databases (ItemRemovalCheck real)",
                         status=_status("ips-real")))
    else:
        for scope in ("init", "whole"):
            blocks = re.findall(r"^real (\S+) scope=" + scope + r" .*?\nRESULT ([^\n]*)", out, flags=re.M | re.S)
            rows.append(dict(check=f"item pruning on and off on real databases, {scope} (ItemRemovalCheck real)",
                             status="finished", runs=len(blocks),
                             operations=sum(1 for _, r in blocks if r.startswith("every mode returns")),
                             mismatches=sum(1 for _, r in blocks if not r.startswith("every mode returns"))))
    # Pre-HUSPM's tracking on the proposal's miner against the reimplemented Pre-HUSPM's buffer
    # (verify.PreHuspmTrackingCheck): patterns, utilities and bounds compared.
    out = _console("prehuspm-tracking-equivalence")
    label = "Pre-HUSPM's tracking against Pre-HUSPM's buffer (PreHuspmTrackingCheck)"
    if _status("prehuspm-tracking-equivalence") != "finished":
        rows.append(dict(check=label, status=_status("prehuspm-tracking-equivalence")))
    else:
        m = re.search(r"(\d+) patterns after the initial mines and (\d+) over the increments compared, (\d+) differing", out)
        rows.append(dict(check=label, status="finished", patterns_initial=int(m.group(1)),
                         patterns_increments=int(m.group(2)), mismatches=int(m.group(3))))
    # The running example of the manuscript (verify.RunningExampleCheck): the values it states.
    # Example 2 under the method's rule (the break-even rule by explored nodes) from d89e30a8 on;
    # results/verify-joint/running-example keeps the earlier check, with Example 2 under w = 1.
    rex = "running-example-break-even-nodes"
    out = _console(rex)
    if _status(rex) != "finished":
        rows.append(dict(check="running example of the manuscript (RunningExampleCheck)", status=_status(rex)))
    else:
        m = re.search(r"^Running example: (\d+) values compared, (\d+) mismatching$", out, flags=re.M)
        rows.append(dict(check="running example of the manuscript (RunningExampleCheck)", status="finished",
                         operations=int(m.group(1)), mismatches=int(m.group(2))))
    for name, label in (("fault-injection", "fault injection, random streams and hand-built cases"),
                        ("fault-injection-real", "fault injection, adversarial runs on real databases"),
                        ("fault-injection-ips", "fault injection into the item pruning"),
                        ("fault-injection-floor-selection", "fault injection into the rescan floor selection")):
        out = _console(name)
        if _status(name) != "finished":
            rows.append(dict(check=label, status=_status(name)))
            continue
        faults = re.findall(r"^  caught: (True|False)", out, flags=re.M)
        rows.append(dict(check=label, status=_status(name),
                         operations=len(faults), caught=sum(f == "True" for f in faults)))
    # Every DirectPathVerifier run, found by its output file rather than by name.
    runs = [n for n in later if os.path.exists(os.path.join(_record(n), "verification.csv"))]
    for name in runs or ["random", "adversarial"]:
        path = os.path.join(_record(name), "verification.csv")
        out = _console(name)
        if not os.path.exists(path):
            rows.append(dict(check=f"direct path on real databases, {name} operations", status="missing"))
            continue
        v = pd.read_csv(path)
        finished = _status(name) == "finished" and out is not None and "mismatching operations:" in out
        for d, g in v.groupby("dataset", sort=False):
            r = dict(check=name, dataset=d, operations=len(g),
                     with_target=int(g["target"].fillna("").astype(str).str.len().gt(0).sum()),
                     mismatches=int((g["clean"].astype(str).str.lower() != "true").sum()))
            for op in ("insert", "delete", "modify"):
                for path_kind in ("direct", "rescan"):
                    r[f"{op}_{path_kind}"] = int(((g["op_type"] == op) & (g["path"] == path_kind)).sum())
            if "floor_after" in g.columns:
                r["rescans_at_uut"] = int(((g["floor_after"] >= 1 - 1e-12) & (g["path"] == "rescan")).sum())
                r["rescans_back_to_low"] = int(((g["floor_before"] >= 1 - 1e-12) & (g["floor_after"] < 1 - 1e-12)
                                                & (g["path"] == "rescan")).sum())
            per_db.append(r)
        rows.append(dict(check=f"direct path on real databases, {name} operations",
                         status="finished" if finished else _status(name),
                         runs=v["dataset"].nunique(), operations=len(v),
                         with_target=int(v["target"].fillna("").astype(str).str.len().gt(0).sum()),
                         direct_delete=int(((v["op_type"] == "delete") & (v["path"] == "direct")).sum()),
                         direct_insert=int(((v["op_type"] == "insert") & (v["path"] == "direct")).sum()),
                         direct_modify=int(((v["op_type"] == "modify") & (v["path"] == "direct")).sum()),
                         mismatches=int((v["clean"].astype(str).str.lower() != "true").sum()),
                         # runs that record the floor in force (the rescan floor selection): the
                         # rescans mined at UUT; absent from runs written before the column existed
                         rescans_at_uut=int(((v["floor_after"] >= 1 - 1e-12) & (v["path"] == "rescan")).sum())
                         if "floor_after" in v.columns else None,
                         # rescans that leave UUT for the low floor again
                         rescans_back_to_low=int(((v["floor_before"] >= 1 - 1e-12) & (v["floor_after"] < 1 - 1e-12)
                                                  & (v["path"] == "rescan")).sum())
                         if "floor_after" in v.columns else None,
                         # direct updates that arrive while the floor in force is UUT (budget 0)
                         direct_at_uut=int(((v["floor_before"] >= 1 - 1e-12) & (v["path"] == "direct")).sum())
                         if "floor_before" in v.columns else None,
                         # databases whose mines outgrew the heap: their rows stop at that operation
                         # (the line is absent from runs written before the verifier reported it)
                         stopped_by_heap=_heap_stops(out)[0]))
    summary = pd.DataFrame(rows)
    for col in summary.columns.drop(["check", "status", "note"], errors="ignore"):
        summary[col] = summary[col].astype("Int64")
    by_db = pd.DataFrame(per_db)
    for col in ("rescans_at_uut", "rescans_back_to_low"):
        if col in by_db.columns:
            by_db[col] = by_db[col].astype("Int64")
    return summary, by_db


SESSION_DRIFT = os.path.join("results-invariant", "session-drift", "2026-11-06")


def measurement_check_keys(put):
    """Two checks of the measurement itself.

    The remining controls against the arms they supersede (analysis/check_rival_rebuild.py), run
    here over the trees as they are: pairs of runs and rows compared; written only without a
    problem. And how far one arm moves between two days (analysis/session_drift.py), from its
    record: the campaign overwrites a cell when it is measured again, so the pairs of days of
    that record are no longer all in the tree."""
    import pathlib
    import check_rival_rebuild as crr
    pairs, rows, failures, alone, _ = crr.compare_all(pathlib.Path(mf.DATA_DIR))
    src = "analysis/check_rival_rebuild.py"
    put("check_rival_rebuild_problems", len(failures) + len(alone), src)
    if pairs and not failures and not alone:
        put("check_rival_rebuild_pairs", pairs, src)
        put("check_rival_rebuild_rows", rows, src)
    else:
        print(f"[not written] check_rival_rebuild_pairs, _rows: {pairs} pairs, {len(failures)} problems, "
              f"{len(alone)} rebuild arms with nothing to compare with")
    root = os.path.join(mf.REPO_DIR, SESSION_DRIFT)
    con, meta = os.path.join(root, "console.txt"), os.path.join(root, "run_meta.json")
    if not (os.path.exists(con) and os.path.exists(meta)) or json.load(open(meta, encoding="utf-8")).get("exit_code") != 0:
        print(f"[not written] session_drift_*: no finished record in {SESSION_DRIFT}")
        return
    src = SESSION_DRIFT.replace(os.sep, "/") + "/console.txt"
    text = open(con, encoding="utf-8").read()
    per_db = {d: (int(n), float(x)) for d, n, x in re.findall(r"^  (\S+)\s+arms\s+(\d+) max deviation ([\d.]+)$", text, flags=re.M)}
    m = re.search(r"^comparable arms: (\d+)", text, flags=re.M)
    if not per_db or not m or sum(n for n, _ in per_db.values()) != int(m.group(1)):
        raise SystemExit(f"{src}: the per-database lines do not add up to the comparable arms")
    put("session_drift_comparable_arms", int(m.group(1)), src)
    for d, (n, x) in sorted(per_db.items()):
        put(f"session_drift_{d}_arms", n, src)
        # the record prints |later/earlier - 1| to three decimals; the factor is one more than that
        put(f"session_drift_{d}_max", f"{1 + x:.3f}", src)
    # the factor the analyses use for a database that drifts (check_rival_rebuild.UNSTABLE, and the copy
    # in affected_runs.py, which runs without the other modules) is this record's
    import affected_runs
    for name, table in (("check_rival_rebuild.UNSTABLE", crr.UNSTABLE), ("affected_runs.SESSION_DRIFT", affected_runs.SESSION_DRIFT)):
        for d, f in table.items():
            if d not in per_db or abs(1 + per_db[d][1] - f) > 5e-4:
                raise SystemExit(f"{name}[{d}] = {f}, but {src} gives {per_db.get(d)}")
    if set(crr.UNSTABLE) != set(affected_runs.SESSION_DRIFT):
        raise SystemExit("check_rival_rebuild.UNSTABLE and affected_runs.SESSION_DRIFT name different databases")
    others = {d: v for d, v in per_db.items() if d not in crr.UNSTABLE}
    worst = max(others, key=lambda d: others[d][1])
    put("session_drift_others_max_pct", f"{100 * others[worst][1]:.1f}", src)
    put("session_drift_others_max_database", worst, src)
    put("session_drift_others_arms", sum(n for n, _ in others.values()), src)


# The floor selection records the cycle of the initial mine from this commit on: a pattern check of
# the method made before it checked another rule. No other arm of the long streams changed with it.
RULE_CHANGE = "d6197a7ed"
# The arms of the long streams whose pattern sets are compared with the reference arm. The two
# rebuild arms are covered by analysis/check_rival_rebuild.py, counter by counter against these.
LONG_CHECKED_ARMS = (P, P + "-w5", "Remine-from-scratch", "Remine-own-UUT", P + "-index-rebuild")
# Of these, the arms that select the floor by the break-even rule: their check must follow RULE_CHANGE.
LONG_RULE_ARMS = (P, P + "-index-rebuild")


def _contains(commit, ancestor):
    """True when `ancestor` is an ancestor of `commit` in this repository; False when it is not,
    or when the repository does not hold `commit` (a record older than the present history)."""
    import subprocess
    if subprocess.run(["git", "cat-file", "-e", f"{commit}^{{commit}}"], cwd=mf.REPO_DIR, capture_output=True).returncode:
        return False
    return subprocess.run(["git", "merge-base", "--is-ancestor", ancestor, commit], cwd=mf.REPO_DIR,
                          capture_output=True).returncode == 0


def long_pattern_checks(put, skip=(), rule_change=RULE_CHANGE):
    """The pattern checks of the long streams as one total. For every measured (scenario, database)
    and every arm of LONG_CHECKED_ARMS measured there, the comparisons of the newest finished record
    that holds that arm, after every operation, against the reference arm. The keys are written only
    when no stream lacks an arm and every record read for the method contains `rule_change`; what is
    missing is printed and written as the status otherwise. `skip` leaves records out (self-test)."""
    import long_streams
    src = "table_verification_records.csv"
    root = os.path.join(mf.DATA_DIR, mf.TIMING_TREE)
    measured = {}
    for sc in long_streams.SCENARIOS:
        for d in sorted(os.listdir(os.path.join(root, sc))) if os.path.isdir(os.path.join(root, sc)) else []:
            arms = {a for a in LONG_CHECKED_ARMS if os.path.exists(os.path.join(root, sc, d, a, "DONE"))}
            if arms:
                measured[(sc, d)] = arms
    frames = []
    for name in [n for n in verify_records.names(VERIFY_DIR) if n.startswith("husps-long-") and n not in skip]:
        f = os.path.join(_record(name), "verify_husps.csv")
        if _status(name) != "finished" or not os.path.exists(f):
            continue            # a record that stopped gives nothing; a stream it leaves uncovered is reported below
        meta = json.load(open(os.path.join(_record(name), "run_meta.json"), encoding="utf-8"))
        frames.append(pd.read_csv(f).assign(record=name, ended=str(meta.get("end", "")), commit=str(meta.get("git_commit", ""))))
    if not measured or not frames:
        put("verify_long_all_status", "no long stream measured" if not measured else "no finished record", src)
        print("[not written] verify_long_all_*: " + ("no long stream measured" if not measured else "no finished record"))
        return
    rows = pd.concat(frames)
    rows["arm"] = [verify_arm(sc, a) for sc, a in zip(rows["scenario"], rows["arm"])]
    ref = rows[rows["status"] == "reference"]
    cmp_rows = rows[(rows["status"] != "reference") & rows["arm"].isin(LONG_CHECKED_ARMS)]
    cmp_rows = cmp_rows[[k in measured for k in zip(cmp_rows["scenario"], cmp_rows["dataset"])]]
    newest = cmp_rows.groupby(["scenario", "dataset", "arm"])["ended"].transform("max")
    cmp_rows = cmp_rows[cmp_rows["ended"] == newest]
    have = {k: set(g["arm"]) for k, g in cmp_rows.groupby(["scenario", "dataset"])}
    problems = [f"{sc} {d}: no pattern check of {', '.join(sorted(arms - have.get((sc, d), set())))}"
                for (sc, d), arms in sorted(measured.items()) if arms - have.get((sc, d), set())]
    after = {c: _contains(c, rule_change) for c in set(cmp_rows["commit"])}      # one git call per commit
    old = cmp_rows[cmp_rows["arm"].isin(LONG_RULE_ARMS) & ~cmp_rows["commit"].map(after)]
    problems += [f"{sc} {d}: the check of {arm} ({rec}) predates the rule change {rule_change}"
                 for (sc, d, arm, rec), _ in old.groupby(["scenario", "dataset", "arm", "record"])]
    if problems:
        print(f"[not written] verify_long_all_*: {len(problems)} gaps: " + "; ".join(problems))
        put("verify_long_all_status", f"incomplete: {len(problems)} gaps: " + "; ".join(problems), src)
        return
    put("verify_long_all_status", "finished", src)
    put("verify_long_all_streams", f"{len(have)} of {len(measured)}", src)
    put("verify_long_all_comparisons", len(cmp_rows), src)
    put("verify_long_all_mismatches", int((cmp_rows["status"] != "match").sum()), src)
    put("verify_long_all_reference_arm", "; ".join(sorted(set(ref["arm"]))), src)
    put("verify_long_all_arms", "; ".join(a for a in LONG_CHECKED_ARMS if a in set(cmp_rows["arm"])), src)
    put("verify_long_all_records", "; ".join(sorted(set(cmp_rows["record"]))), src)
    for a, g in cmp_rows.groupby("arm"):
        put(f"verify_long_all_{a}_comparisons", len(g), src)
        put(f"verify_long_all_{a}_mismatches", int((g["status"] != "match").sum()), src)
        put(f"verify_long_all_{a}_records", "; ".join(sorted(set(g["record"]))), src)


def verify_arm(sc, arm):
    """The present name of an arm written in a correctness record. The records keep the names of the
    code that ran: up to 88f3017c the method was Adaptive-FloorSelect, the window rule at w = 5
    (FLOOR_WINDOW of AutomatedExperimentRunner at that time), which is now Pre-HUSPM-Joint-w5, not
    the present method; rename_arms.py maps the campaign trees, whose arms were renamed later."""
    if sc in rename_arms.INCREMENTAL and arm == "Adaptive-FloorSelect":
        return P + "-w5"
    return rename_arms.new_name(sc, arm) or arm


# ------------------------------------------------------------------------------ agreement
def agreement():
    """Rows (per database and threshold, or per increment) where every finished arm reports
    the same HUSP count."""
    rows = []
    for sc, key in (("SC1", ["dataset", "op_type"]), ("SC3", ["dataset", "op_type"]),
                    ("SC5", ["dataset", "op_type", "iteration"])):
        df = mf.load_scenario(sc)
        if df is None:
            continue
        fin = df[df["finished"]]
        if sc == "SC5":
            fin = fin[mf.is_inc(fin)]
        groups = fin.groupby(key)["total_patterns_found"]
        multi = groups.size() >= 2
        same = groups.nunique() == 1
        rows.append(dict(scenario=sc, comparisons=int(multi.sum()), disagreeing=int((multi & ~same).sum())))
    return pd.DataFrame(rows)


def mixed_agreement(arms=(P, "Remine-from-scratch")):
    """The mixed scenarios: operations (database, seed, operation; the initial mine left out)
    after which the given arms, in every run that finished, report the same HUSP count."""
    rows = []
    for sc in ("SC6", "SC6D", "SC6B"):
        df = mf.load_scenario(sc, replicates=True)
        if df is None:
            continue
        fin = df[df["finished"] & df["algorithm"].isin(arms) & ~df["op_type"].astype(str).str.endswith("_INIT")]
        g = fin.groupby(["dataset", "seed", "iteration"])
        both = g["algorithm"].nunique() == len(arms)
        same = g["total_patterns_found"].nunique() == 1
        rows.append(dict(scenario=sc, arms=" and ".join(arms), databases=int(fin["dataset"].nunique()),
                         comparisons=int(both.sum()), disagreeing=int((both & ~same).sum()),
                         operations_without_both_arms=int((~both).sum())))
    return pd.DataFrame(rows)


# ------------------------------------------------------------------------------ noise
def noise():
    """How much a measurement moves between runs: runtime over the three SC1 runs (relative
    standard deviation per configuration), and the live set between the memory run and its
    replicate (relative difference per cell, SC1 at every threshold, SC2 after the last
    increment). Cells reading below 1 MB are left out."""
    rows = []
    rep = mf.load_scenario("SC1", replicates=True)
    if rep is not None:
        rep = mf.parse_su(rep)
        for (d, su, a), g in rep[rep["finished"]].groupby(["dataset", "su", "algorithm"]):
            t = mf.ms_to_s(g["runtime_ms"])
            if len(t) >= 2 and t.mean() > 0:
                rows.append(dict(measure="SC1 runtime", dataset=d, threshold=su, algorithm=a, runs=len(t),
                                 mean=float(t.mean()), relative_spread=float(np.std(t, ddof=1) / t.mean())))
    for sc, col in (("SC1", "mem_live_mb"), ("SC2", "mem_retained_mb")):
        main = mf.load_scenario(sc, tree=mf.memory_tree(sc))
        reps = []
        for rd in mf.memory_replicate_dirs(sc):
            r = mf.load_scenario(sc, tree=os.path.relpath(os.path.join(rd), mf.DATA_DIR))
            if r is not None:
                reps.append(r)
        if main is None or not reps:
            continue
        for r in reps:
            key = ["dataset", "algorithm", "op_type", "iteration"]
            a_ = main[main["finished"]]
            b_ = r[r["finished"]]
            if sc == "SC2":
                a_ = a_.sort_values("iteration").groupby(["dataset", "algorithm"]).tail(1)
                b_ = b_.sort_values("iteration").groupby(["dataset", "algorithm"]).tail(1)
            m = a_.merge(b_, on=key, suffixes=("_a", "_b"))
            for _, x in m.iterrows():
                va, vb = float(x[f"{col}_a"]), float(x[f"{col}_b"])
                if va >= 1 and vb >= 1:
                    rows.append(dict(measure=f"{sc} live set" if sc == "SC1" else "SC2 state after last increment",
                                     dataset=x["dataset"],
                                     threshold=float(str(x["op_type"]).split("=")[1]) if sc == "SC1" else np.nan,
                                     algorithm=x["algorithm"], runs=2,
                                     mean=(va + vb) / 2, relative_spread=abs(va - vb) / ((va + vb) / 2)))
    return pd.DataFrame(rows)


# ------------------------------------------------------------------------------ paper
def sc2_stats(totals, reps=None):
    """(database, arm) -> n, mean and standard deviation of the SC2 runtime summed over the
    increments: the mean of the replicates where at least two finished without a failure,
    else the one run; None for an arm that did not finish all increments."""
    R = {} if reps is None else {(r["dataset"], r["algorithm"]): r for _, r in reps.iterrows()
                                 if int(r["n"]) >= 2 and int(r["n_failed"]) == 0}
    out = {}
    for _, r in totals.iterrows():
        k = (r["dataset"], r["algorithm"])
        if r["increments_done"] != r["increments"]:
            out[k] = None
        elif k in R:
            q = R[k]
            out[k] = dict(n=int(q["n"]), mean=float(q["total_s_mean"]), std=float(q["total_s_std"]),
                          min=float(q["total_s_min"]), max=float(q["total_s_max"]))
        else:
            v = float(r["runtime_s"])
            out[k] = dict(n=1, mean=v, std=np.nan, min=v, max=v)
    return out


def sc2_speedups(put, totals, reps=None):
    """How many streams the proposal is the fastest arm on, and each baseline's time over the
    proposal's per database, from the values the SC2 table prints (means where three runs exist)."""
    S = sc2_stats(totals, reps)
    dbs = sorted({d for d, _ in S})
    fastest = [d for d in dbs if S.get((d, P)) and all(
        S[(d, a)] is None or S[(d, a)]["mean"] > S[(d, P)]["mean"] for a in SC2_COMPETITORS if a != P and (d, a) in S)]
    put("SC2_proposal_fastest", f"{len(fastest)}/{len(dbs)}", "table_SC2_totals.csv")
    # fastest with every run of the proposal faster than every run of each rival (a rival
    # measured once is a one-point range); a rival whose runs overlap the proposal's makes the
    # stream a tie, not a win
    sep_wins = [d for d in fastest if all(
        S[(d, a)] is None or S[(d, P)]["max"] < S[(d, a)]["min"]
        for a in SC2_COMPETITORS if a != P and (d, a) in S)]
    put("SC2_proposal_fastest_separated", f"{len(sep_wins)}/{len(dbs)}", "table_SC2_totals.csv")
    put("SC2_proposal_not_fastest", "; ".join(d for d in dbs if d not in fastest) or "none", "table_SC2_totals.csv")
    for a in SC2_COMPETITORS:
        if a == P:
            continue
        r = {d: S[(d, a)]["mean"] / S[(d, P)]["mean"] for d in dbs
             if S.get((d, a)) and S.get((d, P))}
        if not r:
            continue
        for d, v in r.items():
            put(f"SC2_{a}_over_proposal_{d}", f"{v:.2f}", "table_SC2_totals.csv")
        lo, hi = min(r, key=r.get), max(r, key=r.get)
        put(f"SC2_{a}_over_proposal_min", f"{r[lo]:.2f} ({lo})", "table_SC2_totals.csv")
        put(f"SC2_{a}_over_proposal_max", f"{r[hi]:.2f} ({hi})", "table_SC2_totals.csv")
        put(f"SC2_{a}_over_proposal_databases", len(r), "table_SC2_totals.csv")
    second = {d: min((S[(d, b)]["mean"] for b in SC2_COMPETITORS if b != P and S.get((d, b))), default=None)
              for d in dbs}
    # per database: the runner-up, its time over the proposal's, the runs behind both, and
    # whether every run of the proposal is faster than every run of the runner-up
    for d in dbs:
        if not S.get((d, P)):
            continue
        rivals = {b: S[(d, b)] for b in SC2_COMPETITORS if b != P and S.get((d, b))}
        if not rivals:
            continue
        b = min(rivals, key=lambda x: rivals[x]["mean"])
        if S[(d, P)]["n"] < 2 or rivals[b]["n"] < 2:
            sep = "not comparable, a side has one run"
        elif S[(d, P)]["max"] < rivals[b]["min"]:
            sep = "separated"
        elif rivals[b]["max"] < S[(d, P)]["min"]:
            # every run of the rival is faster than every run of the proposal
            sep = "separated, the rival faster"
        else:
            sep = "overlapping"
        put(f"SC2_runner_up_{d}", f"{rivals[b]['mean'] / S[(d, P)]['mean']:.2f} ({b}; runs {S[(d, P)]['n']} "
            f"and {rivals[b]['n']}; {sep})", "table_SC2_totals.csv")
    rr = {d: second[d] / S[(d, P)]["mean"] for d in dbs if second.get(d) and S.get((d, P))}
    lo, hi = min(rr, key=rr.get), max(rr, key=rr.get)
    put("SC2_runner_up_over_proposal_min", f"{rr[lo]:.2f} ({lo})", "table_SC2_totals.csv")
    put("SC2_runner_up_over_proposal_max", f"{rr[hi]:.2f} ({hi})", "table_SC2_totals.csv")


def sc2_floor_selection(totals, reps=None):
    """Per database: the proposal and the proposal with the floor selection (time, runs, rescans,
    rescans mined at UUT), the selection's time over the proposal's, the fastest competitor and the
    selection's time over it, and whether every run of one side is beyond every run of the other."""
    S = sc2_stats(totals, reps)
    df = mf.load_scenario("SC2")
    rows = []
    for d in [x for x in mf.ALL_DATASETS if (x, FIXED) in S]:
        # p: the proposal at the fixed floor; f: the method, with the floor selection
        p, f = S.get((d, FIXED)), S.get((d, P))
        if not p or not f:
            continue
        g = df[(df["dataset"] == d) & (df["algorithm"] == P) & mf.is_inc(df)].sort_values("iteration")
        last = g.iloc[-1]
        rivals = {b: S[(d, b)] for b in SC2_COMPETITORS if b not in (P, FIXED) and S.get((d, b))}
        best = min(rivals, key=lambda b: rivals[b]["mean"]) if rivals else None
        def side(x, y):
            if x["max"] < y["min"]:
                return "separated, faster"
            if y["max"] < x["min"]:
                return "separated, slower"
            return "overlapping"
        rows.append(dict(dataset=d, fixed_floor_s=p["mean"], fixed_floor_runs=p["n"], selection_s=f["mean"],
                         selection_s_std=f["std"], selection_runs=f["n"],
                         rescans=int(last["rescan_count"]), rescans_at_uut=int(last["rescans_at_uut"]),
                         selection_over_fixed_floor=f["mean"] / p["mean"], vs_fixed_floor=side(f, p),
                         best_competitor=best, best_competitor_s=rivals[best]["mean"] if best else np.nan,
                         selection_over_best=f["mean"] / rivals[best]["mean"] if best else np.nan,
                         vs_best=side(f, rivals[best]) if best else ""))
    return pd.DataFrame(rows)


def sc2_floor_selection_keys(put, fs):
    src = "table_SC2_floor_selection.csv"
    for r in fs.itertuples():
        put(f"SC2_FloorSelect_{r.dataset}_time", f"{r.selection_s:.2f}", src)
        put(f"SC2_FloorSelect_{r.dataset}_over_fixed_floor", f"{r.selection_over_fixed_floor:.2f} ({r.vs_fixed_floor})", src)
        put(f"SC2_FloorSelect_{r.dataset}_rescans", f"{r.rescans} ({r.rescans_at_uut} at UUT)", src)
        put(f"SC2_FloorSelect_{r.dataset}_over_best_competitor",
            f"{r.selection_over_best:.2f} ({r.best_competitor}; {r.vs_best})", src)
    if len(fs):
        put("SC2_FloorSelect_fastest_separated",
            f"{int((fs['vs_best'] == 'separated, faster').sum())}/{len(fs)}", src)
        put("SC2_FloorSelect_not_slower_than_best",
            f"{int((fs['vs_best'] != 'separated, slower').sum())}/{len(fs)}", src)


def sc2_isolation(totals, reps=None):
    """SC2 with one component of the proposal changed at a time, beside the proposal and
    Pre-HUSPM: per database and arm, the time over the 100 increments (the mean of the runs
    where there are several, as in the SC2 table), its runs, the rescans, the tracked set after
    the last increment (HUSPs plus pre-large patterns), and the time split into the increments
    that rescanned and those that took the direct update (means of the runs per increment,
    load_mean; which increments rescanned is read from the counters of the main run)."""
    S = sc2_stats(totals, reps)
    # the components are isolated at the fixed floor r_l, where the isolation arms run; the method
    # (with the floor selection) is listed beside them
    arms = [FIXED] + ISOLATION_ARMS + ["Pre-HUSPM-SWUmax", "Pre-HUSPM-TSU", P]
    df = mf.load_mean("SC2")
    if df is None:
        return pd.DataFrame()
    inc = df[mf.is_inc(df)]
    rows = []
    for d in [x for x in mf.ALL_DATASETS if x in set(inc["dataset"])]:
        for a in arms:
            g = inc[(inc["dataset"] == d) & (inc["algorithm"] == a)].sort_values("iteration")
            if g.empty or (d, a) not in S:
                continue
            st = S[(d, a)]
            rc = g["rescan_count"].astype(float)
            rescanned = rc.diff().fillna(rc) > 0
            t = mf.ms_to_s(g["runtime_ms"])
            last = g.iloc[-1]
            tracked = g["total_patterns_found"].astype(float) + g["prelarge_count"].astype(float)
            last_tracked = float(last["total_patterns_found"] + last["prelarge_count"])
            if a in PREHUSPM_BASELINES:
                # Pre-HUSPM tracks its buffer (LSWU and PSWU); prelarge_count is the PSWU part alone
                # and total_patterns_found the HUSPs, so their sum misses the LSWU patterns that are
                # not HUSPs. The buffer is known after a mine (explored_nodes) and only shrinks on a
                # direct update, so its largest size is the largest after a rescan; after a direct
                # update its size is not recorded.
                tracked = g["explored_nodes"].astype(float).where(rescanned)
                last_tracked = float(last["explored_nodes"]) if bool(rescanned.iloc[-1]) else np.nan
            rows.append(dict(dataset=d, algorithm=a, runs=st["n"] if st else np.nan,
                             time_s=st["mean"] if st else np.nan, time_s_std=st["std"] if st else np.nan,
                             finished=st is not None, rescans=int(rescanned.sum()),
                             rescan_time_s=float(t[rescanned].sum()), direct_time_s=float(t[~rescanned].sum()),
                             tracked_after_last=last_tracked if st else np.nan,
                             tracked_max=int(tracked.max()) if st and tracked.notna().any() else np.nan,
                             # the tracked set over the increments that took the direct update, where
                             # the discard floor acts
                             tracked_direct_mean=float(tracked[~rescanned].mean()) if st and (~rescanned).any()
                             else np.nan, direct_increments=int((~rescanned).sum()),
                             # explored nodes summed over the increments that rescanned
                             rescan_nodes=int(g.loc[rescanned, "explored_nodes"].astype(float).sum())))
    return pd.DataFrame(rows)


def sc2_isolation_keys(put, iso):
    src = "table_SC2_rule_isolation.csv"
    for r in iso.itertuples():
        if not r.finished:
            continue
        put(f"SC2_isolation_{r.algorithm}_{r.dataset}_time", f"{r.time_s:.2f}", src)
        put(f"SC2_isolation_{r.algorithm}_{r.dataset}_rescans", r.rescans, src)
        put(f"SC2_isolation_{r.algorithm}_{r.dataset}_tracked", f"{int(r.tracked_after_last):,}"
            if pd.notna(r.tracked_after_last) else "not recorded: the last increment took the direct update", src)
        put(f"SC2_isolation_{r.algorithm}_{r.dataset}_tracked_max", f"{int(r.tracked_max):,}"
            if pd.notna(r.tracked_max) else "not recorded", src)
        put(f"SC2_isolation_{r.algorithm}_{r.dataset}_nodes", f"{r.rescan_nodes:,}", src)
        put(f"SC2_isolation_{r.algorithm}_{r.dataset}_rescan_s", f"{r.rescan_time_s:.2f}", src)
        put(f"SC2_isolation_{r.algorithm}_{r.dataset}_direct_s", f"{r.direct_time_s:.2f}", src)
    T = {(r.dataset, r.algorithm): r for r in iso.itertuples() if r.finished}
    RT = _sc2_run_totals()
    rule_ratio = {}
    floor_tracked = {}   # tag -> [(dataset, mean tracked set over the direct increments, over the max floor's)]
    for d in sorted({r.dataset for r in iso.itertuples()}):
        pr = T.get((d, FIXED))
        if pr is None:
            continue
        # the rule: the proposal's miner and tracking behind each Pre-HUSPM test, against the proposal
        for a, pre in (("Joint-miner+SWUmax", "Pre-HUSPM-SWUmax"), ("Joint-miner+TSU", "Pre-HUSPM-TSU")):
            x, y = T.get((d, a)), T.get((d, pre))
            if x is not None:
                put(f"SC2_isolation_rule_{a}_minus_fixed_floor_{d}_s", f"{x.time_s - pr.time_s:.2f}", src)
                put(f"SC2_isolation_rule_{a}_over_fixed_floor_{d}", f"{x.time_s / pr.time_s:.2f}", src)
                rule_ratio.setdefault(a, []).append((d, x.time_s / pr.time_s))
            if x is not None and y is not None:
                # what remains between Pre-HUSPM and the same test on the proposal's miner and tracking
                put(f"SC2_isolation_rest_{pre}_minus_{a}_{d}_s", f"{y.time_s - x.time_s:.2f}", src)
                put(f"SC2_isolation_rest_{pre}_over_{a}_{d}", f"{y.time_s / x.time_s:.2f}", src)
        # Pre-HUSPM's maintenance (its SWUmax test and its tracking) on the proposal's miner, against
        # Pre-HUSPM with its own miner: what remains is the miner
        x, y = T.get((d, PREHUSPM_MAINTENANCE)), T.get((d, "Pre-HUSPM-SWUmax"))
        if x is not None and y is not None:
            put(f"SC2_isolation_miner_Pre-HUSPM-SWUmax_over_{PREHUSPM_MAINTENANCE}_{d}", f"{y.time_s / x.time_s:.2f}", src)
        # the discard floor: L_ref + min_{i in X} A_i and L_ref alone, against the proposal's
        # L_ref + max_{i in X} A_i at the same fixed floor (the same rescans by construction)
        for a, tag in (("Joint-rule+min-floor", "min_floor"), ("Joint-rule+plain-floor", "plain_floor")):
            x = T.get((d, a))
            if x is None:
                continue
            put(f"SC2_floor_{tag}_over_max_floor_{d}_time", f"{x.time_s / pr.time_s:.2f}", src)
            put(f"SC2_floor_{tag}_over_max_floor_{d}_direct", f"{x.direct_time_s / pr.direct_time_s:.2f}"
                if pr.direct_time_s > 0 else "", src)
            put(f"SC2_floor_{tag}_over_max_floor_{d}_tracked", f"{x.tracked_after_last / pr.tracked_after_last:.2f}"
                if pr.tracked_after_last else "", src)
            put(f"SC2_floor_{tag}_over_max_floor_{d}_tracked_max", f"{x.tracked_max / pr.tracked_max:.2f}"
                if pr.tracked_max else "", src)
            if pr.direct_increments and pr.tracked_direct_mean > 0:
                put(f"SC2_floor_{tag}_over_max_floor_{d}_tracked_direct", f"{x.tracked_direct_mean / pr.tracked_direct_mean:.2f}",
                    src)
                floor_tracked.setdefault(tag, []).append((d, x.tracked_direct_mean / pr.tracked_direct_mean))
                if tag == "min_floor":
                    put(f"SC2_floor_{d}_direct_increments", pr.direct_increments, src)
            put(f"SC2_floor_{tag}_{d}_rescans_equal_max_floor", "yes" if x.rescans == pr.rescans
                else f"no ({x.rescans} and {pr.rescans})", src)
            if (d, a) in RT and (d, FIXED) in RT:
                side = _side(RT[(d, a)], RT[(d, FIXED)])
                put(f"SC2_floor_{tag}_over_max_floor_{d}_separation",
                    {"separated, faster": f"separated, {a} faster",
                     "separated, slower": "separated, the max floor faster"}.get(side, side), src)
        # the tracking: the joint rule with Pre-HUSPM's tracking, against the proposal
        x = T.get((d, PREHUSPM_TRACKING))
        if x is not None:
            put(f"SC2_isolation_tracking_minus_fixed_floor_{d}_s", f"{x.time_s - pr.time_s:.2f}", src)
            put(f"SC2_isolation_tracking_over_fixed_floor_{d}", f"{x.time_s / pr.time_s:.2f}", src)
            put(f"SC2_isolation_tracking_tracked_over_fixed_floor_{d}",
                f"{x.tracked_after_last / pr.tracked_after_last:.2f}" if pr.tracked_after_last else "", src)
    # each discard floor over the streams with direct increments: the smallest and the largest ratio of the
    # mean tracked set, with the stream that attains each (the ratios as printed per stream)
    for tag, v in floor_tracked.items():
        lo, hi = min(v, key=lambda t: t[1]), max(v, key=lambda t: t[1])
        put(f"SC2_floor_{tag}_over_max_floor_tracked_direct_min", f"{lo[1]:.2f}", src)
        put(f"SC2_floor_{tag}_over_max_floor_tracked_direct_min_dataset", lo[0], src)
        put(f"SC2_floor_{tag}_over_max_floor_tracked_direct_max", f"{hi[1]:.2f}", src)
        put(f"SC2_floor_{tag}_over_max_floor_tracked_direct_max_dataset", hi[0], src)
        put(f"SC2_floor_{tag}_over_max_floor_tracked_direct_streams", len(v), src)
    # the rule over every stream: each Pre-HUSPM test on the proposal's miner and tracking over the
    # joint rule, the smallest and the largest ratio, and the largest change in either direction
    for a, v in rule_ratio.items():
        lo, hi = min(v, key=lambda t: t[1]), max(v, key=lambda t: t[1])
        put(f"SC2_isolation_rule_{a}_over_fixed_floor_range", f"{lo[1]:.3f} ({lo[0]}) to {hi[1]:.3f} ({hi[0]})", src)
        far = max(v, key=lambda t: abs(t[1] - 1))
        put(f"SC2_isolation_rule_{a}_over_fixed_floor_largest_change_pct", f"{100 * abs(far[1] - 1):.1f} ({far[0]})", src)


def sc2_tex(totals, region, reps=None):
    """The SC2 runtime and rescan-rule tables. A cell measured three times (reps, from
    table_SC2_replicates.csv) prints the mean and standard deviation of its runs; the
    others print their one run. The lowest time of each row and the fewest rescans of the
    three rules are set in bold; a run that did not finish takes no part."""
    T = {(r["dataset"], r["algorithm"]): r for _, r in totals.iterrows()}
    S = sc2_stats(totals, reps)
    op = region.set_index("dataset")
    order = in_win_order(op.index, "table_SC2_runtime.tex")
    # Remine-UUT-R, in the remining table only: the arm directory Remine-own-UUT (rivals=False), which
    # reuses the per-sequence data; its runs summed over the increments, as table_SC2_replicates sums them
    keep = mf.load_scenario("SC2", replicates=True, rivals=False)
    if keep is not None:
        g_all = keep[mf.is_inc(keep) & (keep["algorithm"] == OWN_UUT)]
        for d, g in g_all.groupby("dataset"):
            runs = [float(mf.ms_to_s(x["runtime_ms"]).sum()) for _, x in g.groupby("replicate") if x["finished"].all()]
            if runs and len(runs) == g["replicate"].nunique():
                S[(d, OWN_UUT_REUSE)] = mf.spread(runs)
                T[(d, OWN_UUT_REUSE)] = {"increments_done": 1, "increments": 1}

    def stat(d, a):
        return S.get((d, a))

    def row(d, arms, among=None):
        """The cells of arms on database d; the bold marks the lowest time among `among`
        (default: arms). The two parts of the runtime table each mark their own lowest, so that
        every part reads on its own: a row whose lowest lies in the other part has a bold cell too."""
        among = list(dict.fromkeys(among or arms))
        st = {a: stat(d, a) for a in among}
        low = dict(zip(among, mf.lowest([f"{st[a]['mean']:.{mf.pm_digits(st[a]['mean'])}f}"
                                         if st[a] else None for a in among],
                                        [(st[a]["min"], st[a]["max"], st[a]["n"]) if st[a] else None
                                         for a in among],
                                        [st[a]["mean"] if st[a] else None for a in among])))
        cells = []
        for a in arms:
            r = T.get((d, a))
            if r is None:
                cells.append("--")
            elif st[a] is None:
                # "Skip" with no failed row before it is the harness's memory guard: after a
                # full collection less than a tenth of the heap was free, so the arm was
                # stopped before the next increment rather than left to run out of memory
                why = "Stopped" if r.get("first_failure") == "Skip" else str(r.get("first_failure"))
                cells.append(f"{why} ({int(r['increments_done'])}/{int(r['increments'])})")
            else:
                cells.append(mf.pm(st[a], bold=low[a]))
        return cells

    WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten"}

    def runs_phrase(arms):
        """The caption's account of the runs behind the printed means: "of five runs" when every
        finished cell rests on the same number, else the most common number and the cells that
        differ."""
        ns = {(d, a): S[(d, a)]["n"] for d in order for a in arms if S.get((d, a))}
        if not ns:
            return "one run each"
        common = max(set(ns.values()), key=list(ns.values()).count)
        word = lambda n: WORDS.get(n, str(n))
        text = f"mean and standard deviation of {word(common)} runs"
        other = sorted(f"{mf.ALGO_LABEL.get(a, a)} on {d} ({word(n)})" for (d, a), n in ns.items() if n != common)
        return text + (f", except {'; '.join(other)}" if other else "")

    def caption(title, arms, key, bare=False):
        """The caption names the table; the runs behind its means go into it only when every cell
        rests on the same number. The full account is the key, for the text that cites the table."""
        phrase = runs_phrase(arms)
        CAPTION_RUNS.append((key, phrase))
        ns = {(d, a): S[(d, a)]["n"] for d in order for a in arms if S.get((d, a))}
        if ns:
            common = max(set(ns.values()), key=list(ns.values()).count)
            CAPTION_RUNS.append((key + "_common", common))
            for (d, a), n in ns.items():
                if n != common:
                    CAPTION_RUNS.append((f"{key}_{a}_{d}", n))
        return title if bare or ", except " in phrase else f"{title}, {phrase}"

    # One table in two parts: the incremental methods, then remining after every operation. The
    # proposal is printed in both parts; the bold of a row is set over all nine arms of the row.
    two = lambda a, b: f"\\begin{{tabular}}[b]{{@{{}}r@{{}}}}{a}\\\\{b}\\end{{tabular}}"
    label = {P: two("Pre-HUSPM-", "Joint"), "Pre-HUSPM-SWUmax": two("Pre-HUSPM-", "SWUmax"),
             "Pre-HUSPM-TSU": two("Pre-HUSPM-", "TSU"), "IncUSP-Miner+": two("IncUSP-", "Miner$^{+}$"),
             REM: "Remine", "Remine-HUSP-ULL": two("Remine-", "HUSP-ULL"), "Remine-HUSP-SP": two("Remine-", "HUSP-SP"),
             OWN_UUT: two("Remine-", "UUT"), OWN_UUT_REUSE: two("Remine-", "UUT-R")}
    upper = [P, "Pre-HUSPM-SWUmax", "Pre-HUSPM-TSU", "IncUSP-Miner+"]
    lower = [P, REM, "Remine-HUSP-ULL", "Remine-HUSP-SP", OWN_UUT, OWN_UUT_REUSE]
    if not any((d, a) in T for d in order for a in lower[2:]):
        lower = []        # no finished arm of Remine-HUSP-ULL or Remine-HUSP-SP: the upper part alone
    every = upper + lower
    # One table: a row per method (the incremental methods, then remining after every operation; the
    # proposal printed once), a column per database. A cell prints the mean of its runs; the spread goes
    # into the note as the largest standard deviation relative to the mean. The bold of a column marks
    # its lowest mean over the nine methods, with every cell whose runs overlap those of the lowest (the
    # rule of the paper, applied to one part).
    flat = {P: "Pre-HUSPM-Joint", "Pre-HUSPM-SWUmax": "Pre-HUSPM-SWUmax", "Pre-HUSPM-TSU": "Pre-HUSPM-TSU",
            "IncUSP-Miner+": "IncUSP-Miner$^{+}$", REM: "Remine", "Remine-HUSP-ULL": "Remine-HUSP-ULL",
            "Remine-HUSP-SP": "Remine-HUSP-SP", OWN_UUT: "Remine-UUT", OWN_UUT_REUSE: "Remine-UUT-R"}
    groups = [("Incremental methods", upper), ("Remining after every operation", [a for a in lower if a != P])]
    methods = [a for _, arms in groups for a in arms]
    low = {}
    for d in order:
        st = {a: stat(d, a) for a in methods}
        low.update({(d, a): b for a, b in zip(methods, mf.lowest(
            [f"{st[a]['mean']:.{mf.pm_digits(st[a]['mean'])}f}" if st[a] else None for a in methods],
            [(st[a]["min"], st[a]["max"], st[a]["n"]) if st[a] else None for a in methods],
            [st[a]["mean"] if st[a] else None for a in methods]))})
    stopped = {}

    def cell(d, a):
        r, st_ = T.get((d, a)), stat(d, a)
        if r is None:
            return "--"
        if st_ is None:
            why = "stopped" if r.get("first_failure") == "Skip" else str(r.get("first_failure"))
            stopped[(d, a)] = (why, int(r["increments_done"]), int(r["increments"]))
            return f"{why}$^{{\\ddagger}}$"
        x = f"{st_['mean']:,.{mf.pm_digits(st_['mean'])}f}"
        x = f"\\textbf{{{x}}}" if low[(d, a)] else x
        return x + (mf.ONE_RUN if st_["n"] == 1 else "")

    body = []
    for title, arms in groups:
        body.append(f"\\multicolumn{{{len(order) + 1}}}{{@{{}}l}}{{\\emph{{{title}}}}} \\\\")
        body += [f"{flat[a]} & " + " & ".join(cell(d, a) for d in order) + " \\\\" for a in arms]
    # the statistics behind every cell, at full precision, in the order of the table (n = 0 for a cell that
    # did not finish, which takes no part in the bold): checked on the manuscript by tools/check_bold.py
    SC2_RUNTIME_CELLS[:] = [dict(group=title, label=flat[a], dataset=d, arm=a, n=st_.get("n", 0),
                                 mean=st_.get("mean", np.nan), min=st_.get("min", np.nan), max=st_.get("max", np.nan))
                            for title, arms in groups for a in arms for d in order for st_ in [stat(d, a) or {}]]
    rel = [100 * x["std"] / x["mean"] for x in (stat(d, a) for d in order for a in methods)
           if x and x["n"] >= 2 and x["mean"] > 0]
    # an upper bound, so rounded up to one decimal
    worst = math.ceil(max(rel) * 10 - 1e-9) / 10
    CAPTION_RUNS.append(("SC2_time_table_max_relative_sd_pct", f"{worst:.1f}"))
    note = [f"Standard deviation at most {worst:.1f}\\% of the mean."]
    if any(mf.ONE_RUN in b for b in body):
        note.append(f"{mf.ONE_RUN}\\,One run.")
    if stopped:
        counts = {(n, m) for _, n, m in stopped.values()}
        if len(counts) != 1:
            raise ValueError(f"table_SC2_runtime.tex: stopped cells with different counts {sorted(counts)}")
        n, m = counts.pop()
        note.append(f"$^{{\\ddagger}}$\\,Stopped after {n} of {m} increments.")
    caption('Runtime (s) of the insertion streams', every, 'SC2_time_table_runs', bare=True)
    runtime_tex = "\n".join(["\\begin{table}[htbp]\\centering",
                             "\\caption{Runtime (s) of the insertion streams}\\label{tab:sc2_time}",
                             # database names turned upright: written across, they make the table 55 pt
                             # wider than the 372 pt text of sn-jnl (measured)
                             "\\setlength{\\tabcolsep}{3pt}",
                             f"\\begin{{tabular*}}{{\\textwidth}}{{@{{\\extracolsep\\fill}}l{'r' * len(order)}@{{}}}}\\toprule",
                             "Method & " + " & ".join(f"\\rotatebox{{90}}{{{d}}}" for d in order) + " \\\\\\midrule"]
                            + body + ["\\bottomrule\\end{tabular*}",
                                      "\\par\\smallskip\\raggedright " + " ".join(note),
                                      "\\end{table}", ""])
    def rescans(d):
        v = [str(int(op.loc[d, c])) for c in ("rescans", "rescans_swumax", "rescans_tsu")]
        cells = " & ".join(f"\\textbf{{{x}}}" if b else x for x, b in zip(v, mf.lowest(v)))
        # the method, with the floor selection: its rescans and, in parentheses, those mined at UUT
        if "method_rescans" in op.columns and pd.notna(op.loc[d, "method_rescans"]):
            cells += f" & {int(op.loc[d, 'method_rescans'])} ({int(op.loc[d, 'method_rescans_at_uut'])})"
        else:
            cells += " & --"
        return cells
    rows = [f"{d} & {100 * op.loc[d, 'alpha_median']:.1f} & {100 * op.loc[d, 'alpha_min']:.1f}--{100 * op.loc[d, 'alpha_max']:.1f} & "
            f"{op.loc[d, 'gain_at_decisions']:.2f} & "
            f"{100 * op.loc[d, 'ratio_median']:.0f} & {int(op.loc[d, 'within_budget'])} & {rescans(d)} \\\\"
            for d in order]
    rule_tex = "\n".join(["\\begin{table}[htbp]\\centering",
                          "\\caption{Rescan rule on the insertion streams}\\label{tab:sc2_rule}",
                          # ten columns: at 4pt the table is 7pt wider than the text (measured)
                          "\\setlength{\\tabcolsep}{3pt}",
                          "\\begin{tabular*}{\\textwidth}{@{\\extracolsep\\fill}lrrrrrrrrr}\\toprule",
                          " & \\multicolumn{2}{c}{$\\alpha$ (\\%)} & & & & \\multicolumn{4}{c}{Rescans} \\\\\\cmidrule(lr){2-3}\\cmidrule(l){7-10}",
                          "Database & Median & Range & Gain & \\begin{tabular}[b]{@{}r@{}}Median\\\\$\\Phi/\\beta$ (\\%)\\end{tabular} & "
                          "\\begin{tabular}[b]{@{}r@{}}No\\\\rescan\\end{tabular} & Joint & SWUmax & TSU & "
                          "\\begin{tabular}[b]{@{}r@{}}Selec-\\\\tion\\end{tabular} \\\\\\midrule"]
                         + rows + ["\\bottomrule\\end{tabular*}",
                                   # Gain is gain_at_decisions, Eq. gain at the median alpha; Selection is the
                                   # method's rescans, in parentheses those mined at UUT
                                   "\\par\\smallskip Gain: Eq.~\\eqref{eq:gain} at the median $\\alpha$; "
                                   "Selection: rescans of the threshold selection, in parentheses those at the threshold.",
                                   "\\end{table}", ""])
    # the note of the runtime table is written with it (one run, stopped, spread)
    return runtime_tex, rule_tex


def sc7_static_runtime(put, t7):
    """SC7, one mine of the whole database: each variant's mean runtime against the full
    miner's, per database, and whether the runs of the two separate."""
    runs = {}
    df = mf.load_scenario("SC7", replicates=True)
    if df is not None:
        for (d, a), g in df[df["finished"]].groupby(["dataset", "algorithm"]):
            runs[(d, a)] = mf.ms_to_s(g["runtime_ms"]).tolist()
    arm = {"Full": P, "-IUB": P + "-no-IUB", "-IPS": P + "-no-IPS", "Pre-HUSPM": "Pre-HUSPM"}
    # without the node check the miner explores the same nodes: databases where the counts are equal
    ex = t7.pivot(index="dataset", columns="variant", values="explored")
    if {"Full", "-IUB"} <= set(ex.columns):
        both = ex[["Full", "-IUB"]].dropna()
        put("SC7_IUB_explored_equal", f"{int((both['Full'] == both['-IUB']).sum())}/{len(both)}", "table_SC7_static.csv")
    full = t7[t7["variant"] == "Full"].set_index("dataset")["runtime_s"]
    for v in ("-IUB", "-IPS", "Pre-HUSPM"):
        x = t7[t7["variant"] == v].set_index("dataset")["runtime_s"]
        tag = v.strip("-").replace("-", "_")
        slower, faster, state = {}, {}, {}
        for d in x.index.intersection(full.index):
            if not (pd.notna(x[d]) and pd.notna(full[d]) and full[d] > 0):
                continue
            ratio = x[d] / full[d]
            (slower if ratio > 1 else faster)[d] = ratio
            rv, rf = runs.get((d, arm[v]), []), runs.get((d, arm["Full"]), [])
            state[d] = ("one run" if len(rv) < 2 or len(rf) < 2 else
                        "separated" if max(rv) < min(rf) or max(rf) < min(rv) else "overlapping")
            put(f"SC7_{tag}_over_full_{d}", f"{ratio:.2f} ({state[d]})", "table_SC7_static.csv")
            put(f"SC7_{tag}_{d}_s", f"{half_up(x[d])} vs {half_up(full[d])}", "table_SC7_static.csv")
        if slower:
            lo, hi = min(slower, key=slower.get), max(slower, key=slower.get)
            put(f"SC7_{tag}_slower_on", f"{len(slower)} ({slower[lo]:.2f} {lo} to {slower[hi]:.2f} {hi})",
                "table_SC7_static.csv")
            put(f"SC7_{tag}_slower_on_min_dataset", lo, "table_SC7_static.csv")
            put(f"SC7_{tag}_slower_on_max_dataset", hi, "table_SC7_static.csv")
        put(f"SC7_{tag}_faster_on", "; ".join(f"{d} {r:.2f}" for d, r in sorted(faster.items())) or "none",
            "table_SC7_static.csv")
        put(f"SC7_{tag}_runs_overlapping", "; ".join(d for d, st_ in sorted(state.items()) if st_ == "overlapping")
            or "none", "table_SC7_static.csv")


# ------------------------------------------------------------------------------ window study
# The rescan floor selection by the window rule at w in mf.WINDOWS, one arm Pre-HUSPM-Joint-w<n> each
# (w = 5 was the method's rule before the break-even rule); the fixed floor (FIXED) is the reference.
WIN_ORDER = ["SIGN", "TAFENG", "C8T1S5I8N5K", "BIBLE", "LEVIATHAN", "FIFA", "KOSARAK", "DUNNHUMBY"]   # as table_SC2_runtime


def in_win_order(present, where):
    """The streams in `present`, in the row order of the SC2 tables. A stream the order does not name
    stops the script: filtering by the list would leave it out of the table without a message."""
    present = set(present)
    unknown = sorted(present - set(WIN_ORDER))
    if unknown:
        raise SystemExit(f"{where}: {', '.join(unknown)} measured but not in WIN_ORDER; the table would leave "
                         f"{'it' if len(unknown) == 1 else 'them'} out")
    return [x for x in WIN_ORDER if x in present]


def _is_window(a):
    return bool(mf.WINDOW_ARM.match(a))


def _side(x, y):
    """Every run of x against every run of y."""
    if max(x) < min(y):
        return "separated, faster"
    if max(y) < min(x):
        return "separated, slower"
    return "overlapping"


def _run_totals(df, keys):
    """keys + algorithm -> the time summed over the rows of each replicate that finished every row,
    one value per replicate; a replicate with fewer rows than the arm's largest is left out."""
    out = {}
    for k, g in df.groupby(keys + ["algorithm", "replicate"]):
        out.setdefault(k[:-1], []).append((len(g), bool(g["finished"].all()), float(mf.ms_to_s(g["runtime_ms"]).sum())))
    res = {}
    for k, v in out.items():
        n = max(x[0] for x in v)
        res[k] = [t for m, ok, t in v if ok and m == n]
    return res


def window_sc2():
    """SC2 at each window: per database the time (mean, standard deviation and runs over the
    increments), the rescans and those mined at UUT (main run), the time over the fixed floor and
    over the fastest competitor of the SC2 and remining tables, and whether every run of one side
    is beyond every run of the other."""
    df = mf.load_scenario("SC2", replicates=True, windows=True)
    inc = df[mf.is_inc(df)]
    runs = _run_totals(inc, ["dataset"])
    main = inc[inc["replicate"] == "s0r0"]
    rows = []
    for d in in_win_order((k[0] for k in runs if k[1] == FIXED), "table_SC2_window.csv"):
        fixed = runs[(d, FIXED)]
        comp = {b: runs[(d, b)] for b in SC2_COMPETITORS if b != P and runs.get((d, b))}
        best = min(comp, key=lambda b: np.mean(comp[b]))
        for w in mf.WINDOWS:
            a = mf.window_arm(w)
            v = runs.get((d, a))
            if not v or not fixed:
                continue
            last = main[(main["dataset"] == d) & (main["algorithm"] == a)].sort_values("iteration").iloc[-1]
            rows.append(dict(dataset=d, window=w, runs=len(v), time_s=np.mean(v),
                             time_s_std=np.std(v, ddof=1) if len(v) > 1 else np.nan,
                             time_s_min=min(v), time_s_max=max(v),
                             rescans=int(last["rescan_count"]), rescans_at_uut=int(last["rescans_at_uut"]),
                             fixed_floor_s=np.mean(fixed), fixed_floor_runs=len(fixed),
                             over_fixed_floor=np.mean(v) / np.mean(fixed), vs_fixed_floor=_side(v, fixed),
                             best_competitor=best, best_competitor_s=np.mean(comp[best]),
                             best_competitor_runs=len(comp[best]),
                             over_best_competitor=np.mean(v) / np.mean(comp[best]), vs_best=_side(v, comp[best])))
    return pd.DataFrame(rows)


def window_sc2_tex(t):
    """Rows: databases; columns: the windows; each cell the time over the fixed lower threshold
    (means of the runs) with the rescans mined at UUT in parentheses. In bold, as in the runtime
    tables: the window with the lowest mean time of the row and every window whose runs overlap
    its runs."""
    head = " & ".join(f"$w={w}$" for w in mf.WINDOWS)
    lines = []
    for d in in_win_order(t["dataset"], "table_SC2_window.tex"):
        g = t[t["dataset"] == d].set_index("window")
        txt = {w: f"{g.loc[w, 'over_fixed_floor']:.2f}" for w in mf.WINDOWS if w in g.index}
        ws = [w for w in mf.WINDOWS if w in txt]
        bold = dict(zip(ws, mf.lowest([txt[w] for w in ws],
                                      [(g.loc[w, "time_s_min"], g.loc[w, "time_s_max"], int(g.loc[w, "runs"])) for w in ws],
                                      [g.loc[w, "time_s"] for w in ws])))
        cells = [(f"\\textbf{{{txt[w]}}}" if bold[w] else txt[w]) + f" ({int(g.loc[w, 'rescans_at_uut'])})"
                 if w in txt else "--" for w in mf.WINDOWS]
        lines.append(f"{d} & " + " & ".join(cells) + " \\\\")
    return ("\\begin{table}[htbp]\\centering\n"
            "\\caption{Effect of the window $w$ in SC2}\\label{tab:sc2_window}\n"
            "\\begin{tabular*}{\\textwidth}{@{\\extracolsep\\fill}l" + "r" * len(mf.WINDOWS) + "}\\toprule\n"
            f"Database & {head} \\\\\\midrule\n" + "\n".join(lines) + "\n\\bottomrule\\end{tabular*}\n\\end{table}\n")


def window_loo(t):
    """For each database, the window the rule of analysis/window_rule.py picks on the other
    streams (bound 3; the smallest window on a tie), and the database's result at that window."""
    import window_rule
    picks = window_rule.leave_one_out(window_rule.load(), window_rule.EXTRA)
    rows = []
    for d in in_win_order(t["dataset"], "table_SC2_window_loo.csv"):
        w = picks[d]
        r = t[(t["dataset"] == d) & (t["window"] == w)].iloc[0]
        rows.append(dict(dataset=d, window=w, time_s=r["time_s"], runs=r["runs"],
                         over_fixed_floor=r["over_fixed_floor"], vs_fixed_floor=r["vs_fixed_floor"],
                         best_competitor=r["best_competitor"], over_best_competitor=r["over_best_competitor"],
                         vs_best=r["vs_best"], fastest=r["vs_best"] == "separated, faster"))
    return pd.DataFrame(rows)


def window_sc5():
    """SC5 at each window, per cell (database, K, shape): the time over the fixed floor (means of
    the runs) and whether every run beats every run of the fastest competitor (the SC5 arms other
    than the proposal's versions)."""
    df = mf.load_scenario("SC5", replicates=True, windows=True)
    df = mf.parse_batch(df)
    inc = df[df["phase"] == "INC"]
    runs = _run_totals(inc, ["dataset", "K", "strat"])
    rows = []
    for (d, k, sh) in sorted({x[:3] for x in runs}):
        fixed = runs.get((d, k, sh, FIXED))
        comp = {b: v for (d2, k2, s2, b), v in runs.items()
                if (d2, k2, s2) == (d, k, sh) and v and b != FIXED and b not in ISOLATION_ARMS and not _is_window(b)}
        if not fixed or not comp:
            continue
        best = min(comp, key=lambda b: np.mean(comp[b]))
        for w in mf.WINDOWS:
            v = runs.get((d, k, sh, mf.window_arm(w)))
            if not v:
                continue
            side = _side(v, comp[best])
            rows.append(dict(dataset=d, K=int(k), shape=sh, window=w, runs=len(v), time_s=np.mean(v),
                             over_fixed_floor=np.mean(v) / np.mean(fixed), best_competitor=best,
                             best_competitor_runs=len(comp[best]),
                             over_best_competitor=np.mean(v) / np.mean(comp[best]),
                             vs_best=side.replace("separated, ", "")))
    return pd.DataFrame(rows)


def window_mixed():
    """SC6, SC6D and SC6B at each window: the time of the stream over remining's and over the fixed
    floor's, per seed and averaged over the seeds where both finished (as the stream row of the
    mixed tables), and the deletions right after a rescan mined at UUT, with how many rescanned."""
    rows = []
    for sc in ("SC6", "SC6D", "SC6B"):
        df = mf.load_scenario(sc, replicates=True, windows=True)
        if df is None:
            continue
        df = df.copy()
        df["kind"] = df["op_type"].astype(str).str.extract(r"SC6_(INS|DEL_BIG|DEL|MOD|INIT)")[0]
        ops = df[df["kind"].notna() & (df["kind"] != "INIT")]
        for d in [x for x in mf.ALL_DATASETS if x in set(ops["dataset"])]:
            g = ops[ops["dataset"] == d]

            def per_seed(arm):
                x = g[g["algorithm"] == arm]
                return {r: (len(y), float(mf.ms_to_s(y["runtime_ms"]).sum())) for r, y in x.groupby("replicate")
                        if y["finished"].all()}
            rem, fix = per_seed(REM), per_seed(FIXED)
            for w in mf.WINDOWS:
                a = mf.window_arm(w)
                m = per_seed(a)
                if not m:
                    continue
                r_rem = [m[r][1] / rem[r][1] for r in m if r in rem and rem[r][0] == m[r][0] and rem[r][1] > 0]
                r_fix = [m[r][1] / fix[r][1] for r in m if r in fix and fix[r][0] == m[r][0] and fix[r][1] > 0]
                s = df[(df["dataset"] == d) & (df["algorithm"] == a)].sort_values(["replicate", "iteration"])
                s = s.assign(rescanned=s.groupby("replicate")["rescan_count"].diff().fillna(0) > 0,
                             floor_before=s.groupby("replicate")["sl_min_eff"].shift(1))
                after = s[(s["kind"] == "DEL") & (s["floor_before"] >= 1 - 1e-12)]
                rows.append(dict(scenario=sc, dataset=d, window=w, seeds=len(m),
                                 over_remine=np.mean(r_rem) if r_rem else np.nan, over_remine_seeds=len(r_rem),
                                 over_fixed_floor=np.mean(r_fix) if r_fix else np.nan, over_fixed_floor_seeds=len(r_fix),
                                 deletions_after_uut=len(after), deletions_after_uut_rescanned=int(after["rescanned"].sum())))
    return pd.DataFrame(rows)


def break_even_vs_window_mixed():
    """SC6, SC6D and SC6B: the method (break-even floor rule) against the window arm w = 5, per
    database: the ratio of their stream times per seed (seeds where both finished every operation),
    and over the seeds the deletions that rescanned and their time, for each of the two."""
    rows = []
    w5 = mf.window_arm(5)
    for sc in ("SC6", "SC6D", "SC6B"):
        df = mf.load_scenario(sc, replicates=True, windows=True)
        if df is None:
            continue
        df = df.copy()
        df["kind"] = df["op_type"].astype(str).str.extract(r"SC6_(INS|DEL_BIG|DEL|MOD|INIT)")[0]
        ops = df[df["kind"].notna() & (df["kind"] != "INIT")]
        for d in [x for x in mf.ALL_DATASETS if x in set(ops["dataset"])]:
            g = ops[ops["dataset"] == d]

            def per_seed(arm):
                x = g[g["algorithm"] == arm]
                return {r: (len(y), float(mf.ms_to_s(y["runtime_ms"]).sum())) for r, y in x.groupby("replicate")
                        if y["finished"].all()}

            def deletions(arm):
                s = g[g["algorithm"] == arm].sort_values(["replicate", "iteration"])
                s = s.assign(rescanned=s.groupby("replicate")["rescan_count"].diff().fillna(s["rescan_count"]) > 0)
                x = s[s["kind"] == "DEL"]
                return len(x), int(x["rescanned"].sum()), float(mf.ms_to_s(x["runtime_ms"]).sum())
            be, win = per_seed(P), per_seed(w5)
            if not win:
                continue
            r = [be[k][1] / win[k][1] for k in be if k in win and be[k][0] == win[k][0] and win[k][1] > 0]
            n_be, res_be, t_be = deletions(P)
            n_w, res_w, t_w = deletions(w5)
            rows.append(dict(scenario=sc, dataset=d, seeds=len(r),
                             over_window5=np.mean(r) if r else np.nan, over_window5_min=min(r) if r else np.nan,
                             over_window5_max=max(r) if r else np.nan, faster_seeds=sum(x < 1 for x in r),
                             deletions=n_be, deletions_rescanned_break_even=res_be, deletion_time_s_break_even=t_be,
                             deletions_window5=n_w, deletions_rescanned_window5=res_w, deletion_time_s_window5=t_w))
    return pd.DataFrame(rows)


def break_even_floor_estimate():
    """Per incremental scenario, the method's streams (database, run, and in SC5 the cell): how many
    never mined at the lower threshold after the initial mine, the rho of its first decision (the
    initial mine at the lower threshold over the first mine at UUT, as the rule computes it), and,
    for comparison, the rho remining measures warm at the same operations (Remine-from-scratch over
    Remine-own-UUT, the median over operations; the arms that reuse the per-sequence state, as the
    method's own rescans do, so rivals=False)."""
    rows = []
    for sc in ("SC2", "SC5", "SC6", "SC6D", "SC6B"):
        df = mf.load_scenario(sc, replicates=True, rivals=False)
        if df is None:
            continue
        cell = (df["op_type"].astype(str).str.extract(r"^(SC5_K=\d+_strat=\w+)_")[0] if sc == "SC5"
                else pd.Series("", index=df.index))
        df = df.assign(cell=cell.fillna(""))
        key = ["dataset", "replicate", "cell"]
        e = df[df["algorithm"] == P]
        streams = stuck = 0
        first = []
        for k, g in e.groupby(key):
            inc = g[g["iteration"] > 0].sort_values("iteration")
            if not len(inc):
                continue
            streams += 1
            if inc["rescan_count"].max() > 0 and inc["rescan_count"].max() == inc["rescans_at_uut"].max():
                stuck += 1
            fr = inc["floor_rho"].dropna()
            if len(fr):
                first.append(float(fr.iloc[0]))
        warm = []
        lo = df[df["algorithm"] == REM].set_index(key + ["iteration"])["runtime_ms"]
        hi = df[df["algorithm"] == "Remine-own-UUT"].set_index(key + ["iteration"])["runtime_ms"]
        lo, hi = lo[~lo.index.duplicated()], hi[~hi.index.duplicated()]
        j = pd.concat([lo.rename("lo"), hi.rename("hi")], axis=1).dropna()
        j = j[(j.index.get_level_values("iteration") > 0) & (j["lo"] > 0) & (j["hi"] > 0)]
        if len(j):
            warm = list(j["lo"] / j["hi"])
        rows.append(dict(scenario=sc, streams=streams, without_low_rescan=stuck, first_decisions=len(first),
                         first_rho_median=np.median(first) if first else np.nan,
                         first_rho_min=min(first) if first else np.nan, first_rho_max=max(first) if first else np.nan,
                         remine_rho_operations=len(warm), remine_rho_median=np.median(warm) if warm else np.nan))
    return pd.DataFrame(rows)


def mixed_shares(put, out):
    """SC6, SC6D and SC6B: the method's time as a share of remining's below the threshold
    (Remine-from-scratch) and at the threshold (Remine-own-UUT), per database, pooled over the seeds
    where both arms finished every operation; and the same for the modifications alone."""
    rows = []
    for sc in ("SC6", "SC6D", "SC6B"):
        df = mf.load_scenario(sc, replicates=True)
        if df is None:
            continue
        df = df.copy()
        df["kind"] = df["op_type"].astype(str).str.extract(r"SC6_(INS|DEL_BIG|DEL|MOD|INIT)")[0]
        ops = df[df["kind"].notna() & (df["kind"] != "INIT")]
        for d in [x for x in mf.ALL_DATASETS if x in set(ops["dataset"])]:
            g = ops[ops["dataset"] == d]

            def runs(arm):
                x = g[g["algorithm"] == arm]
                return {r: y for r, y in x.groupby("replicate") if y["finished"].all()}
            pm, rl, ru = runs(P), runs(REM), runs(OWN_UUT)
            for other, name in ((rl, "remine"), (ru, "remine_uut")):
                seeds = [r for r in pm if r in other and len(pm[r]) == len(other[r])]
                if not seeds:
                    continue
                tot = lambda R, k=None: sum(float(R[r]["runtime_ms"][R[r]["kind"] == k].sum() if k else R[r]["runtime_ms"].sum())
                                            for r in seeds)
                rows.append(dict(scenario=sc, dataset=d, against=name, seeds=len(seeds),
                                 share_pct=100 * tot(pm) / tot(other),
                                 modification_share_pct=100 * tot(pm, "MOD") / tot(other, "MOD")))
    t = pd.DataFrame(rows)
    mf.write_csv(t, os.path.join(out, "table_SC6_shares.csv"))
    src = "table_SC6_shares.csv"
    for r in t.itertuples():
        put(f"{r.scenario}_{r.dataset}_proposal_share_of_{r.against}_pct", f"{r.share_pct:.1f} ({r.seeds} seeds)", src)
        put(f"{r.scenario}_{r.dataset}_proposal_modification_share_of_{r.against}_pct",
            f"{r.modification_share_pct:.1f} ({r.seeds} seeds)", src)
    for name, g in t.groupby("against"):
        put(f"mixed_proposal_share_of_{name}_range_pct", f"{g['share_pct'].min():.1f} to {g['share_pct'].max():.1f}", src)
        put(f"mixed_proposal_faster_than_{name}_groups", f"{int((g['share_pct'] < 100).sum())}/{len(g)}", src)
        put(f"mixed_modification_faster_than_{name}_groups",
            f"{int((g['modification_share_pct'] < 100).sum())}/{len(g)}", src)
        for d, h in g.groupby("dataset"):
            put(f"mixed_{d}_proposal_share_of_{name}_range_pct", f"{h['share_pct'].min():.1f} to {h['share_pct'].max():.1f}", src)
    return t


# Arms of the pooled mixed ratios, with the tag of their keys.
MIXED_POOLED_ARMS = [(REM, "Remine"), ("Remine-HUSP-ULL", "Remine-HUSP-ULL"), ("Remine-HUSP-SP", "Remine-HUSP-SP"),
                     (OWN_UUT, "Remine-UUT"), (OWN_UUT_REUSE, "Remine-UUT-reuse"), (FIXED, "FixedFloor"),
                     (mf.window_arm(5), "window5")]
MIXED_POOLED_KINDS = [("stream", None), ("insertion", "INS"), ("deletion", "DEL"), ("modification", "MOD"),
                      ("deletion_beyond_the_budget", "DEL_BIG")]


def mixed_pooled(put, out):
    """SC6, SC6D and SC6B: the proposal against every remining arm, the fixed lower threshold and the
    window rule at w=5, as the ratio of the two times summed over the seeds where both arms finished
    every operation (the pooled ratio the comparison classes use), with the range of the per-seed
    ratios beside it. Over the whole stream the ratio is the proposal's time over the arm's; for one
    kind of operation it is the arm's time over the proposal's. Writes table_SC6_pooled.csv; keys
    <SC>_<DB>_stream_pooled_proposal_over_<arm> and <SC>_<DB>_<kind>_pooled_<arm>_over_proposal,
    with _seeds and _seed_range, and ranges over the databases of a scenario, over the databases
    other than TAFENG, and over the three scenarios."""
    rows, prop_s = [], {}
    for sc in ("SC6", "SC6D", "SC6B"):
        df = mf.load_scenario(sc, replicates=True, windows=True)
        if df is None:
            continue
        # Remine-UUT-R: the superseded arm directory of the rival, under a name of its own
        keep = mf.load_scenario(sc, replicates=True, rivals=False)
        reuse = keep[keep["algorithm"] == OWN_UUT].assign(algorithm=OWN_UUT_REUSE, arm=OWN_UUT_REUSE)
        df = pd.concat([df, reuse], ignore_index=True)
        ops = df[~df["op_type"].astype(str).str.contains("INIT")].copy()
        ops["kind"] = ops["op_type"].astype(str).str.extract(r"SC6_(INS|DEL_BIG|DEL|MOD)")[0]
        ops = ops[ops["kind"].notna()]
        for d in [x for x in mf.ALL_DATASETS if x in set(ops["dataset"])]:
            g = ops[ops["dataset"] == d]
            # seeds where an arm finished every operation of the stream
            full = lambda arm: {r for r, x in g[g["algorithm"] == arm].groupby("replicate") if x["finished"].all()}
            n_ops = lambda arm, r: int(((g["algorithm"] == arm) & (g["replicate"] == r)).sum())
            done_p = full(P)
            for kind, code in MIXED_POOLED_KINDS:
                gk = g if code is None else g[g["kind"] == code]
                if code is not None and not (gk["algorithm"] == P).any():
                    continue
                t = lambda arm: gk[gk["algorithm"] == arm].groupby("replicate")["runtime_ms"].sum()
                tp = t(P)
                for arm, tag in MIXED_POOLED_ARMS:
                    ta = t(arm)
                    seeds = sorted(r for r in done_p & full(arm) if n_ops(arm, r) == n_ops(P, r) and r in ta and r in tp)
                    if not seeds:
                        continue
                    sp, sa = float(tp[seeds].sum()), float(ta[seeds].sum())
                    if kind == "stream":
                        # the proposal's time over the seeds of the ratio, the same for every arm of the row
                        # (checked where the keys are written)
                        prop_s.setdefault((sc, d), set()).add((tuple(seeds), round(sp, 9)))
                    if kind == "stream":
                        pooled, per = sp / sa, [tp[r] / ta[r] for r in seeds]
                    else:
                        pooled, per = sa / sp, [ta[r] / tp[r] for r in seeds]
                    rows.append(dict(scenario=sc, dataset=d, kind=kind, arm=tag, seeds=len(seeds), pooled=pooled,
                                     seed_min=min(per), seed_max=max(per),
                                     arm_over_proposal=sa / sp))
    t = pd.DataFrame(rows)
    path = os.path.join(out, "table_SC6_pooled.csv")
    if not len(t):
        if os.path.exists(path):
            os.remove(path)
        print("[not written] table_SC6_pooled.csv: no finished arm of SC6, SC6D or SC6B")
        return t
    mf.write_csv(t, path)
    src = "table_SC6_pooled.csv"
    name = lambda kind, arm: "stream_pooled_proposal_over_" + arm if kind == "stream" else f"{kind}_pooled_{arm}_over_proposal"
    for (sc, d), v in prop_s.items():
        if len(v) != 1:
            raise ValueError(f"{sc} {d}: the arms of the row divide by the proposal's time over different seeds {sorted(v)}")
        (seeds, sp), = v
        sp = sp / 1000.0                                  # the operation times are in ms
        put(f"{sc}_{d}_stream_proposal_s_total", f"{sp:,.{mf.pm_digits(sp)}f}", src)
        put(f"{sc}_{d}_stream_proposal_s_total_seeds", str(len(seeds)), src)
    for r in t.itertuples():
        base = f"{r.scenario}_{r.dataset}_{name(r.kind, r.arm)}"
        put(base, f"{r.pooled:.3f}", src)
        put(f"{base}_seeds", str(r.seeds), src)
        put(f"{base}_seed_range", f"{r.seed_min:.3f} to {r.seed_max:.3f}", src)

    def rng(h):
        lo, hi = h.loc[h["pooled"].idxmin()], h.loc[h["pooled"].idxmax()]
        where = lambda x: f"{x.scenario} {x.dataset}" if h["scenario"].nunique() > 1 else x.dataset
        return f"{lo.pooled:.3f} ({where(lo)}) to {hi.pooled:.3f} ({where(hi)})"
    # the two remining controls with another miner, taken together, as the text names them
    both = t[t["arm"].isin(["Remine-HUSP-ULL", "Remine-HUSP-SP"])].assign(arm="Remine-HUSP-ULL-or-SP")
    tt = pd.concat([t, both], ignore_index=True)
    for (kind, arm), h in tt.groupby(["kind", "arm"]):
        nm = name(kind, arm)
        for sc, hs in h.groupby("scenario"):
            put(f"{sc}_{nm}_range", rng(hs), src)
            o = hs[hs["dataset"] != "TAFENG"]
            if len(o) and len(o) < len(hs):
                put(f"{sc}_{nm}_range_without_TAFENG", rng(o), src)
        put(f"mixed_{nm}_range", rng(h), src)
        o = h[h["dataset"] != "TAFENG"]
        if len(o) and len(o) < len(h):
            put(f"mixed_{nm}_range_without_TAFENG", rng(o), src)
            put(f"mixed_{nm}_range_TAFENG", rng(h[h["dataset"] == "TAFENG"]), src)
    # every kind of operation together (not the stream), per scenario, without TAFENG
    kinds = tt[tt["kind"] != "stream"]
    for (sc, arm), h in kinds.groupby(["scenario", "arm"]):
        o = h[h["dataset"] != "TAFENG"]
        if len(o):
            lo, hi = o.loc[o["pooled"].idxmin()], o.loc[o["pooled"].idxmax()]
            put(f"{sc}_every_kind_pooled_{arm}_over_proposal_range_without_TAFENG",
                f"{lo.pooled:.3f} ({lo.dataset} {lo.kind}) to {hi.pooled:.3f} ({hi.dataset} {hi.kind})", src)
    # the same ratios as table_SC6_shares, which the comparison classes read: they must agree
    sh = _fresh_table(out, "table_SC6_shares.csv")
    for r in sh.itertuples():
        tag = "Remine" if r.against == "remine" else "Remine-UUT"
        for kind, col in (("stream", "share_pct"), ("modification", "modification_share_pct")):
            m = t[(t["scenario"] == r.scenario) & (t["dataset"] == r.dataset) & (t["kind"] == kind) & (t["arm"] == tag)]
            if len(m) != 1:
                raise ValueError(f"table_SC6_pooled: no single row for {r.scenario} {r.dataset} {kind} {tag}")
            share = 100 / float(m["arm_over_proposal"].iloc[0])
            if abs(share - getattr(r, col)) > 0.0005 + 1e-9:   # the shares table is written to 3 decimals
                raise ValueError(f"table_SC6_pooled and table_SC6_shares disagree on {r.scenario} {r.dataset} {kind} "
                                 f"{tag}: {share} against {getattr(r, col)}")
    return t


OFFLINE_OPTIMUM = os.path.join(mf.REPO_DIR, "results-invariant", "offline-optimum-nodes", "2026-11-11")
BECOST_ASSUMPTION = os.path.join(mf.REPO_DIR, "results-invariant", "becost-assumption")


def becost_assumption(put):
    """The assumption of the cost bound against ALL_UUT on the streams of SC2, SC5 and the mixed scenarios:
    of the units after the first rescan, how many have Phi(d) <= 0 (analysis/becost_assumption.py, newest
    record under results-invariant/becost-assumption). becost_streams_with_violation is written only when
    some unit violates it, as the sentence it fills exists only then."""
    hits = sorted(glob.glob(os.path.join(BECOST_ASSUMPTION, "*", "summary.json")))
    if not hits:
        print("[not written] becost_units_phi_nonpositive: no record under results-invariant/becost-assumption")
        return
    b = json.load(open(hits[-1], encoding="utf-8"))
    src = os.path.relpath(hits[-1], mf.REPO_DIR)
    if b["first_rescan_disagreements"]:
        raise SystemExit(f"{src}: the replayed first rescan disagrees with the measured one")
    put("becost_units_phi_nonpositive", f"{b['units_phi_nonpositive']} of {b['units_after_first_rescan']}", src)
    put("becost_streams", b["streams"], src)
    if b["streams_with_phi_nonpositive"]:
        put("becost_streams_with_violation", f"{b['streams_with_phi_nonpositive']} of {b['streams']}", src)


def offline_optimum_nodes(put):
    """The rescan floor choices in explored nodes (results-invariant/offline-optimum-nodes, written by
    analysis/floor_policy_probe.py --nodes): per scenario the nodes of the method, of mining every rescan
    at the threshold, of the fixed lower threshold and of the offline optimum, a direct update costing 0;
    the method over the optimum; and the checks behind them."""
    path = os.path.join(OFFLINE_OPTIMUM, "floor_policy.csv")
    src = "results-invariant/offline-optimum-nodes/2026-11-11/floor_policy.csv"
    if not os.path.exists(path):
        print(f"[not written] offline optimum keys: {path} missing")
        return
    t = pd.read_csv(path)
    sc_of = lambda s: "SC5" if "SC5_" in s else (s.split()[0] if s.split()[0] in ("SC6", "SC6D", "SC6B") else "SC2")
    t = t.assign(scenario=t["stream"].map(sc_of))
    pols = ("method", "always_threshold", "fixed_lower_threshold", "window5")
    above = sum(int((t["nodes_offline_optimum"] > t[f"nodes_{p}"]).sum()) for p in pols)
    put("offline_optimum_nodes_streams", len(t), src)
    put("offline_optimum_nodes_above_a_policy", f"{above} of {len(t) * len(pols)} stream and policy pairs", src)
    agree = t["nodes_rule_agrees_with_measured"].str.split("/", expand=True).astype(int)
    put("offline_optimum_nodes_method_replay", f"{int(agree[0].sum())}/{int(agree[1].sum())}", src)
    # the programme against an enumeration of every floor-choice sequence on each stream's longest
    # prefix with at most 1024 sequences
    bad = int((t["nodes_check_prefix_optimum_enumerated"] != t["nodes_check_prefix_optimum_programme"]).sum())
    bad += int((t["nodes_check_prefix_sequences"] != t["nodes_check_prefix_sequences_counted"]).sum())
    put("offline_optimum_nodes_enumeration_check", f"{len(t) - bad} of {len(t)} streams agree on their longest prefix "
        f"with at most 1024 choice sequences ({int(t['nodes_check_prefix_sequences'].sum())} sequences replayed, "
        f"prefixes of {int(t['nodes_check_prefix_units'].min())} to {int(t['nodes_check_prefix_units'].max())} units)", src)
    put("offline_optimum_nodes_choice_sequences_whole_streams",
        f"{int(t['nodes_choice_sequences'].min())} to {float(t['nodes_choice_sequences'].max()):.3g}", src)
    if above or bad or agree[0].sum() != agree[1].sum():
        raise ValueError(f"offline optimum in nodes: {above} pairs above a policy, {bad} disagreeing with the enumeration")
    for sc, g in list(t.groupby("scenario")) + [("all", t)]:
        b = f"offline_optimum_nodes_{sc}"
        for p in pols + ("offline_optimum",):
            put(f"{b}_{p}_total", int(g[f"nodes_{p}"].sum()), src)
        r = g["nodes_method"] / g["nodes_offline_optimum"]
        put(f"{b}_method_over_optimum_total", f"{g['nodes_method'].sum() / g['nodes_offline_optimum'].sum():.3f}", src)
        lo, hi = g.loc[r.idxmin()], g.loc[r.idxmax()]
        put(f"{b}_method_over_optimum_range", f"{r.min():.3f} ({lo['stream']}) to {r.max():.3f} ({hi['stream']})", src)
        put(f"{b}_method_equals_optimum", f"{int((g['nodes_method'] == g['nodes_offline_optimum']).sum())} of {len(g)}", src)
        for p in ("always_threshold", "fixed_lower_threshold"):
            put(f"{b}_{p}_over_optimum_total", f"{g[f'nodes_{p}'].sum() / g['nodes_offline_optimum'].sum():.3f}", src)
            rp = g[f"nodes_{p}"] / g["nodes_offline_optimum"]
            lo_p, hi_p = g.loc[rp.idxmin()], g.loc[rp.idxmax()]
            put(f"{b}_{p}_over_optimum_range", f"{rp.min():.3f} ({lo_p['stream']}) to {rp.max():.3f} ({hi_p['stream']})", src)
        # streams where the method visits more nodes than mining every rescan at the threshold
        put(f"{b}_method_above_always_threshold",
            f"{int((g['nodes_method'] > g['nodes_always_threshold']).sum())} of {len(g)} "
            f"(equal in {int((g['nodes_method'] == g['nodes_always_threshold']).sum())})", src)


BE_SWEEP = (1, 2, 3, 10, 20)


def break_even_window_sensitivity(put, out):
    """The break-even rule at absorption windows 1, 2, 3, 10 and 20 (arms Pre-HUSPM-Joint-be<n>)
    against the method (window 5), measured. Per scenario and database: the stream time, the mean
    over the repeats both have (SC2: repeats 0-2, SC5: repeat 0), summed over the streams (SC5 cells,
    SC6* seeds); the ratio to window 5; and, per run, the rescans and the rescans at UUT, to show
    how often runs of one arm on one stream took different decisions (the decisions depend on
    measured mine times)."""
    arms = {5: P, **{n: f"{P}-be{n}" for n in BE_SWEEP}}
    rows, paths = [], []
    for sc in ("SC2", "SC5", "SC6", "SC6D", "SC6B"):
        df = mf.load_scenario(sc, replicates=True, windows=True)
        if df is None:
            continue
        d = df[(df["iteration"] > 0) & df["algorithm"].isin(arms.values())]
        cell = (d["op_type"].astype(str).str.extract(r"^(SC5_K=\d+_strat=\w+)_")[0] if sc == "SC5"
                else pd.Series("", index=d.index))
        d = d.assign(cell=cell.fillna(""), seed=d["replicate"].str.extract(r"^s(\d+)")[0],
                     rep=d["replicate"].str.extract(r"r(\d+)$")[0])
        if not d["finished"].all():
            raise ValueError(f"{sc}: unfinished rows among the window arms; the sensitivity table needs complete runs")
        if sc in ("SC2", "SC5"):
            d = d[d["rep"].isin({"SC2": ["0", "1", "2"], "SC5": ["0"]}[sc])]
        run = d.groupby(["algorithm", "dataset", "cell", "seed", "rep"]).agg(
            ms=("runtime_ms", "sum"), rescans=("rescan_count", "max"), at_uut=("rescans_at_uut", "max")).reset_index()
        for (a, db, c, s), g in run.groupby(["algorithm", "dataset", "cell", "seed"]):
            paths.append(dict(scenario=sc, algorithm=a, dataset=db, runs=len(g),
                              decisions=len(set(zip(g["rescans"], g["at_uut"])))))
        stream = run.groupby(["algorithm", "dataset", "cell", "seed"])["ms"].mean().reset_index()
        for db, g in stream.groupby("dataset"):
            tot = {w: float(g[g["algorithm"] == a]["ms"].sum()) / 1000 for w, a in arms.items()}
            n = {w: int((g["algorithm"] == a).sum()) for w, a in arms.items()}
            if len(set(n.values())) != 1:
                raise ValueError(f"{sc} {db}: the window arms cover different streams: {n}")
            for w in arms:
                rows.append(dict(scenario=sc, dataset=db, window=w, streams=n[w], time_s=tot[w],
                                 over_window5=tot[w] / tot[5]))
    t = pd.DataFrame(rows)
    mf.write_csv(t, os.path.join(out, "table_break_even_window_sensitivity.csv"))
    src = "table_break_even_window_sensitivity.csv"
    tot = t.groupby(["scenario", "window"])["time_s"].sum().unstack()
    names = {"SC2": "SC2", "SC5": "SC5", "SC6": "SC6", "SC6D": "SC6-D", "SC6B": "SC6-B"}
    head = " & ".join(f"$m={w}$" for w in BE_SWEEP)
    body = "\n".join(f"{names[sc]} & " + " & ".join(f"{tot.loc[sc, w] / tot.loc[sc, 5]:.3f}" for w in BE_SWEEP) + " \\\\"
                     for sc in ("SC2", "SC5", "SC6", "SC6D", "SC6B") if sc in tot.index)
    tex = ("\\begin{table}[htbp]\\centering\n"
           "\\caption{Total runtime at $m$ over that at $m=5$}\\label{tab:be_window}\n"
           "\\begin{tabular*}{\\textwidth}{@{\\extracolsep\\fill}l" + "r" * len(BE_SWEEP) + "}\\toprule\n"
           f"Scenario & {head} \\\\\\midrule\n{body}\n\\bottomrule\\end{{tabular*}}\n\\end{{table}}\n")
    open(os.path.join(out, "table_break_even_window.tex"), "w", encoding="utf-8").write(tex)
    for r in t[t["window"] != 5].itertuples():
        put(f"{r.scenario}_{r.dataset}_break_even_window_{r.window}_over_window5", f"{r.over_window5:.3f}", src)
    s = t.groupby(["scenario", "window"])["time_s"].sum().unstack()
    for sc, r in s.iterrows():
        for w in BE_SWEEP:
            put(f"{sc}_break_even_window_{w}_total_over_window5", f"{r[w] / r[5]:.3f}", src)
        mid = [r[w] / r[5] for w in (2, 3, 10)]
        put(f"{sc}_break_even_windows_2_to_10_total_over_window5", f"{min(mid):.3f} to {max(mid):.3f}", src)
    # the same over the scenarios of the table: the smallest and the largest total at m = 2, 3, 10
    mids = [r[w] / r[5] for _, r in s.iterrows() for w in (2, 3, 10)]
    put("break_even_window_2_to_10_total_min", f"{min(mids):.3f}", src)
    put("break_even_window_2_to_10_total_max", f"{max(mids):.3f}", src)
    g = t[t["window"] != 5]
    for w, h in g.groupby("window"):
        m = h.loc[h["over_window5"].idxmax()]
        put(f"break_even_window_{w}_slowest_group", f"{m.scenario} {m.dataset}: {m.over_window5:.3f}", src)
    p = pd.DataFrame(paths)
    multi = p[p["runs"] > 1]
    put("SC2_break_even_streams_with_runs_on_different_decisions",
        f"{int((multi['decisions'] > 1).sum())}/{len(multi)}", src)
    put("SC2_method_streams_with_runs_on_different_decisions",
        f"{int((multi[multi['algorithm'] == P]['decisions'] > 1).sum())}/{int((multi['algorithm'] == P).sum())}", src)
    return t


SAME_SESSION = os.path.join("results-probe", "same-session", "SC2-PC-THAI-2026-10-30")
ONE_JVM = os.path.join("results-probe", "remine-instance-overhead", "SIGN-PC-THAI", "console.txt")


def identical_search_keys(put, out):
    """SC2: the streams on which the method and remining at the threshold (Remine-own-UUT) explore the
    same nodes at every increment, so make the same search, and the ratio of their times there and on
    the other streams (mean over the runs). Then two probes on the measurement machine, keys named
    probe_: the same two arms timed in one session, and on SIGN remining on a fresh or a reused
    instance against the method in one JVM, which separates the search from the way each JVM compiles it.
    Remine-own-UUT here is the arm that reuses the per-sequence state, not the rival read from its
    rebuild arm: it is the control that makes the method's search, so the time ratio measures how
    differently two JVMs compile that search (make_figures.load_scenario, rivals=False)."""
    d = mf.load_scenario("SC2", replicates=True, rivals=False)
    d = d[d["iteration"] > 0]
    rows = []
    for db, g in d.groupby("dataset"):
        m, r = g[g["algorithm"] == P], g[g["algorithm"] == OWN_UUT]
        if not len(m) or not len(r):
            continue
        first = lambda x: x[x["replicate"] == sorted(x["replicate"].unique())[0]].set_index("iteration")["explored_nodes"]
        nm, nr = first(m), first(r)
        same = int((nm == nr.reindex(nm.index)).sum())
        tm = float(m.groupby("replicate")["runtime_ms"].sum().mean()) / 1000
        tr = float(r.groupby("replicate")["runtime_ms"].sum().mean()) / 1000
        rows.append(dict(dataset=db, increments=len(nm), same_nodes=same, method_s=tm, remine_uut_s=tr,
                         remine_uut_over_method=tr / tm, identical=same == len(nm)))
    t = pd.DataFrame(rows)
    mf.write_csv(t, os.path.join(out, "table_SC2_identical_search.csv"))
    src = "table_SC2_identical_search.csv"
    ident, absorb = t[t["identical"]], t[~t["identical"]]
    put("SC2_identical_search_streams", f"{len(ident)}/{len(t)} ({', '.join(sorted(ident['dataset']))})", src)
    if len(ident):
        put("SC2_identical_search_remine_uut_over_method_range",
            f"{ident['remine_uut_over_method'].min():.3f} to {ident['remine_uut_over_method'].max():.3f}", src)
    put("SC2_absorbing_streams_remine_uut_over_method",
        "; ".join(f"{r.dataset} {r.remine_uut_over_method:.3f}" for r in absorb.sort_values("dataset").itertuples()), src)
    for r in t.itertuples():
        put(f"SC2_{r.dataset}_same_nodes_as_remine_uut", f"{r.same_nodes} of {r.increments}", src)
    # SIGN, by segment of the stream: a steady ratio rules out warm-up
    g = d[d["dataset"] == "SIGN"]
    if len(g):
        m = g[g["algorithm"] == P].groupby("iteration")["runtime_ms"].mean()
        r = g[g["algorithm"] == OWN_UUT].groupby("iteration")["runtime_ms"].mean()
        segs = [(6, 10), (11, 25), (26, 50), (51, 100)]
        q = [float(r.loc[a:b].sum() / m.loc[a:b].sum()) for a, b in segs]
        put("SC2_SIGN_remine_uut_over_method_increments_6_to_100", f"{min(q):.3f} to {max(q):.3f}", src)
        put("SC2_SIGN_remine_uut_over_method_increments_1_to_5", f"{float(r.loc[1:5].sum() / m.loc[1:5].sum()):.3f}", src)
    # probe: the two arms in one session (one run each)
    ss = os.path.join(mf.REPO_DIR, SAME_SESSION)
    if not os.path.isdir(ss):
        raise FileNotFoundError(f"{ss}: the same-session probe the probe_ keys are read from is missing")
    psrc = SAME_SESSION + " (probe)"
    for db in sorted(os.listdir(ss)):
        if not os.path.isdir(os.path.join(ss, db)):
            continue
        tot = {}
        for a in (P, OWN_UUT):
            f = glob.glob(os.path.join(ss, db, a, "*.csv"))
            x = pd.read_csv(f[0])
            tot[a] = float(x[x["iteration"] > 0]["runtime_ms"].sum())
        put(f"probe_same_session_SC2_{db}_remine_uut_over_method", f"{tot[OWN_UUT] / tot[P]:.3f}", psrc)
    # probe: one JVM on SIGN
    oj = os.path.join(mf.REPO_DIR, ONE_JVM)
    if not os.path.exists(oj):
        raise FileNotFoundError(f"{oj}: the one-JVM probe the probe_ keys are read from is missing")
    import re as _re
    last = [l for l in open(oj, encoding="utf-8") if l.startswith("over ")]
    mm = _re.search(r"FRESH ([\d.]+) ms, REUSED ([\d.]+) ms, METHOD ([\d.]+) ms.*nodes equal: (\w+)", last[-1])
    if not mm:
        raise ValueError(f"{oj}: no summary line")
    fr, re_, me = (float(mm.group(i)) / 1000 for i in (1, 2, 3))
    osrc = ONE_JVM + " (probe)"
    put("probe_one_jvm_SIGN_remine_fresh_s", f"{fr:.2f}", osrc)
    put("probe_one_jvm_SIGN_remine_reused_s", f"{re_:.2f}", osrc)
    put("probe_one_jvm_SIGN_method_s", f"{me:.2f}", osrc)
    put("probe_one_jvm_SIGN_spread_pct", f"{100 * (max(fr, re_, me) / min(fr, re_, me) - 1):.1f}", osrc)
    put("probe_one_jvm_SIGN_nodes_equal", mm.group(4), osrc)
    return t


def _fresh_table(out, name):
    """A table this run wrote: refuses one left over from an earlier run, which would be read as if new."""
    path = os.path.join(out, name)
    if not os.path.exists(path) or os.path.getmtime(path) < _STARTED:
        raise FileNotFoundError(f"{path}: not written by this run; the comparison classes would read an old table")
    return pd.read_csv(path)


def tie_band(out):
    """The tie band b and the ratios it comes from: the largest time ratio, either way, between the
    method and Remine-UUT on the SC2 streams where both make the same search at every increment."""
    identical = _fresh_table(out, "table_SC2_identical_search.csv")
    same = identical[identical["identical"]]["remine_uut_over_method"]
    if not len(same):
        raise ValueError("no stream with the same search: the tie band cannot be measured")
    return float(np.exp(np.abs(np.log(same)).max())), same


AA_TREE = os.environ.get("AA_TREE", os.path.join(mf.DATA_DIR, "campaign-aa"))
_AA_CACHE = {}


def aa_band():
    """The tie band of the A/A runs (docs/aa-tie-band.md, analysis/aa_band.py): a dict with r, the pair
    counts and the percentiles, or None while no pair of the A/A tree has both runs."""
    if AA_TREE in _AA_CACHE:
        return _AA_CACHE[AA_TREE]
    import aa_band as aa
    b = None
    if os.path.isdir(AA_TREE):
        t = aa.pairs(aa.run_totals(AA_TREE))
        b = aa.band(t)
        if b is not None:
            b["of"] = len(t)
    _AA_CACHE[AA_TREE] = b
    return b


def aa_classes(put, fam, ratios, old, src, transitions, groups=None):
    """Classes of one family under the A/A band, in the format of classes_<family>, and the changes of
    class against the band in use, counted into transitions. With the groups, also the lists and ranges
    of classes_<family>_<wins|ties|losses>[_range[_first_over_second]] under classes_aa_."""
    b = aa_band()
    r = b["r"]
    new = ["win" if x > r else ("loss" if x < 1 / r else "tie") for x in ratios]
    w, lo = new.count("win"), new.count("loss")
    put(f"classes_aa_{fam}", f"wins {w}, ties {len(new) - w - lo}, losses {lo} of {len(new)}", src)
    for a, c in zip(old, new):
        if a != c:
            transitions[(fam, a, c)] = transitions.get((fam, a, c), 0) + 1
    if groups is None:
        return
    for c_, word in (("tie", "ties"), ("win", "wins"), ("loss", "losses")):
        h = [(g, x) for g, x, k in zip(groups, ratios, new) if k == c_]
        if h:
            put(f"classes_aa_{fam}_{word}", "; ".join(f"{g} {x:.3f}" for g, x in h), src)
        if h and c_ != "tie":
            xs = [x for _, x in h]
            put(f"classes_aa_{fam}_{word}_range", f"{min(xs):.3f} to {max(xs):.3f}", src)
            put(f"classes_aa_{fam}_{word}_range_first_over_second", f"{1 / max(xs):.3f} to {1 / min(xs):.3f}", src)


def comparison_classes(put, out):
    """Every comparison the text draws on, classified as a win, a tie or a loss of the first arm against
    the second, with a tie band measured rather than chosen: two arms that make the same search at every
    increment (SC2, `identical`) still differ by up to a factor b in time, because each runs in its own
    JVM and is compiled differently, so any ratio within [1/b, b] is a tie. ratio = time of the second
    arm over time of the first; above b the first arm wins."""
    b, same = tie_band(out)
    identical = _fresh_table(out, "table_SC2_identical_search.csv")
    put("jit_tie_band", f"{1 / b:.3f} to {b:.3f} (largest time ratio between two arms making the same search, "
        f"{len(same)} SC2 streams)", "table_SC2_identical_search.csv")
    cls = lambda r: "win" if r > b else ("loss" if r < 1 / b else "tie")
    rows = []

    def add(family, group, first, second, ratio):
        RATIO_POINT[(family, group)] = float(ratio)   # unrounded, for summary_ratio_intervals
        rows.append(dict(family=family, group=group, first=first, second=second, ratio=ratio, cls=cls(ratio)))

    inf = _fresh_table(out, "table_SC2_inference.csv")
    for r in inf.itertuples():
        add(f"SC2_method_vs_{r.arm}", r.dataset, P, r.arm, r.ratio)
    # Remine-UUT-R, the arm that makes the method's search: by construction a tie where the search is
    # identical (the band is the largest of those ratios)
    for r in identical.itertuples():
        add(f"SC2_method_vs_{OWN_UUT_REUSE}", r.dataset, P, OWN_UUT_REUSE, r.remine_uut_over_method)
    comp = inf[inf["competitor"] & (inf["arm"] != OWN_UUT)]
    for db, g in comp.groupby("dataset"):
        m = g.loc[g["ratio"].idxmin()]
        add("SC2_method_vs_closest_published_or_remine_below", db, P, m.arm, m.ratio)
    sc5 = _fresh_table(out, "table_SC5_cells.csv")
    for r in sc5.itertuples():
        add("SC5_method_vs_closest", f"{r.dataset} K={r.K} {r.shape}", P, r.closest, r.closest_over_proposal)
        if pd.notna(r.reuse_over_proposal):
            add(f"SC5_method_vs_{OWN_UUT_REUSE}", f"{r.dataset} K={r.K} {r.shape}", P, OWN_UUT_REUSE, r.reuse_over_proposal)
    sh = _fresh_table(out, "table_SC6_shares.csv")
    for r in sh.itertuples():
        arm = REM if r.against == "remine" else OWN_UUT
        add(f"mixed_method_vs_{arm}", f"{r.scenario} {r.dataset}", P, arm, 100 / r.share_pct)
        add(f"mixed_modification_vs_{arm}", f"{r.scenario} {r.dataset}", P, arm, 100 / r.modification_share_pct)
    # the mixed streams, pooled over the seeds like the shares above: the window rule at w=5 (whose
    # family read the mean of the per-seed ratios until 2026-10-30), and every arm and kind of operation
    po = _fresh_table(out, "table_SC6_pooled.csv")
    for r in po.itertuples():
        if r.kind == "stream" and r.arm == "window5":
            add("mixed_method_vs_window5", f"{r.scenario} {r.dataset}", P, mf.window_arm(5), r.arm_over_proposal)
        add(f"mixed_pooled_{r.kind}_vs_{r.arm}", f"{r.scenario} {r.dataset}", P, r.arm, r.arm_over_proposal)
    st = _fresh_table(out, "table_static_joint_miner_uut.csv")
    for _, r in st[st["scenario"].isin(["SC1", "SC3"])].iterrows():   # names hold '-': by name
        g = f"{r['dataset']} {r['su']:g}"
        for other in ("HUSP-ULL", "HUSP-SP"):
            jm = float(r[f"{other}_over_jm"])
            add(f"{r['scenario']}_miner_at_threshold_vs_{other}", g, "Joint-miner@UUT", other, jm)
            add(f"{r['scenario']}_method_vs_{other}", g, P, other, jm / float(r["proposal_over_jm"]))
    # The same pairs on the first mine of a virtual machine, before any warm-up: the static runs of the
    # campaign trees measured without it (analysis/warmup_effect.py reads them from git), mean over runs.
    cold = pd.read_csv(os.path.join(WARMUP_EFFECT, "warmup_effect.csv"))
    for sc in ("SC1", "SC3"):
        g_sc = cold[cold["scenario"] == sc]
        expected = st[st["scenario"] == sc]
        cells, runs = 0, []
        for (d, op), g in g_sc.groupby(["dataset", "op_type"]):
            tm = dict(zip(g["algorithm"], g["cold_ms"]))
            rn = dict(zip(g["algorithm"], g["runs_cold"]))
            if not all(a in tm for a in (AT_UUT, P, "HUSP-ULL", "HUSP-SP")):
                continue
            cells += 1
            runs += [int(rn[a]) for a in (AT_UUT, P, "HUSP-ULL", "HUSP-SP")]
            grp = f"{d} {float(op.split('=')[1]):g}"
            for other in ("HUSP-ULL", "HUSP-SP"):
                add(f"{sc}_cold_miner_at_threshold_vs_{other}", grp, "Joint-miner@UUT", other, tm[other] / tm[AT_UUT])
                add(f"{sc}_cold_method_vs_{other}", grp, P, other, tm[other] / tm[P])
        put(f"{sc}_cold_cells", f"{cells} of {len(expected)}", "static-warmup-effect/warmup_effect.csv")
        if runs:
            put(f"{sc}_cold_runs_per_cell", f"{min(runs)} to {max(runs)}" if min(runs) != max(runs) else str(runs[0]),
                "static-warmup-effect/warmup_effect.csv")
    s7 = _fresh_table(out, "table_SC7_static.csv")
    for db, g in s7.groupby("dataset"):
        full = g[g["variant"] == "Full"]["runtime_s"]
        for v, fam in (("-IUB", "SC7_full_vs_no_node_check"), ("-IPS", "SC7_full_vs_no_item_pruning")):
            x = g[g["variant"] == v]["runtime_s"]
            if len(full) and len(x):
                add(fam, db, P, P + {"-IUB": "-no-IUB", "-IPS": "-no-IPS"}[v], float(x.iloc[0]) / float(full.iloc[0]))
    win = _fresh_table(out, "table_SC2_window.csv")
    for db, g in win.groupby("dataset"):
        m = inf[inf["dataset"] == db]["method_s"]
        if len(m):
            best = g.loc[g["time_s"].idxmin()]
            add("SC2_method_vs_best_window", db, P, mf.window_arm(int(best["window"])), float(best["time_s"]) / float(m.iloc[0]))
    c = pd.DataFrame(rows)
    mf.write_csv(c, os.path.join(out, "table_comparison_classes.csv"))
    src = "table_comparison_classes.csv"
    # the same counts under two other tie bands, [1/1.05, 1.05] and [1/1.10, 1.10], on the same ratios
    for fam, g in c.groupby("family"):
        for band in (1.05, 1.10):
            w = int((g["ratio"] > band).sum()); lo = int((g["ratio"] < 1 / band).sum())
            put(f"classes_{fam}_band_{band:.2f}", f"wins {w}, ties {len(g) - w - lo}, losses {lo} of {len(g)}", src)
    for fam, g in c.groupby("family"):
        n = g["cls"].value_counts()
        put(f"classes_{fam}", f"wins {int(n.get('win', 0))}, ties {int(n.get('tie', 0))}, losses {int(n.get('loss', 0))} "
            f"of {len(g)}", src)
        for c_, word in (("tie", "ties"), ("win", "wins"), ("loss", "losses")):
            h = g[g["cls"] == c_]
            if len(h):
                put(f"classes_{fam}_{word}", "; ".join(f"{x.group} {x.ratio:.3f}" for x in h.itertuples()), src)
            if len(h) and c_ != "tie":
                # the ratio (second arm over first) and its inverse (first over second) over these groups
                put(f"classes_{fam}_{word}_range", f"{h['ratio'].min():.3f} to {h['ratio'].max():.3f}", src)
                put(f"classes_{fam}_{word}_range_first_over_second",
                    f"{1 / h['ratio'].max():.3f} to {1 / h['ratio'].min():.3f}", src)
    # The same comparisons under the band of the A/A runs (docs/aa-tie-band.md), with the band in use kept
    aa = aa_band()
    if aa is None:
        print(f"[not written] aa_tie_band, classes_aa_*: no pair with both runs under {AA_TREE}")
    else:
        put("aa_tie_band", f"{1 / aa['r']:.3f} to {aa['r']:.3f} (largest time ratio between two runs of the method, "
            f"{aa['pairs']} pairs)", "table_aa_pairs.csv")
        put("aa_tie_band_pairs", f"{aa['pairs']} of {aa['of']}", "table_aa_pairs.csv")
        put("aa_tie_band_pairs_count", aa["pairs"], "table_aa_pairs.csv")
        put("aa_q_p95", f"{aa['p95']:.3f}", "table_aa_pairs.csv")
        put("aa_q_p99", f"{aa['p99']:.3f}", "table_aa_pairs.csv")
        put("aa_q_largest_per_stream", "; ".join(f"{d} {v:.3f}" for d, v in aa["per_stream"].items()), "table_aa_pairs.csv")
        top = max(aa["per_stream"], key=aa["per_stream"].get)
        put("aa_q_largest_stream", top, "table_aa_pairs.csv")
        put("aa_q_largest_other_streams", f"{max(v for d, v in aa['per_stream'].items() if d != top):.3f}", "table_aa_pairs.csv")
        trans = {}
        for fam, g in c.groupby("family"):
            aa_classes(put, fam, g["ratio"].tolist(), g["cls"].tolist(), src, trans, groups=g["group"].tolist())
        AA_TRANSITIONS.update(trans)
    return c, b


AA_TRANSITIONS = {}


def aa_transition_keys(put, src):
    """Changes of class under the A/A band: over every comparison of table_comparison_classes and the
    joint rule against PIHUP-MOD, by direction, and the timed rows of the summary table whose counts change."""
    tot = {}
    for (fam, a, c), n in AA_TRANSITIONS.items():
        tot[(a, c)] = tot.get((a, c), 0) + n
    put("aa_changed_comparisons", sum(tot.values()), src)
    put("aa_changed_by_direction", "; ".join(f"{a} to {c} {n}" for (a, c), n in sorted(tot.items())) or "none", src)
    fams = sorted({f for f, _, _ in AA_TRANSITIONS if f in SUMMARY_TIMED_FAMILIES})
    put("aa_changed_summary_families", "; ".join(
        f"{f}: " + ", ".join(f"{a} to {c} {n}" for (g, a, c), n in sorted(AA_TRANSITIONS.items()) if g == f)
        for f in fams) or "none", src)


def _mixed_seed_totals(sc, arms):
    """(dataset, arm) -> {seed: time in s over the stream's operations} for the seeds where the arm
    finished every operation, read as mixed_pooled reads them (Remine-own-UUT is the rival, read from
    its rebuild arm; OWN_UUT_REUSE the arm directory Remine-own-UUT)."""
    df = mf.load_scenario(sc, replicates=True, windows=True)
    keep = mf.load_scenario(sc, replicates=True, rivals=False)
    if df is None or keep is None:
        return {}
    df = pd.concat([df, keep[keep["algorithm"] == OWN_UUT].assign(algorithm=OWN_UUT_REUSE)], ignore_index=True)
    ops = df[~df["op_type"].astype(str).str.contains("INIT") & df["op_type"].astype(str).str.contains("SC6_")]
    res = {}
    for (d, a, r), g in ops[ops["algorithm"].isin(arms)].groupby(["dataset", "algorithm", "replicate"]):
        if g["finished"].all():
            res.setdefault((d, a), {})[r] = (len(g), float(g["runtime_ms"].sum()) / 1000)
    return res


def bootstrap_remine_uut(put, out):
    """95% percentile bootstrap intervals (BOOTSTRAP_RESAMPLES resamples, BOOTSTRAP_SEED) of the time
    of remining at the threshold over the method's, for every comparison the classes draw with the two
    remining arms at the threshold, Remine-UUT (rebuilds the per-sequence data inside the clock) and
    Remine-UUT-R (OWN_UUT_REUSE, reuses it): SC2, one comparison per stream, and the mixed streams, one
    per scenario and database. SC2: the runs of the two arms are resampled independently
    (bootstrap_ratio, as table_SC2_inference). Mixed: the seeds are resampled in pairs, since a seed
    gives both arms the same stream, and the ratio is the arm's time summed over the drawn seeds over
    the method's, the pooled ratio of mixed_pooled. Each point ratio must equal the one the classes
    read. Writes table_bootstrap_remine_uut.csv; keys count, per class of the comparison, the
    intervals that leave out 1."""
    c = _fresh_table(out, "table_comparison_classes.csv")
    src = "table_bootstrap_remine_uut.csv"
    rows = []
    # SC2: per-run totals of the method, the rival (rebuild) and the reuse arm
    T = _sc2_run_totals()
    keep = mf.load_scenario("SC2", replicates=True, rivals=False)
    R = {k: v for k, v in _run_totals(keep[mf.is_inc(keep)], ["dataset"]).items() if v}
    for fam, arm, runs in ((f"SC2_method_vs_{OWN_UUT}", OWN_UUT, lambda d: T.get((d, OWN_UUT))),
                           (f"SC2_method_vs_{OWN_UUT_REUSE}", OWN_UUT_REUSE, lambda d: R.get((d, OWN_UUT)))):
        for r in c[c["family"] == fam].itertuples():
            q, p = runs(r.group), T.get((r.group, P))
            if not q or not p:
                raise ValueError(f"{fam} {r.group}: no runs to resample")
            if abs(np.mean(q) / np.mean(p) - r.ratio) > 0.0005 + 1e-9:   # the classes table holds 3 decimals
                raise ValueError(f"{fam} {r.group}: ratio {np.mean(q) / np.mean(p)} from the runs, {r.ratio} in the classes")
            lo, hi = bootstrap_ratio(q, p)
            rows.append(dict(setting="SC2", family=fam, group=r.group, arm=arm, cls=r.cls, ratio=np.mean(q) / np.mean(p),
                             ci_low=lo, ci_high=hi, units=f"{len(q)} and {len(p)} runs"))
    # mixed: seeds in pairs
    for sc in ("SC6", "SC6D", "SC6B"):
        S = _mixed_seed_totals(sc, [P, OWN_UUT, OWN_UUT_REUSE])
        for fam, arm in (("mixed_pooled_stream_vs_Remine-UUT", OWN_UUT), ("mixed_pooled_stream_vs_Remine-UUT-reuse", OWN_UUT_REUSE)):
            for r in c[(c["family"] == fam) & c["group"].str.startswith(sc + " ")].itertuples():
                d = r.group.split(" ", 1)[1]
                a, p = S.get((d, arm), {}), S.get((d, P), {})
                seeds = sorted(k for k in a.keys() & p.keys() if a[k][0] == p[k][0])
                if not seeds:
                    raise ValueError(f"{fam} {r.group}: no seed where both arms finished")
                ta, tp = np.array([a[k][1] for k in seeds]), np.array([p[k][1] for k in seeds])
                if abs(ta.sum() / tp.sum() - r.ratio) > 0.0005 + 1e-9:
                    raise ValueError(f"{fam} {r.group}: pooled ratio {ta.sum() / tp.sum()} from the seeds, {r.ratio} in the classes")
                rng = np.random.default_rng(BOOTSTRAP_SEED)
                idx = rng.integers(0, len(seeds), size=(BOOTSTRAP_RESAMPLES, len(seeds)))
                lo, hi = np.percentile(ta[idx].sum(axis=1) / tp[idx].sum(axis=1), [2.5, 97.5])
                rows.append(dict(setting="mixed", family=fam, group=r.group, arm=arm, cls=r.cls, ratio=ta.sum() / tp.sum(),
                                 ci_low=float(lo), ci_high=float(hi), units=f"{len(seeds)} seeds"))
    t = pd.DataFrame(rows)
    t["excludes_one"] = (t["ci_low"] > 1) | (t["ci_high"] < 1)
    mf.write_csv(t, os.path.join(out, src))
    name = {OWN_UUT: "Remine-UUT", OWN_UUT_REUSE: "Remine-UUT-R"}
    put("bootstrap_remine_UUT_comparisons", f"{len(t)} ({int((t['setting'] == 'SC2').sum())} SC2, "
        f"{int((t['setting'] == 'mixed').sum())} mixed)", src)
    put("bootstrap_remine_UUT_resamples", BOOTSTRAP_RESAMPLES, src)
    put("bootstrap_remine_UUT_rng_seed", BOOTSTRAP_SEED, src)
    for cls, word in (("win", "wins"), ("tie", "ties"), ("loss", "losses")):
        h = t[t["cls"] == cls]
        put(f"bootstrap_remine_UUT_{word}_interval_excludes_one", f"{int(h['excludes_one'].sum())} of {len(h)}", src)
        for (setting, arm), g in h.groupby(["setting", "arm"]):
            put(f"bootstrap_remine_UUT_{setting}_{name[arm]}_{word}_interval_excludes_one",
                f"{int(g['excludes_one'].sum())} of {len(g)}", src)
        for flag, tag in ((True, "excluding_one"), (False, "including_one")):
            x = h[h["excludes_one"] == flag]
            if len(x):
                put(f"bootstrap_remine_UUT_{word}_{tag}", "; ".join(
                    f"{'SC2 ' if r.setting == 'SC2' else ''}{r.group} {name[r.arm]} {r.ratio:.3f} "
                    f"({r.ci_low:.3f} to {r.ci_high:.3f})" for r in x.itertuples()), src)
    # the same counts with the classes of the A/A band, on the unrounded ratios of the runs
    aa = aa_band()
    if aa is not None:
        ra = aa["r"]
        t2 = t.assign(cls=["win" if v > ra else ("loss" if v < 1 / ra else "tie") for v in t["ratio"]])
        for cls, word in (("win", "wins"), ("tie", "ties"), ("loss", "losses")):
            h = t2[t2["cls"] == cls]
            put(f"bootstrap_aa_remine_UUT_{word}_interval_excludes_one", f"{int(h['excludes_one'].sum())} of {len(h)}", src)
            for (setting, arm), g in h.groupby(["setting", "arm"]):
                put(f"bootstrap_aa_remine_UUT_{setting}_{name[arm]}_{word}_interval_excludes_one",
                    f"{int(g['excludes_one'].sum())} of {len(g)}", src)
            for flag, tag in ((True, "excluding_one"), (False, "including_one")):
                x = h[h["excludes_one"] == flag]
                if len(x):
                    put(f"bootstrap_aa_remine_UUT_{word}_{tag}", "; ".join(
                        f"{'SC2 ' if r.setting == 'SC2' else ''}{r.group} {name[r.arm]} {r.ratio:.3f} "
                        f"({r.ci_low:.3f} to {r.ci_high:.3f})" for r in x.itertuples()), src)
    return t


TOTAL_COUNTER = "Joint-rule+total-counter"
TOTAL_COUNTER_TREE = "campaign-total-counter"
TOTAL_COUNTER_CHECK = os.path.join("verify-joint", "husps-mixed-total-counter")


LONG_TOTAL_COUNTER_SCS = ("SC8", "SC8P", "SC9", "SC10", "SC10H")


def long_total_counter_keys(put, out, tree=None):
    """The rule of PIHUP-MOD (TOTAL_COUNTER) against the joint rule (FIXED), both at the fixed lower
    threshold, on the long streams: the two arms of each database run back to back in one campaign step of
    TOTAL_COUNTER_TREE (s0r0, three seeds per run), so their ratio is taken inside one session. Per stream:
    the time of each arm summed over the operations after the initial mine and over the seeds both finished,
    TOTAL_COUNTER over FIXED (the second runtime over the first, as the row of the short streams); its class
    by the A/A band; over the streams the geometric mean and a 95% bootstrap interval resampling the seeds in
    pairs. Writes table_total_counter_long.csv, which summary_tables reads for the PIHUP-MOD column of the
    long-stream table. A stream with one arm only, or an arm with an unfinished operation, stops the run."""
    tree = tree or os.path.join(mf.DATA_DIR, TOTAL_COUNTER_TREE)
    src = "table_total_counter_long.csv"
    per = {}
    for sc in LONG_TOTAL_COUNTER_SCS:
        for csv in sorted(glob.glob(os.path.join(tree, "s*r*", sc, "*", "*", f"{sc}_long.csv"))):
            arm_dir = os.path.dirname(csv)
            if not os.path.exists(os.path.join(arm_dir, "DONE")):
                continue
            f = pd.read_csv(csv)
            f.columns = [x.strip() for x in f.columns]
            f = f[~f["op_type"].astype(str).str.contains("INIT")]
            for (d, a, seed), g in f.groupby(["dataset", "algorithm", "seed"]):
                if a not in (FIXED, TOTAL_COUNTER):
                    continue
                if not (g["runtime_ms"] >= 0).all():
                    raise SystemExit(f"long total counter: {sc} {d} {a} seed {seed} has an unfinished operation")
                per[(sc, d, a, int(seed))] = (len(g), float(g["runtime_ms"].sum()) / 1000,
                                              int(g["rescan_count"].max()))
    path = os.path.join(out, src)
    streams = sorted({k[:2] for k in per})
    if not streams:
        for stale in (path, os.path.join(out, "table_total_counter_long_points.csv")):
            if os.path.exists(stale):
                os.remove(stale)
        print(f"[not written] LONG_*PIHUPMOD*, {src}: no finished arm in {os.path.relpath(tree, mf.REPO_DIR)}")
        return None
    aa = aa_band()
    if aa is None:
        raise SystemExit("long total counter: no A/A band")
    r_aa = aa["r"]
    rows, draws = [], []
    for sc, d in sorted(streams, key=lambda x: (LONG_TOTAL_COUNTER_SCS.index(x[0]), mf.ALL_DATASETS.index(x[1]))):
        fx = {k[3]: v for k, v in per.items() if k[:3] == (sc, d, FIXED)}
        tc = {k[3]: v for k, v in per.items() if k[:3] == (sc, d, TOTAL_COUNTER)}
        seeds = sorted(s for s in fx.keys() & tc.keys() if fx[s][0] == tc[s][0])
        if not seeds or len(seeds) != len(fx) or len(seeds) != len(tc):
            raise SystemExit(f"long total counter: {sc} {d}: (seed, operations) of {FIXED} "
                             f"{sorted((s, v[0]) for s, v in fx.items())}, of {TOTAL_COUNTER} "
                             f"{sorted((s, v[0]) for s, v in tc.items())}")
        q = np.asarray([tc[s][1] for s in seeds])
        p = np.asarray([fx[s][1] for s in seeds])
        ratio = float(q.sum() / p.sum())
        cls = "win" if ratio > r_aa else ("loss" if ratio < 1 / r_aa else "tie")
        rows.append(dict(scenario=sc, dataset=d, seeds=len(seeds), time_fixed_s=float(p.sum()),
                         time_total_s=float(q.sum()), time_ratio=ratio, cls=cls,
                         rescans_fixed=sum(fx[s][2] for s in seeds), rescans_total=sum(tc[s][2] for s in seeds)))
        if len(seeds) >= 2:
            idx = np.random.default_rng(BOOTSTRAP_SEED).integers(0, len(q), size=(BOOTSTRAP_RESAMPLES, len(q)))
            draws.append(np.log(q[idx].sum(axis=1) / p[idx].sum(axis=1)))
        else:
            draws.append(np.full(BOOTSTRAP_RESAMPLES, math.log(ratio)))
    t = pd.DataFrame(rows)
    mf.write_csv(t, path)
    write_points([("LONG_joint_rule_vs_PIHUPMOD", f"{x.scenario} {x.dataset}", x.time_ratio) for x in t.itertuples()],
                 out, "table_total_counter_long_points.csv")
    w, lo_ = int((t["cls"] == "win").sum()), int((t["cls"] == "loss").sum())
    put("classes_aa_LONG_joint_rule_vs_PIHUPMOD", f"wins {w}, ties {len(t) - w - lo_}, losses {lo_} of {len(t)}", src)
    k = "summary_ratio_LONG_joint_rule_vs_PIHUPMOD"
    c_lo, c_hi = np.percentile(np.exp(np.mean(draws, axis=0)), [2.5, 97.5])
    put(f"{k}_geomean", f"{float(np.exp(np.log(t['time_ratio']).mean())):.3f}", src)
    put(f"{k}_ci95", f"{c_lo:.3f} to {c_hi:.3f}", src)
    put(f"{k}_comparisons", len(t), src)
    put("LONG_PIHUPMOD_time_over_joint_range", f"{t['time_ratio'].min():.3f} to {t['time_ratio'].max():.3f}", src)
    put("LONG_PIHUPMOD_rescans_over_joint", f"{int(t['rescans_total'].sum())} and {int(t['rescans_fixed'].sum())}", src)
    put("LONG_PIHUPMOD_same_rescans_streams", f"{int((t['rescans_total'] == t['rescans_fixed']).sum())} of {len(t)}", src)
    if (t["rescans_fixed"] <= 0).any():
        raise SystemExit("long total counter: a stream where the joint rule never rescans has no rescan ratio")
    rr = t["rescans_total"] / t["rescans_fixed"]
    put("LONG_PIHUPMOD_rescans_over_joint_range", f"{rr.min():.3f} to {rr.max():.3f}", src)
    return t


def total_counter_keys(put, out):
    """The rescan rule with one counter for the whole database (TOTAL_COUNTER: the inserted utility in
    place of max_i A_i, a rule of the PIHUP-MOD kind) against the proposal at the fixed lower threshold
    (FIXED), on the mixed streams, per scenario and database. Rescans, a count that does not depend on
    the machine: from the pattern check (TOTAL_COUNTER_CHECK), which replays the five seeds of each
    stream for both arms; per combination the ratio of the rescans summed over the seeds. Time: from
    the tree TOTAL_COUNTER_TREE, where the two arms are measured side by side in one session on the
    measurement machine; per combination the ratio of the times summed over the seeds where both
    finished every operation, as the pooled ratios of mixed_pooled. Where both sources hold an arm,
    its rescans must agree. Writes table_total_counter.csv."""
    src = "table_total_counter.csv"
    chk = os.path.join(mf.DATA_DIR, TOTAL_COUNTER_CHECK)
    if not os.path.exists(os.path.join(chk, "run_meta.json")):
        print(f"[not written] mixed_PIHUPMOD_*: no finished record in results/{TOTAL_COUNTER_CHECK}")
        return None

    def rescans(frame):
        """(scenario, dataset, arm, seed) -> rescans over the stream (rescan_count is cumulative)."""
        g = frame[~frame["op_type"].astype(str).str.contains("INIT")]
        return g.groupby(["scenario", "dataset", "algorithm", "seed"])["rescan_count"].max().astype(int).to_dict()

    frames = []
    for sc in ("SC6", "SC6D", "SC6B"):
        f = pd.read_csv(os.path.join(chk, f"{sc}_idm_mixed.csv"))
        f.columns = [x.strip() for x in f.columns]
        frames.append(f.assign(scenario=sc))
    v = pd.concat(frames, ignore_index=True)
    rc = rescans(v[v["algorithm"].isin([FIXED, TOTAL_COUNTER])])
    rows = []
    for sc in ("SC6", "SC6D", "SC6B"):
        for d in [x for x in mf.ALL_DATASETS if (sc, x, FIXED) in {k[:3] for k in rc}]:
            seeds = sorted({k[3] for k in rc if k[:3] == (sc, d, FIXED)} & {k[3] for k in rc if k[:3] == (sc, d, TOTAL_COUNTER)})
            if not seeds:
                continue
            nf = sum(rc[(sc, d, FIXED, s)] for s in seeds)
            nt = sum(rc[(sc, d, TOTAL_COUNTER, s)] for s in seeds)
            rows.append(dict(scenario=sc, dataset=d, seeds_rescans=len(seeds), rescans_fixed=nf, rescans_total=nt,
                             rescans_ratio=nt / nf if nf else np.nan))
    t = pd.DataFrame(rows)
    # time, from the measurement machine's tree
    tree = os.path.join(mf.DATA_DIR, TOTAL_COUNTER_TREE)
    timed = []
    for csv in sorted(glob.glob(os.path.join(tree, "s*r*", "SC6*", "*", "*", "*.csv"))):
        arm_dir = os.path.dirname(csv)
        if not os.path.exists(os.path.join(arm_dir, "DONE")):
            continue
        f = pd.read_csv(csv)
        f.columns = [x.strip() for x in f.columns]
        timed.append(f.assign(scenario=os.path.basename(os.path.dirname(os.path.dirname(arm_dir))),
                              replicate=os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(arm_dir))))))
    t["seeds_time"], t["time_fixed_s"], t["time_total_s"], t["time_ratio"] = 0, np.nan, np.nan, np.nan
    if timed:
        m = pd.concat(timed, ignore_index=True)
        m = m[~m["op_type"].astype(str).str.contains("INIT")]
        m_rc = rescans(m)
        for k, n in m_rc.items():
            if k in rc and rc[k] != n:
                raise ValueError(f"total counter: rescans of {k} are {n} in {TOTAL_COUNTER_TREE} and {rc[k]} in the check")
        tot = {k: (len(g), bool((g["runtime_ms"] >= 0).all()), float(g["runtime_ms"].sum()) / 1000)
               for k, g in m.groupby(["scenario", "dataset", "algorithm", "replicate"])}
        for i, r in t.iterrows():
            fx = {k[3]: v for k, v in tot.items() if k[:3] == (r.scenario, r.dataset, FIXED) and v[1]}
            tc = {k[3]: v for k, v in tot.items() if k[:3] == (r.scenario, r.dataset, TOTAL_COUNTER) and v[1]}
            seeds = sorted(x for x in fx.keys() & tc.keys() if fx[x][0] == tc[x][0])
            if seeds:
                sf, st = sum(fx[x][2] for x in seeds), sum(tc[x][2] for x in seeds)
                t.loc[i, ["seeds_time", "time_fixed_s", "time_total_s", "time_ratio"]] = [len(seeds), sf, st, st / sf]
    mf.write_csv(t, os.path.join(out, src))
    where = lambda r: f"{r.scenario} {r.dataset}"
    rr = t.dropna(subset=["rescans_ratio"])
    if len(rr):
        lo, hi = rr.loc[rr["rescans_ratio"].idxmin()], rr.loc[rr["rescans_ratio"].idxmax()]
        put("mixed_PIHUPMOD_rescans_over_joint_range", f"{lo.rescans_ratio:.3f} ({where(lo)}) to {hi.rescans_ratio:.3f} ({where(hi)})", src)
        put("mixed_PIHUPMOD_rescans_combinations", f"{len(rr)} of {len(t)}", src)
        below = rr[rr["rescans_ratio"] < 1]
        put("mixed_PIHUPMOD_rescans_below_joint", f"{len(below)} of {len(rr)}" + (
            " (" + "; ".join(f"{where(r)} {r.rescans_ratio:.3f}" for r in below.itertuples()) + ")" if len(below) else ""), src)
    if (t["rescans_fixed"] == 0).any():
        put("mixed_PIHUPMOD_rescans_fixed_zero", "; ".join(where(r) for r in t[t["rescans_fixed"] == 0].itertuples()), src)
    tt = t.dropna(subset=["time_ratio"])
    if not len(tt):
        print(f"[not written] mixed_PIHUPMOD_time_over_joint_range, mixed_PIHUPMOD_combinations: "
              f"no finished pair of arms in results/{TOTAL_COUNTER_TREE}")
        return t
    lo, hi = tt.loc[tt["time_ratio"].idxmin()], tt.loc[tt["time_ratio"].idxmax()]
    put("mixed_PIHUPMOD_time_over_joint_range", f"{lo.time_ratio:.3f} ({where(lo)}) to {hi.time_ratio:.3f} ({where(hi)})", src)
    put("mixed_PIHUPMOD_combinations", len(tt), src)
    # the same classes as every other comparison: the joint rule first, a win when the total-counter
    # rule takes more than the tie band times its time
    b, _ = tie_band(out)
    cls = lambda x: "win" if x > b else ("loss" if x < 1 / b else "tie")
    c = tt["time_ratio"].map(cls)
    for r in tt.itertuples():
        RATIO_POINT[("mixed_joint_rule_vs_PIHUPMOD", where(r))] = float(r.time_ratio)   # unrounded
    if aa_band() is not None:
        trans = {}
        aa_classes(put, "mixed_joint_rule_vs_PIHUPMOD", tt["time_ratio"].tolist(), c.tolist(), src, trans,
                   groups=[where(r) for r in tt.itertuples()])
        AA_TRANSITIONS.update(trans)
    put("classes_mixed_joint_rule_vs_PIHUPMOD", f"wins {int((c == 'win').sum())}, ties {int((c == 'tie').sum())}, "
        f"losses {int((c == 'loss').sum())} of {len(tt)}", src)
    for word, k in (("wins", "win"), ("ties", "tie"), ("losses", "loss")):
        h = tt[c == k]
        if len(h):
            put(f"classes_mixed_joint_rule_vs_PIHUPMOD_{word}", "; ".join(f"{where(r)} {r.time_ratio:.3f}" for r in h.itertuples()), src)
    same = tt[tt["rescans_total"] == tt["rescans_fixed"]]
    if len(same):
        put("mixed_PIHUPMOD_time_over_joint_range_same_rescans",
            f"{same['time_ratio'].min():.3f} to {same['time_ratio'].max():.3f} ({len(same)} combinations)", src)
    put("mixed_PIHUPMOD_time_seeds", f"{int(tt['seeds_time'].min())} to {int(tt['seeds_time'].max())}"
        if tt["seeds_time"].min() != tt["seeds_time"].max() else str(int(tt["seeds_time"].iloc[0])), src)
    return t


def _newest(rel):
    """The newest dated record under results-invariant/<rel>, or None."""
    base = os.path.join(mf.REPO_DIR, "results-invariant", rel)
    dirs = sorted(d for d in glob.glob(os.path.join(base, "*")) if os.path.exists(os.path.join(d, "run_meta.json")))
    return dirs[-1] if dirs else None


def counted_record_keys(put):
    """Counts read from records that replay or describe the data already measured, without a new
    measurement: which half of a modification makes it rescan (analysis/modification_halves.py), the
    small databases of the exhaustive enumeration check (verify.ExhaustiveDbStats, rebuilt from the
    seed of the record ips-random), and the offline optimum in explored nodes on the long streams
    (analysis/offline_optimum_long.sh)."""
    d = _newest("modification-halves")
    if d is None:
        print("[not written] modification_halves_*: no record")
    else:
        t = pd.read_csv(os.path.join(d, "modification_halves.csv"))
        src = os.path.relpath(os.path.join(d, "modification_halves.csv"), mf.REPO_DIR).replace(os.sep, "/")
        ag = t["replay_agrees"].str.split("/", expand=True).astype(int)
        if (ag[0] != ag[1]).any():
            raise ValueError(f"{src}: the replay disagrees with the measured rescans")
        put("modification_halves_rescanned", f"{int(t['modifications_rescanned'].sum())} of {int(t['modifications'].sum())}", src)
        put("modification_halves_deletion_only", int(t["rescan_by_deletion_half_only"].sum()), src)
        put("modification_halves_whole_only", int(t["rescan_by_whole_unit_only"].sum()), src)
        put("modification_halves_both", int(t["rescan_by_both"].sum()), src)
        put("modification_halves_streams", f"{len(t)} ({', '.join(sorted({x.split()[0] for x in t['stream']}))})", src)
    d = _newest("exhaustive-db-stats")
    if d is None:
        print("[not written] exh_*: no record")
    else:
        line = open(os.path.join(d, "console.txt"), encoding="utf-8").read()
        src = os.path.relpath(os.path.join(d, "console.txt"), mf.REPO_DIR).replace(os.sep, "/")
        g = lambda k: re.search(k + r"=([\d.]+(?:\.\.\d+)?)", line).group(1)
        # the record describes the databases of the check the paper reads: same number and seed
        ips = _console("ips-random") or ""
        m = re.search(r"random trials=(\d+) seed=(\d+) sequences=(\d+)", ips)
        if not m or (m.group(1), m.group(2), m.group(3)) != (g("databases"), g("seed"), g("sequences")):
            raise ValueError(f"{src}: does not describe the databases of ips-random ({m.groups() if m else None})")
        lo, hi = g("sequences-per-database").split("..")
        put("exh_databases", int(g("databases")), src)
        put("exh_sequences_min", int(lo), src)
        put("exh_sequences_max", int(hi), src)
        put("exh_elements_max", int(g("elements-per-sequence-max")), src)
        put("exh_items_max", int(g("items-per-sequence-max")), src)
        put("exh_distinct_items_max", int(g("distinct-items-per-database-max")), src)
        put("exh_multi_occurrence_databases", f"{g('databases-with-a-pattern-of-two-occurrence-utilities')} of {g('databases')}", src)
        put("exh_multi_occurrence_sequences", f"{g('sequences-with-such-a-pattern')} of {g('sequences')}", src)
        if "item-positions-of-utility-0=" in line:
            # the generator draws utility 0 with probability 1/11 (ItemRemovalCheck.randSeq)
            put("exh_zero_utility_items", f"{g('item-positions-of-utility-0')} of {g('item-positions')}", src)
            put("exh_zero_utility_databases", f"{g('databases-with-a-utility-0')} of {g('databases')}", src)
    d = _newest("offline-optimum-nodes-long")
    if d is None:
        print("[not written] offline_optimum_nodes_LONG_*: no record")
    else:
        parts = [pd.read_csv(os.path.join(d, x, "floor_policy.csv")) for x in ("others", "dunnhumby")
                 if os.path.exists(os.path.join(d, x, "floor_policy.csv"))]
        t = pd.concat(parts, ignore_index=True)
        src = os.path.relpath(d, mf.REPO_DIR).replace(os.sep, "/") + "/*/floor_policy.csv"
        agree = t["nodes_rule_agrees_with_measured"].str.split("/", expand=True).astype(int)
        above = sum(int((t["nodes_offline_optimum"] > t[f"nodes_{p}"]).sum())
                    for p in ("method", "always_threshold", "fixed_lower_threshold", "window5"))
        if above or agree[0].sum() != agree[1].sum():
            raise ValueError(f"{src}: {above} stream and policy pairs above the optimum; replay {agree[0].sum()}/{agree[1].sum()}")
        t = t.assign(scenario=t["stream"].str.split().str[0])
        put("offline_optimum_nodes_LONG_method_replay", f"{int(agree[0].sum())}/{int(agree[1].sum())}", src)
        for sc, g2 in list(t.groupby("scenario")) + [("all", t)]:
            b = "offline_optimum_nodes_LONG" + ("" if sc == "all" else f"_{sc}")
            put(f"{b}_method_over_optimum_total", f"{g2['nodes_method'].sum() / g2['nodes_offline_optimum'].sum():.3f}", src)
            for p in ("always_threshold", "fixed_lower_threshold"):
                put(f"{b}_{p}_over_optimum_total", f"{g2[f'nodes_{p}'].sum() / g2['nodes_offline_optimum'].sum():.3f}", src)
            put(f"{b}_method_equals_optimum", f"{int((g2['nodes_method'] == g2['nodes_offline_optimum']).sum())} of {len(g2)}", src)
            put(f"{b}_streams", len(g2), src)


def _static_runs(sc):
    """(database, threshold as in the classes, algorithm) -> runtimes (s) of the finished runs."""
    df = mf.parse_su(mf.load_scenario(sc, replicates=True))
    out = {}
    for (d, su, a), g in df[df["finished"]].groupby(["dataset", "su", "algorithm"]):
        out[(d, f"{su:g}", a)] = list(mf.ms_to_s(g["runtime_ms"]))
    return out


# (family, group) -> the bootstrap values of the time ratio of one comparison, filled by
# alternative_rule_keys and read by summary_ratio_intervals
RATIO_SAMPLES = {}
# (family, group) -> the unrounded time ratio of one comparison (the tables keep three decimals)
RATIO_POINT = {}


LONG_FIXED_FAMILY = "LONG_FixedFloor"


def long_fixed_floor_rows(b, rng_seed):
    """The fixed lower threshold against the method on every long stream, the row of the summary table
    over the 24 streams. A stream's ratio is the arm's time over the method's, the reciprocal of the
    unrounded method_over_arm_pooled of long_streams.stream_rows (the cell of the long-stream table): the
    geometric mean of the same-session ratios where the two arms share sessions, else the ratio of the
    times summed over the seeds. Where they share two sessions or more, the sessions are resampled in pairs,
    as for DUNNHUMBY; a stream measured once per arm enters at its ratio. A pooled stream with several runs
    of an arm has no resampling defined here and stops the run."""
    import long_streams as ls
    rows = []
    for sc in ls.SCENARIOS:
        root = os.path.join(mf.DATA_DIR, mf.TIMING_TREE, sc)
        reps = [(os.path.basename(pth), os.path.join(pth, sc))
                for pth in sorted(glob.glob(os.path.join(mf.DATA_DIR, mf.REPLICATE_TREE, ls.REPLICATE_RUN + "*")))
                if os.path.isdir(os.path.join(pth, sc))]
        raw = ls.load(root, sc, replicate_roots=reps)
        if raw is None:
            continue
        df, runs_of = ls.mean_over_runs(sc, raw)
        paired = ls.paired_ratios(sc, raw)
        st_rows = pd.DataFrame(ls.stream_rows(sc, df, runs_of, paired))
        runs = st_rows.set_index(["dataset", "arm"])["runs"]
        for r in st_rows[(st_rows["arm"] == FIXED) & st_rows["method_over_arm_pooled"].notna()].itertuples():
            x = 1 / float(r.method_over_arm_pooled)          # the arm over the method
            g = f"{sc} {r.dataset}"
            RATIO_POINT[(LONG_FIXED_FAMILY, g)] = x
            cls = "win" if x > b else ("loss" if x < 1 / b else "tie")
            pr_ = paired.get((r.dataset, FIXED), [])
            row = dict(family=LONG_FIXED_FAMILY, group=g, cls=cls, ratio=x)
            if r.ratio_basis == "paired" and len(pr_) >= 2:
                q = np.asarray([1 / v for _, v, _ in pr_])
                if abs(float(np.exp(np.log(q).mean())) / x - 1) > 1e-12:
                    raise SystemExit(f"{LONG_FIXED_FAMILY} {g}: the sessions give another ratio than the table")
                idx = np.random.default_rng(rng_seed).integers(0, len(q), size=(BOOTSTRAP_RESAMPLES, len(q)))
                smp = np.exp(np.log(q)[idx].mean(axis=1))
                RATIO_SAMPLES[(LONG_FIXED_FAMILY, g)] = smp
                lo, hi = np.percentile(smp, [2.5, 97.5])
                row.update(runs_second=len(q), runs_first=len(q), ci_low=float(lo), ci_high=float(hi),
                           alt_cls="win" if lo > 1 else ("loss" if hi < 1 else "tie"))
            elif r.ratio_basis == "pooled" and max(int(runs[(r.dataset, FIXED)]), int(runs[(r.dataset, P)])) > 1:
                raise SystemExit(f"{LONG_FIXED_FAMILY} {g}: pooled ratio over several runs, no resampling defined")
            else:
                row.update(runs_second=1, runs_first=1)
            rows.append(row)
    if not rows:
        raise SystemExit(f"{LONG_FIXED_FAMILY}: no long stream")
    return rows


def alternative_rule_keys(put, out):
    """The timed comparisons of the paper's summary table, classified a second way: a 95% bootstrap
    interval of the ratio (BOOTSTRAP_RESAMPLES, BOOTSTRAP_SEED; runs resampled independently, seeds
    and same-session runs in pairs) that leaves out 1 makes a win or a loss, an interval that holds 1
    a tie. Only comparisons where both sides have at least two runs (or seeds) take part; the count of
    those whose class differs from the tie-band class, and of those that become losses. Then the
    comparisons classed a win or a loss with one side measured once, and the smallest factor among
    them. Writes table_alternative_rule.csv."""
    c = _fresh_table(out, "table_comparison_classes.csv")
    rng_seed = BOOTSTRAP_SEED
    T = _sc2_run_totals()
    keep = mf.load_scenario("SC2", replicates=True, rivals=False)
    R = {k: v for k, v in _run_totals(keep[mf.is_inc(keep)], ["dataset"]).items() if v}
    S1 = _static_runs("SC1")
    mixed = {sc: _mixed_seed_totals(sc, [P, OWN_UUT, OWN_UUT_REUSE, REM, FIXED]) for sc in ("SC6", "SC6D", "SC6B")}
    tag_arm = {"Remine": REM, "Remine-UUT": OWN_UUT, "Remine-UUT-reuse": OWN_UUT_REUSE, "FixedFloor": FIXED}

    def indep(group, fam):
        if fam.startswith("SC1_"):
            d, su = group.split(" ")
            other = fam.split("_vs_")[1]
            first = AT_UUT if "miner_at_threshold" in fam else P
            return S1.get((d, su, other), []), S1.get((d, su, first), []), False
        if fam == f"SC2_method_vs_{OWN_UUT_REUSE}":
            return R.get((group, OWN_UUT), []), T.get((group, P), []), False
        arm = fam.split("_vs_")[1]
        return T.get((group, arm), []), T.get((group, P), []), False

    def seeds(group, fam):
        sc, d = group.split(" ", 1)
        arm = tag_arm[fam.split("_vs_")[1]]
        a, p = mixed[sc].get((d, arm), {}), mixed[sc].get((d, P), {})
        common = sorted(k for k in a.keys() & p.keys() if a[k][0] == p[k][0])
        return [a[k][1] for k in common], [p[k][1] for k in common], True

    fams = {"SC1_miner_at_threshold_vs_HUSP-ULL": indep, "SC1_method_vs_HUSP-ULL": indep,
            "SC2_method_vs_IncUSP-Miner+": indep, f"SC2_method_vs_{OWN_UUT}": indep,
            f"SC2_method_vs_{OWN_UUT_REUSE}": indep,
            "mixed_pooled_stream_vs_Remine": seeds, "mixed_pooled_stream_vs_Remine-UUT": seeds,
            "mixed_pooled_stream_vs_Remine-UUT-reuse": seeds, "mixed_pooled_stream_vs_FixedFloor": seeds}
    b, _ = tie_band(out)
    rows = []
    for fam, get in fams.items():
        for r in c[c["family"] == fam].itertuples():
            q, p, paired = get(r.group, fam)
            n = min(len(q), len(p))
            row = dict(family=fam, group=r.group, cls=r.cls, ratio=r.ratio, runs_second=len(q), runs_first=len(p))
            if n >= 2:
                if paired:
                    qa, pa = np.asarray(q), np.asarray(p)
                    idx = np.random.default_rng(rng_seed).integers(0, len(qa), size=(BOOTSTRAP_RESAMPLES, len(qa)))
                    smp = qa[idx].sum(axis=1) / pa[idx].sum(axis=1)
                else:
                    smp = bootstrap_ratio_samples(q, p)
                RATIO_SAMPLES[(fam, r.group)] = smp
                lo, hi = np.percentile(smp, [2.5, 97.5])
                alt = "win" if lo > 1 else ("loss" if hi < 1 else "tie")
                row.update(ci_low=float(lo), ci_high=float(hi), alt_cls=alt)
            rows.append(row)
    # the joint rule against the rule of PIHUP-MOD: the two arms side by side, seeds in pairs
    tc = _fresh_table(out, "table_total_counter.csv")
    tree = os.path.join(mf.DATA_DIR, TOTAL_COUNTER_TREE)
    per = {}
    for csv in glob.glob(os.path.join(tree, "s*r*", "SC6*", "*", "*", "*.csv")):
        arm_dir = os.path.dirname(csv)
        if not os.path.exists(os.path.join(arm_dir, "DONE")):
            continue
        f = pd.read_csv(csv)
        f.columns = [x.strip() for x in f.columns]
        f = f[~f["op_type"].astype(str).str.contains("INIT")]
        if (f["runtime_ms"] >= 0).all():
            sc = os.path.basename(os.path.dirname(os.path.dirname(arm_dir)))
            rep = os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(arm_dir))))
            per[(sc, f["dataset"].iloc[0], f["algorithm"].iloc[0], rep)] = (len(f), float(f["runtime_ms"].sum()) / 1000)
    for x in tc.dropna(subset=["time_ratio"]).itertuples():
        reps = sorted({k[3] for k in per if k[:3] == (x.scenario, x.dataset, FIXED)}
                      & {k[3] for k in per if k[:3] == (x.scenario, x.dataset, TOTAL_COUNTER)})
        q = [per[(x.scenario, x.dataset, TOTAL_COUNTER, r)][1] for r in reps]
        pr = [per[(x.scenario, x.dataset, FIXED, r)][1] for r in reps]
        cls = "win" if x.time_ratio > b else ("loss" if x.time_ratio < 1 / b else "tie")
        row = dict(family="mixed_joint_rule_vs_PIHUPMOD", group=f"{x.scenario} {x.dataset}", cls=cls, ratio=x.time_ratio,
                   runs_second=len(q), runs_first=len(pr))
        if len(reps) >= 2:
            qa, pa = np.asarray(q), np.asarray(pr)
            idx = np.random.default_rng(rng_seed).integers(0, len(qa), size=(BOOTSTRAP_RESAMPLES, len(qa)))
            smp = qa[idx].sum(axis=1) / pa[idx].sum(axis=1)
            RATIO_SAMPLES[("mixed_joint_rule_vs_PIHUPMOD", f"{x.scenario} {x.dataset}")] = smp
            lo, hi = np.percentile(smp, [2.5, 97.5])
            row.update(ci_low=float(lo), ci_high=float(hi), alt_cls="win" if lo > 1 else ("loss" if hi < 1 else "tie"))
        rows.append(row)
    # the long streams of DUNNHUMBY against the fixed lower threshold: the same-session ratios of
    # long_streams.paired_ratios, resampled in pairs; the class of long_streams (method over the arm,
    # below the band a win) is turned to the arm over the method as every other row
    import long_streams as ls
    for sc in ls.SCENARIOS:
        root = os.path.join(mf.DATA_DIR, mf.TIMING_TREE, sc)
        reps = [(os.path.basename(pth), os.path.join(pth, sc))
                for pth in sorted(glob.glob(os.path.join(mf.DATA_DIR, mf.REPLICATE_TREE, ls.REPLICATE_RUN + "*")))
                if os.path.isdir(os.path.join(pth, sc))]
        raw = ls.load(root, sc, replicate_roots=reps)
        if raw is None:
            continue
        pr_ = ls.paired_ratios(sc, raw[raw["dataset"] == "DUNNHUMBY"]).get(("DUNNHUMBY", FIXED), [])
        if not pr_:
            continue
        x = np.asarray([1 / v for _, v, _ in pr_])          # the arm over the method, per session
        gm = float(np.exp(np.log(x).mean()))
        cls = "win" if gm > b else ("loss" if gm < 1 / b else "tie")
        RATIO_POINT[("LONG_DUNNHUMBY_method_vs_FixedFloor", sc)] = gm
        row = dict(family="LONG_DUNNHUMBY_method_vs_FixedFloor", group=sc, cls=cls, ratio=gm,
                   runs_second=len(x), runs_first=len(x))
        if len(x) >= 2:
            idx = np.random.default_rng(rng_seed).integers(0, len(x), size=(BOOTSTRAP_RESAMPLES, len(x)))
            smp = np.exp(np.log(x)[idx].mean(axis=1))
            RATIO_SAMPLES[("LONG_DUNNHUMBY_method_vs_FixedFloor", sc)] = smp
            lo, hi = np.percentile(smp, [2.5, 97.5])
            row.update(ci_low=float(lo), ci_high=float(hi), alt_cls="win" if lo > 1 else ("loss" if hi < 1 else "tie"))
        rows.append(row)
    lf = long_fixed_floor_rows(b, rng_seed)
    rows += lf
    aa = aa_band()
    if aa is None:
        raise SystemExit(f"{LONG_FIXED_FAMILY}: no A/A band")
    pts = [RATIO_POINT[(LONG_FIXED_FAMILY, x["group"])] for x in lf]
    w, lo_ = sum(v > aa["r"] for v in pts), sum(v < 1 / aa["r"] for v in pts)
    # the classes of the row, under the A/A band as every other row of the summary table
    put(f"classes_aa_LONG_method_vs_FixedFloor", f"wins {w}, ties {len(pts) - w - lo_}, losses {lo_} of {len(pts)}",
        "table_alternative_rule.csv")
    t = pd.DataFrame(rows)
    src = "table_alternative_rule.csv"
    mf.write_csv(t, os.path.join(out, src))
    both = t[t["alt_cls"].notna()]
    changed = both[both["alt_cls"] != both["cls"]]
    put("altrule_compared", len(both), src)
    put("altrule_changed", len(changed), src)
    put("altrule_to_loss", int((changed["alt_cls"] == "loss").sum()), src)
    put("altrule_to_win", int((changed["alt_cls"] == "win").sum()), src)
    put("altrule_to_tie", int((changed["alt_cls"] == "tie").sum()), src)
    # where the changes to a win or a loss come from: a comparison the band calls a tie, or the opposite class
    for to in ("loss", "win"):
        put(f"altrule_to_{to}_from_tie", int(((changed["alt_cls"] == to) & (changed["cls"] == "tie")).sum()), src)
    if len(changed):
        put("altrule_changed_list", "; ".join(f"{x.family} {x.group} {x.cls} to {x.alt_cls} ({x.ratio:.3f}, "
                                              f"{x.ci_low:.3f} to {x.ci_high:.3f})" for x in changed.itertuples()), src)
    put("altrule_families", int(t["family"].nunique()), src)
    one = t[((t["runs_second"] == 1) | (t["runs_first"] == 1)) & t["cls"].isin(["win", "loss"])]
    # The SC2 statement "faster than both Pre-HUSPM tests and remining below the threshold" classes each of
    # its comparisons too (sc2_inference: interval above 1); those resting on one run of an arm count here,
    # since the summary table prints that statement (until 2026-12-02 they were left out).
    inf_path = os.path.join(out, "table_SC2_inference.csv")
    if not os.path.exists(inf_path):
        raise SystemExit(f"alternative_rule_keys: {inf_path} missing; sc2_inference writes it first")
    inf = pd.read_csv(inf_path)
    # IncUSP-Miner+ is left out: its comparisons are the family SC2_method_vs_IncUSP-Miner+ above
    inf = inf[inf["competitor"].astype(str).str.lower().eq("true") & ~inf["arm"].isin([OWN_UUT, "IncUSP-Miner+"])
              & ((inf["runs_arm"] == 1) | (inf["runs_method"] == 1)) & ((inf["ci_low"] > 1) | (inf["ci_high"] < 1))]
    one = pd.concat([one, pd.DataFrame(dict(family="SC2_method_vs_published_and_remine_below", group=inf["dataset"] + " " + inf["arm"],
                                            cls=np.where(inf["ci_low"] > 1, "win", "loss"), ratio=inf["ratio"],
                                            runs_second=inf["runs_arm"], runs_first=inf["runs_method"]))],
                    ignore_index=True)
    put("single_run_classified_comparisons", len(one), src)
    if len(one):
        f = np.maximum(one["ratio"], 1 / one["ratio"])
        put("single_run_classified_min_factor", f"{f.min():.3f}", src)
        put("single_run_classified_list", "; ".join(f"{x.family} {x.group} {x.cls} {x.ratio:.3f}" for x in one.itertuples()), src)
    put("altrule_excluded_fewer_than_two_runs", int(t["alt_cls"].isna().sum()), src)
    # The same counts with the classes of the A/A band (docs/aa-tie-band.md), on the unrounded ratios
    aa = aa_band()
    if aa is not None:
        r_aa = aa["r"]
        pts = []
        for x in t.itertuples():
            if (x.family, x.group) not in RATIO_POINT:
                raise ValueError(f"alternative rule, A/A band: no unrounded ratio for {x.family} {x.group}")
            pts.append(RATIO_POINT[(x.family, x.group)])
        t2 = t.assign(cls=["win" if v > r_aa else ("loss" if v < 1 / r_aa else "tie") for v in pts])
        both = t2[t2["alt_cls"].notna()]
        changed = both[both["alt_cls"] != both["cls"]]
        put("altrule_aa_compared", len(both), src)
        put("altrule_aa_changed", len(changed), src)
        for to in ("loss", "win", "tie"):
            put(f"altrule_aa_to_{to}", int((changed["alt_cls"] == to).sum()), src)
        for to in ("loss", "win"):
            put(f"altrule_aa_to_{to}_from_tie", int(((changed["alt_cls"] == to) & (changed["cls"] == "tie")).sum()), src)
        one = t2[((t2["runs_second"] == 1) | (t2["runs_first"] == 1)) & t2["cls"].isin(["win", "loss"])]
        # plus the SC2 comparisons above; their ratios lie far outside the band (checked)
        if len(inf) and not ((inf["ratio"] > r_aa) | (inf["ratio"] < 1 / r_aa)).all():
            raise SystemExit("single-run SC2 comparison inside the A/A band")
        put("single_run_classified_aa_comparisons", len(one) + len(inf), src)
    return t


# The families of the timed rows of the paper's summary table, in its order. The row against both
# Pre-HUSPM tests and remining below the threshold counts streams by their interval and is not a family.
SUMMARY_TIMED_FAMILIES = [
    "SC1_miner_at_threshold_vs_HUSP-ULL", "SC1_cold_miner_at_threshold_vs_HUSP-ULL",
    "SC1_cold_miner_at_threshold_vs_HUSP-SP", "SC3_cold_miner_at_threshold_vs_HUSP-ULL",
    "SC3_cold_miner_at_threshold_vs_HUSP-SP", "SC1_cold_method_vs_HUSP-ULL", "SC1_cold_method_vs_HUSP-SP",
    "SC1_method_vs_HUSP-ULL", "SC2_method_vs_IncUSP-Miner+", f"SC2_method_vs_{OWN_UUT}",
    f"SC2_method_vs_{OWN_UUT_REUSE}", "mixed_pooled_stream_vs_Remine", "mixed_pooled_stream_vs_Remine-UUT",
    "mixed_pooled_stream_vs_Remine-UUT-reuse", "mixed_joint_rule_vs_PIHUPMOD", "mixed_pooled_stream_vs_FixedFloor",
    "LONG_DUNNHUMBY_method_vs_FixedFloor", LONG_FIXED_FAMILY]


def write_points(rows, out, name):
    """Unrounded time ratios, one row per comparison (family, group, ratio), for analysis/loo_summary.py:
    the classes are decided on unrounded ratios, and write_csv rounds to three decimals."""
    pd.DataFrame(rows, columns=["family", "group", "ratio"]).to_csv(
        os.path.join(out, name), index=False, float_format="%.17g")


def summary_ratio_intervals(put, out):
    """Per timed row of the summary table: the geometric mean over its comparisons of the time ratio
    (second arm over the first, above 1 the first is faster) and a 95% percentile bootstrap interval of
    it. Each resample draws, in every comparison, the resample of alternative_rule_keys (runs resampled
    independently, seeds and same-session runs in pairs; the same draws as the interval of that
    comparison), and takes the geometric mean over the comparisons. The cold static rows draw the runs
    without the warm-up (static-warmup-effect/cold-runs) in the same way. A comparison with one run on a
    side enters at its ratio in every resample and is counted. The interval covers the spread between runs
    of the configurations measured, not a population of configurations. Writes table_summary_ratios.csv."""
    c = _fresh_table(out, "table_comparison_classes.csv")
    alt = _fresh_table(out, "table_alternative_rule.csv")
    cold = pd.read_csv(os.path.join(WARMUP_EFFECT, "cold-runs", "cold_runs.csv"))
    runs = {}
    for (sc, d, op, a), g in cold[cold["scenario"].isin(["SC1", "SC3"])].groupby(["scenario", "dataset", "op_type", "algorithm"]):
        runs[(sc, d, f"{float(op.split('=')[1]):g}", a)] = g.sort_values("run")["runtime_ms"].astype(float).tolist()
    rows, point_rows = [], []
    for fam in SUMMARY_TIMED_FAMILIES:
        if fam.startswith("LONG_") or fam == "mixed_joint_rule_vs_PIHUPMOD":
            fc = alt[alt["family"] == fam][["group", "ratio"]]
        else:
            fc = c[c["family"] == fam][["group", "ratio"]]
        if fc.empty:
            raise ValueError(f"summary_ratio_intervals: no comparison of {fam}")
        draws, single = [], 0
        points = []
        for g in fc["group"]:
            if (fam, g) not in RATIO_POINT:
                raise ValueError(f"summary_ratio_intervals: no unrounded ratio for {fam} {g}")
            ratio = RATIO_POINT[(fam, g)]
            points.append(ratio)
            point_rows.append((fam, g, ratio))
            smp = RATIO_SAMPLES.get((fam, g))
            if smp is None and "_cold_" in fam:
                sc = fam.split("_")[0]
                d, su = g.split(" ")
                first = AT_UUT if "miner_at_threshold" in fam else P
                q, p = runs.get((sc, d, su, fam.split("_vs_")[1]), []), runs.get((sc, d, su, first), [])
                # the class ratio comes from the means of warmup_effect.csv, written to 0.001 ms: a relative
                # difference of at most 0.0005 / mean(q) + 0.0005 / mean(p)
                tol = (0.0005 / np.mean(q) + 0.0005 / np.mean(p)) * 1.01 if len(q) and len(p) else 0
                if len(q) and len(p) and abs(np.mean(q) / np.mean(p) / ratio - 1) > tol:
                    raise ValueError(f"{fam} {g}: cold runs give {np.mean(q) / np.mean(p)}, the table {ratio}")
                if min(len(q), len(p)) >= 2:
                    smp = bootstrap_ratio_samples(q, p)
            if smp is None:
                single += 1
                smp = np.full(BOOTSTRAP_RESAMPLES, ratio)
            draws.append(np.log(smp))
        gm = float(np.exp(np.log(points).mean()))
        lo, hi = np.percentile(np.exp(np.mean(draws, axis=0)), [2.5, 97.5])
        rows.append(dict(family=fam, comparisons=len(fc), single_run_comparisons=single, geomean=gm,
                         ci_low=float(lo), ci_high=float(hi)))
    t = pd.DataFrame(rows)
    src = "table_summary_ratios.csv"
    mf.write_csv(t, os.path.join(out, src))
    write_points(point_rows, out, "table_summary_points.csv")
    for r in t.itertuples():
        k = f"summary_ratio_{r.family}"
        put(f"{k}_geomean", f"{r.geomean:.3f}", src)
        put(f"{k}_ci95", f"{r.ci_low:.3f} to {r.ci_high:.3f}", src)
        put(f"{k}_comparisons", int(r.comparisons), src)
        put(f"{k}_single_run_comparisons", int(r.single_run_comparisons), src)
    put("summary_ratio_resamples", BOOTSTRAP_RESAMPLES, src)


# The rows of the paper's table of correctness checks whose mismatches come from several records:
# per row, the keys whose values add up to its mismatches (a fraction "a/b" counts b - a).
V = "verify_"
VP = V + "patterns_against_the_proposal_after_every_operation_husps_"
VD = V + "direct_path_on_real_databases_"
VF = V + "random_streams_mixedbudgetfuzz_"
VA = V + "rescan_rule_acceptance_"
def baseline_exhaustive_keys(put, row_of):
    """Keys of the static baselines against exhaustive enumeration (verify.BaselineExhaustiveCheck), of
    the two bounds as published on the same databases, and of the HUSP-SP code its authors publish
    (results/invariant-husp-sp-counterexample, RandomDatabases.java), as generated and with every
    utility 0 set to 1. A record that is missing writes no key."""
    for rec, suf in (("baseline-exhaustive", ""), ("baseline-exhaustive-zero-to-one", "_zero_to_one")):
        out = _console(rec)
        if _status(rec) != "finished" or out is None:
            continue
        src = f"results/verify-joint/{rec}/console.txt"
        head = re.search(r"trials=(\d+) .*comparisons=(\d+) \(at UUT (\d+), at the cutoff below UUT (\d+)\) "
                         r"databases-with->=1-pattern=(\d+) reference-patterns=(\d+)", out)
        put(f"verify_baselines_vs_exhaustive{suf}_databases", int(head.group(1)), src)
        put(f"verify_baselines_vs_exhaustive{suf}_comparisons", int(head.group(2)), src)
        put(f"verify_baselines_vs_exhaustive{suf}_comparisons_at_cutoff", int(head.group(4)), src)
        put(f"verify_baselines_vs_exhaustive{suf}_databases_with_patterns", int(head.group(5)), src)
        put(f"verify_baselines_vs_exhaustive{suf}_reference_patterns", int(head.group(6)), src)
        r = row_of("static baselines against exhaustive enumeration (BaselineExhaustiveCheck" + (")" if not suf else ","))
        put(f"verify_baselines_vs_exhaustive{suf}_mismatches", int(r["mismatches"]), src)
        for name, slug in (("USpan-as-published", "USpan"), ("HUSP-SP-as-published", "HUSP-SP")):
            m = re.search(r"^  " + re.escape(name) + r"\s+published\s+mismatching-comparisons=(\d+) "
                          r"mismatching-databases=(\d+) missing=(\d+) extra=(\d+)", out, flags=re.M)
            put(f"published_bound_{slug}{suf}_mismatching_comparisons", int(m.group(1)), src)
            put(f"published_bound_{slug}{suf}_mismatching_databases", int(m.group(2)), src)
            put(f"published_bound_{slug}{suf}_missing_patterns", int(m.group(3)), src)
            put(f"published_bound_{slug}{suf}_extra_patterns", int(m.group(4)), src)
    rec = os.path.join(mf.DATA_DIR, "invariant-husp-sp-counterexample", "2026-11-13-random")
    if os.path.exists(os.path.join(rec, "run_meta.json")):
        out = open(os.path.join(rec, "console.txt"), encoding="utf-8").read()
        src = "results/invariant-husp-sp-counterexample/2026-11-13-random/console.txt"
        put("husp_sp_authors_code_commit", re.search(r"HUSPM commit: ([0-9a-f]{40})", out).group(1)[:8], src)
        for mode, suf in (("as-generated", "as_generated"), ("zero-to-one", "zero_to_one")):
            m = re.search(r"utilities=" + mode + r" comparisons=(\d+) count-differs=(\d+) \(fewer (\d+), more (\d+)\) "
                          r"databases=(\d+) deficit=(\d+) surplus=(\d+)", out)
            put(f"husp_sp_authors_code_{suf}_comparisons", int(m.group(1)), src)
            put(f"husp_sp_authors_code_{suf}_comparisons_with_fewer", int(m.group(3)), src)
            put(f"husp_sp_authors_code_{suf}_comparisons_with_more", int(m.group(4)), src)
            put(f"husp_sp_authors_code_{suf}_databases", int(m.group(5)), src)
            put(f"husp_sp_authors_code_{suf}_missing_patterns", int(m.group(6)), src)
    tr = os.path.join(mf.DATA_DIR, "invariant-husp-sp-counterexample", "2026-11-13-trace-1402")
    if os.path.exists(os.path.join(tr, "run_meta.json")) and os.path.exists(os.path.join(rec, "console.txt")):
        # comparison by comparison, the published code against the TRSU of Definition 4.11 (zero-to-one)
        out = open(os.path.join(rec, "console.txt"), encoding="utf-8").read().split("== utilities zero-to-one")[1]
        pub = {(int(a), int(b)): int(c) for a, b, c in
               re.findall(r"^differs trial=(\d+) level=(\d+) threshold=\d+ enumeration=\d+ published-code=(\d+)", out, flags=re.M)}
        dfn = {(int(a), int(b)): int(c) for a, b, c in
               re.findall(r"^differs trial=(\d+) level=(\d+) enumeration=\d+ definition-4.11=(\d+)",
                          open(os.path.join(tr, "console.txt"), encoding="utf-8").read(), flags=re.M)}
        same = sum(1 for k in pub if k in dfn and dfn[k] == pub[k])
        src = "results/invariant-husp-sp-counterexample/2026-11-13-trace-1402/console.txt"
        put("husp_sp_authors_code_zero_to_one_comparisons_as_definition", f"{same} of {len(pub)}", src)
        put("husp_sp_authors_code_zero_to_one_comparisons_beyond_definition", len(set(pub) - set(dfn)), src)
        words = "zero one two three four five six seven eight nine ten".split()
        nb = len(set(pub) - set(dfn))
        put("husp_sp_authors_code_zero_to_one_comparisons_beyond_definition_in_words", words[nb] if nb <= 10 else str(nb), src)


CHECKS_ROWS = {
    "ips_vs_noips": [V + "ips_vs_noips_real_init_equal", V + "ips_vs_noips_real_whole_equal"],
    "acceptance": [VA + "rescanruleacceptancetest_mismatches", VA + "merge_acceptance_mismatches"],
    "direct_eight": [VD + "random_operations_mismatches", VD + "adversarial_operations_mismatches",
                     VD + "adversarial_tafeng_probe0_7_operations_mismatches"],
    "other_floors": [VF + f"{f}_floor_fuzz_rule_joint_mismatches" for f in ("plain", "min")]
                    + [VA + f"{f}_floor_acceptance_mismatches" for f in ("plain", "min")]
                    + [VD + f"{f}_floor_{m}_operations_mismatches" for f in ("plain", "min") for m in ("random", "adversarial")],
    "exact_rational": ["tight_light_floor_max_mismatching_states", "tight_heavy_floor_max_mismatching_states"],
    "selection_eight": [VD + f"break_even_nodes_{m}_operations_mismatches" for m in ("random", "adversarial")],
    "window_random": [VF + "floor_selection_fuzz_rule_joint_mismatches"],
    "pre_tests_swu": [VF + f"pre_tests_fuzz_rule_{r}_mismatches" for r in ("pre_swumax", "pre_tsu", "joint")]
                     + [VF + f"prehuspm_tracking_fuzz_rule_{r}_mismatches" for r in ("joint", "pre_swumax")]
                     + [VD + f"{a}_{m}_operations_mismatches" for a in ("pre_tests", "prehuspm_tracking")
                        for m in ("random", "adversarial")]
                     + [V + "bound_invariant_b_x_u_x_prehuspm_tracking_fuzz_mismatches"],
    "acceptance_arms": [VA + f"{a}_acceptance_mismatches" for a in ("floor_selection", "prehuspm_tracking", "pre_tests")],
    "arms_sc2": [VP + "sc2_mismatches", VP + "sc2_break_even_nodes_mismatches"],
    "arms_mixed": [VP + f"{r}_mismatches" for r in ("mixed_break_even_nodes", "mixed_break_even", "mixed_total_counter",
                                                    "mixed_remine", "dunnhumby_mixed_all_arms")],
    "baselines_exhaustive": ["verify_baselines_vs_exhaustive_mismatches", "verify_baselines_vs_exhaustive_zero_to_one_mismatches"],
}


def checks_rows(put, nums):
    """One mismatch count per row of the paper's checks table, summed over the keys of CHECKS_ROWS,
    with the number of records behind it. A key that is missing stops the script: a row whose sum
    left a record out would read as clean."""
    k = {n["key"]: str(n["value"]) for n in nums}
    for row, keys in CHECKS_ROWS.items():
        missing = [x for x in keys if x not in k]
        if missing:
            raise ValueError(f"checks_row_{row}: keys missing: {missing}")
        total = 0
        for x in keys:
            v = k[x].replace(",", "")
            if "/" in v:
                a, b = v.split("/")
                total += int(b) - int(a)
            else:
                total += int(v)
        put(f"checks_row_{row}_mismatches", total, "table_verification.csv")
        put(f"checks_row_{row}_counts", len(keys), "table_verification.csv")


TIME_ARM = P + "-time"


def time_rule_keys(put, out):
    """The break-even rule by time (comparison arm Pre-HUSPM-Joint-time) against the method (by explored
    nodes): on the streams measured more than once (SC2 streams, SC5 cells), how many had runs that took
    different decisions at some operation; and the total time of the rule by time over the method's, per
    scenario and over all, each stream's time the mean over its runs and both totals over the same streams."""
    rows, diff = [], {}
    for sc in ("SC2", "SC5", "SC6", "SC6D", "SC6B"):
        df = mf.load_scenario(sc, replicates=True, windows=True)
        if df is None:
            continue
        d = df[(df["iteration"] > 0) & df["algorithm"].isin([P, TIME_ARM])]
        cell = (d["op_type"].astype(str).str.extract(r"^(SC5_K=\d+_strat=\w+)_")[0] if sc == "SC5"
                else pd.Series("", index=d.index))
        d = d.assign(cell=cell.fillna(""), seed=d["replicate"].str.extract(r"^(s\d+)")[0])
        for (a, db, c, s), g in d.groupby(["algorithm", "dataset", "cell", "seed"]):
            if a == TIME_ARM and g["replicate"].nunique() > 1:
                pv = g.pivot_table(index="iteration", columns="replicate", values=["rescan_count", "rescans_at_uut"])
                k = diff.setdefault(sc, [0, 0])
                k[1] += 1
                k[0] += int(bool((pv["rescan_count"].nunique(axis=1) > 1).any()
                                 or (pv["rescans_at_uut"].nunique(axis=1) > 1).any()))
            rows.append(dict(scenario=sc, algorithm=a, dataset=db, cell=c, seed=s,
                             time_s=float(g.groupby("replicate")["runtime_ms"].sum().mean()) / 1000))
    t = pd.DataFrame(rows)
    both = t.pivot_table(index=["scenario", "dataset", "cell", "seed"], columns="algorithm", values="time_s").dropna()
    src = "table_time_rule.csv"
    s = both.groupby(level="scenario")[[TIME_ARM, P]].sum()
    s["time_over_method"] = s[TIME_ARM] / s[P]
    mf.write_csv(s.reset_index(), os.path.join(out, src))
    for sc, r in s.iterrows():
        put(f"time_based_{sc}_total_over_proposal", f"{r['time_over_method']:.3f}", src)
    tm, tp = float(s[TIME_ARM].sum()), float(s[P].sum())
    put("time_based_total_over_proposal", f"{tm / tp:.3f} ({tm:.1f} s over {tp:.1f} s, {len(both)} streams)", src)
    n = sum(v[0] for v in diff.values()); m = sum(v[1] for v in diff.values())
    put("time_based_streams_with_runs_on_different_decisions",
        f"{n}/{m} (" + ", ".join(f"{sc} {v[0]}/{v[1]}" for sc, v in sorted(diff.items())) + ")", src)
    return s


def units_after_a_rescan():
    """Every floor-selecting arm (the method and the window arms) in every incremental scenario: the
    units right after a rescan at UUT, and how many of them were taken directly (no rescan); the
    same after a rescan at the lower threshold, where direct units are expected, as a control."""
    arms = {P} | {mf.window_arm(w) for w in mf.WINDOWS}
    n = {"uut": [0, 0], "low": [0, 0]}
    for sc in ("SC2", "SC5", "SC6", "SC6D", "SC6B"):
        df = mf.load_scenario(sc, replicates=True, windows=True)
        if df is None:
            continue
        df = df[df["algorithm"].isin(arms)]
        cell = (df["op_type"].astype(str).str.extract(r"^(SC5_K=\d+_strat=\w+)_")[0] if sc == "SC5"
                else pd.Series("", index=df.index))
        df = df.assign(cell=cell.fillna(""))
        for _, g in df.groupby(["algorithm", "dataset", "replicate", "cell"]):
            g = g[g["iteration"] > 0].sort_values("iteration")
            rc = g["rescan_count"].diff().fillna(g["rescan_count"].iloc[0] if len(g) else 0).values
            ru = g["rescans_at_uut"].diff().fillna(g["rescans_at_uut"].iloc[0] if len(g) else 0).values
            for i in range(len(g) - 1):
                if rc[i] > 0:
                    k = "uut" if ru[i] > 0 else "low"
                    n[k][0] += 1
                    n[k][1] += int(rc[i + 1] == 0)
    return n


def break_even_study(put, out):
    n = units_after_a_rescan()
    put("units_after_uut_rescan_taken_directly", f"{n['uut'][1]} of {n['uut'][0]}", "results/campaign*")
    put("units_after_low_rescan_taken_directly", f"{n['low'][1]} of {n['low'][0]}", "results/campaign*")
    t = break_even_vs_window_mixed()
    mf.write_csv(t, os.path.join(out, "table_SC6_break_even_vs_window.csv"))
    src = "table_SC6_break_even_vs_window.csv"
    for r in t.itertuples():
        b = f"{r.scenario}_{r.dataset}_break_even"
        put(f"{b}_over_window5", f"{r.over_window5:.2f} ({r.over_window5_min:.2f} to {r.over_window5_max:.2f}; "
            f"faster in {r.faster_seeds} of {r.seeds} seeds)", src)
        put(f"{b}_deletions_rescanned", f"{r.deletions_rescanned_break_even} of {r.deletions}", src)
        put(f"{b}_deletion_time_s", f"{r.deletion_time_s_break_even:.2f}", src)
        put(f"{r.scenario}_{r.dataset}_window5_deletions_rescanned", f"{r.deletions_rescanned_window5} of {r.deletions_window5}", src)
        put(f"{r.scenario}_{r.dataset}_window5_deletion_time_s", f"{r.deletion_time_s_window5:.2f}", src)
    put("SC6_family_break_even_faster_than_window5_seeds", f"{int(t['faster_seeds'].sum())}/{int(t['seeds'].sum())}", src)
    f = break_even_floor_estimate()
    mf.write_csv(f, os.path.join(out, "table_break_even_floor_estimate.csv"))
    src = "table_break_even_floor_estimate.csv"
    for r in f.itertuples():
        put(f"{r.scenario}_break_even_streams_without_low_rescan", f"{r.without_low_rescan}/{r.streams}", src)
        put(f"{r.scenario}_break_even_first_rho", f"median {r.first_rho_median:.2f} ({r.first_rho_min:.2f} to "
            f"{r.first_rho_max:.2f}; {r.first_decisions} streams)", src)
        put(f"{r.scenario}_remine_rho", f"median {r.remine_rho_median:.2f} ({r.remine_rho_operations} operations)", src)
    put("break_even_streams_without_low_rescan", f"{int(f['without_low_rescan'].sum())}/{int(f['streams'].sum())}", src)
    return t, f


def window_husp_check():
    """Every row of a window arm against the fixed floor's row of the same database, seed, operation
    and iteration: the HUSP counts must be equal. The counts do not depend on the repeat, so a
    repeat the fixed floor was not measured in is compared with its other repeats of the same seed.
    Returns (comparisons, mismatches, rows of a window arm with no fixed-floor row)."""
    n = bad = alone = 0
    for sc in ("SC2", "SC5", "SC6", "SC6D", "SC6B"):
        df = mf.load_scenario(sc, replicates=True, windows=True)
        if df is None:
            continue
        df = df.assign(seed_tag=df["replicate"].str.extract(r"^(s\d+)")[0])
        key = ["dataset", "seed_tag", "op_type", "iteration"]
        ref = df[df["algorithm"] == FIXED].set_index(key)["total_patterns_found"]
        ref = ref[~ref.index.duplicated()]
        for a in [mf.window_arm(w) for w in mf.WINDOWS]:
            x = df[df["algorithm"] == a].set_index(key)["total_patterns_found"]
            r = ref.reindex(x.index)
            has = r.notna().values
            alone += int((~has).sum())
            n += int(has.sum())
            bad += int((x.values[has] != r.values[has]).sum())
    return n, bad, alone


def window_rescans_vs_simulation(t):
    """The SC2 rescans and rescans at UUT of every window against the simulation from the data
    files (window_rule.DEFAULT_TABLE): (matching, compared)."""
    import window_rule
    sim = pd.read_csv(window_rule.DEFAULT_TABLE)
    S = {(r.dataset, int(r.window)): (int(r.rescans_selection), int(r.rescans_at_uut)) for r in sim.itertuples()}
    ok = sum(S.get((r.dataset, int(r.window))) == (r.rescans, r.rescans_at_uut) for r in t.itertuples())
    return ok, len(t)


def window_study(put, out):
    t2 = window_sc2()
    mf.write_csv(t2, os.path.join(out, "table_SC2_window.csv"))
    open(os.path.join(out, "table_SC2_window.tex"), "w", encoding="utf-8").write(window_sc2_tex(t2))
    src = "table_SC2_window.csv"
    for r in t2.itertuples():
        b = f"SC2_window_{r.window}_{r.dataset}"
        put(f"{b}_time", f"{r.time_s:.2f}" + (f" ± {r.time_s_std:.2f}" if pd.notna(r.time_s_std) else "")
            + f" ({r.runs} runs)", src)
        put(f"{b}_over_fixed_floor", f"{r.over_fixed_floor:.2f} ({r.vs_fixed_floor})", src)
        put(f"{b}_over_best_competitor", f"{r.over_best_competitor:.2f} ({r.best_competitor}; {r.vs_best})", src)
        put(f"{b}_rescans", r.rescans, src)
        put(f"{b}_at_uut", r.rescans_at_uut, src)
    for w, g in t2.groupby("window"):
        put(f"SC2_window_{w}_fastest_separated", f"{int((g['vs_best'] == 'separated, faster').sum())}/{len(g)}", src)
    ok, n = window_rescans_vs_simulation(t2)
    put("SC2_window_rescans_match_simulation", f"{ok}/{n}", src)

    lo = window_loo(t2)
    mf.write_csv(lo, os.path.join(out, "table_SC2_window_loo.csv"))
    src = "table_SC2_window_loo.csv"
    for r in lo.itertuples():
        b = f"SC2_loo_{r.dataset}"
        put(f"{b}_w", r.window, src)
        put(f"{b}_over_fixed_floor", f"{r.over_fixed_floor:.2f} ({r.vs_fixed_floor})", src)
        put(f"{b}_over_best_competitor", f"{r.over_best_competitor:.2f} ({r.best_competitor}; {r.vs_best})", src)
        put(f"{b}_fastest", "yes" if r.fastest else "no", src)
    put("SC2_loo_fastest_separated", f"{int(lo['fastest'].sum())}/{len(lo)}", src)

    t5 = window_sc5()
    mf.write_csv(t5, os.path.join(out, "table_SC5_window.csv"))
    src = "table_SC5_window.csv"
    for (w, d), g in t5.groupby(["window", "dataset"]):
        r = g["over_fixed_floor"]
        put(f"SC5_window_{w}_{d}_over_fixed_floor", f"median {r.median():.3f}, {r.min():.3f} to {r.max():.3f}", src)
        put(f"SC5_window_{w}_{d}_vs_best_competitor",
            f"faster {int((g['vs_best'] == 'faster').sum())}, overlapping {int((g['vs_best'] == 'overlapping').sum())}, "
            f"slower {int((g['vs_best'] == 'slower').sum())} of {len(g)}; runs {', '.join(map(str, sorted(set(g['runs']))))}",
            src)
    for w, g in t5.groupby("window"):
        put(f"SC5_window_{w}_faster_than_best", f"{int((g['vs_best'] == 'faster').sum())}/{len(g)}"
            + (" (one run per cell)" if (g["runs"] == 1).all() else ""), src)

    t6 = window_mixed()
    mf.write_csv(t6, os.path.join(out, "table_SC6_window.csv"))
    src = "table_SC6_window.csv"
    for r in t6.itertuples():
        b = f"{r.scenario}_window_{r.window}_{r.dataset}"
        put(f"{b}_over_remine", f"{r.over_remine:.2f} ({r.over_remine_seeds} seeds)", src)
        put(f"{b}_over_fixed_floor", f"{r.over_fixed_floor:.2f} ({r.over_fixed_floor_seeds} seeds)", src)
        put(f"{b}_deletions_after_a_mine_at_uut",
            f"{r.deletions_after_uut_rescanned} of {r.deletions_after_uut} rescanned", src)

    n, bad, alone = window_husp_check()
    put("window_husp_check_comparisons", n, "table_SC2_window.csv")
    put("window_husp_check_mismatches", bad, "table_SC2_window.csv")
    put("window_husp_check_rows_without_reference", alone, "table_SC2_window.csv")
    return t2, lo, t5, t6



def assembly_keys(put):
    """The check that the seven SPMF databases assembled from the SPMF files and release
    v2.0.0-utilities equal the files the results were measured on
    (results/invariant-dataset-assembly, analysis/check_database_assembly.py); the latest record.
    A record that is missing or did not finish gives a status key and no counts."""
    runs = sorted(d for d in glob.glob(os.path.join(mf.DATA_DIR, "invariant-dataset-assembly", "*"))
                  if os.path.isdir(d))
    src = "invariant-dataset-assembly/assembly.csv"
    if not runs:
        put("dataset_assembly_status", "missing", src)
        return
    run = runs[-1]
    meta = os.path.join(run, "run_meta.json")
    code = json.load(open(meta, encoding="utf-8")).get("exit_code") if os.path.exists(meta) else None
    put("dataset_assembly_status", "finished" if code == 0 else ("not finished" if code is None else f"exit {code}"), src)
    if code is None:
        return
    t = pd.read_csv(os.path.join(run, "assembly.csv"))
    sp = pd.read_csv(os.path.join(run, "spmf_files.csv"))
    put("dataset_assembly_databases", len(sp), src)
    put("dataset_assembly_spmf_files_matching", f"{int((sp['spmf_sha256'] == sp['spmf_sha256_in_release']).sum())}/{len(sp)}", src)
    put("dataset_assembly_files_compared", len(t), src)
    put("dataset_assembly_files_identical_to_pinned", f"{int(t['identical_to_pinned'].sum())}/{len(t)}", src)
    put("dataset_assembly_files_identical_to_measured_release",
        f"{int(t['identical_to_measured_release'].sum())}/{len(t)}", src)


# The databases whose quantities and unit prices come from the source records (src/common/Datasets.java,
# tafeng/ and dunnhumby/); the others take the generated utilities of release v2.0.0-utilities of
# tran-minh-thai/huspm-datasets (seed 42, environment.lock.json).
MEASURED_UTILITIES = ("TAFENG", "DUNNHUMBY")
# Replayed from a log, measured in SC11 alone (common.Datasets.replayed()): measured unit prices, every
# quantity 1; the shape is that of the database after the last day (results-invariant/onlineretail-stats).
REPLAYED = ("ONLINERETAIL",)


def datasets_table(put, out):
    """The database table: the shape of each database counted on the data files
    (results/invariant-database-stats, analysis/database_stats.py) with D_init and the default UUT
    of common.Datasets."""
    path = os.path.join(mf.DATA_DIR, "invariant-database-stats", "database_stats.csv")
    st = pd.read_csv(path).set_index("dataset")
    src = "table_datasets.csv"
    rows = []
    for d in mf.ALL_DATASETS:
        r, v = st.loc[d], mf.DATASETS[d]
        rows.append(dict(dataset=d, sequences=int(r["sequences"]), items=int(r["items_occurring"]),
                         max_item_id=int(r["max_item_id"]), avg_length=float(r["items_per_sequence"]),
                         elements_per_sequence=float(r["elements_per_sequence"]),
                         items_per_element=float(r["items_per_element"]), total_utility=float(r["total_utility"]),
                         d_init=v["d_init"], default_uut=v["default_uut"],
                         utilities="measured" if d in MEASURED_UTILITIES else "generated"))
    for d in REPLAYED:
        recs = sorted(glob.glob(os.path.join(mf.REPO_DIR, "results-invariant", "onlineretail-stats", "*", "database_stats.csv")))
        if not recs or d not in mf.DATASETS:
            print(f"[not written] the row of {d} in table_databases.tex: no record or no entry in common.Datasets")
            continue
        r, v = pd.read_csv(recs[-1]).set_index("dataset").loc[d], mf.DATASETS[d]
        rows.append(dict(dataset=d, sequences=int(r["sequences"]), items=int(r["items_occurring"]),
                         max_item_id=int(r["max_item_id"]), avg_length=float(r["items_per_sequence"]),
                         elements_per_sequence=float(r["elements_per_sequence"]),
                         items_per_element=float(r["items_per_element"]), total_utility=float(r["total_utility"]),
                         d_init=v["d_init"], default_uut=v["default_uut"], utilities="replayed"))
    t = pd.DataFrame(rows)
    mf.write_csv(t, os.path.join(out, "table_datasets.csv"))
    # One table for the databases and the thresholds of SC1 and SC3: the four thresholds take the
    # place of the default, which is always the second of them (checked here, so that the column
    # headed "default" cannot name another).
    for d in list(t["dataset"]):
        sweep = mf.DATASETS[d]["sweep"]
        if len(sweep) != 4 or pct4(f"{sweep[1]:.6f}") != pct4(f"{mf.DATASETS[d]['default_uut']:.6f}"):
            sys.exit(f"table_databases.tex: on {d} the default UUT {mf.DATASETS[d]['default_uut']} is not "
                     f"the second of the four thresholds {sweep}")
    two = lambda a, b: f"\\begin{{tabular}}[b]{{@{{}}r@{{}}}}{a}\\\\{b}\\end{{tabular}}"
    # Two parts, as the text width of sn-jnl (372 pt) does not hold the twelve columns at the class's
    # table size: written as one, the table is 22.5 pt wider than the text (measured). (a) the size and
    # shape of each database, (b) its four thresholds; both parts list the databases in the same order.
    part_a = ["\\begin{tabular*}{\\textwidth}{@{\\extracolsep\\fill}lrrrrrrr@{}}\\toprule",
              f"Database & $|D|$ & $|I|$ & {two('Elem./', 'seq.')} & {two('Items/', 'seq.')} & "
              f"{two('Items/', 'elem.')} & $\\TU(D)$ & $|D_{{\\mathrm{{init}}}}|$ \\\\\\midrule"]
    part_b = ["\\begin{tabular*}{\\textwidth}{@{\\extracolsep\\fill}lrrrr@{}}\\toprule",
              " & \\multicolumn{4}{c@{}}{$\\UUT$ (\\%)} \\\\\\cmidrule(l){2-5}",
              "Database & & default & & \\\\\\midrule"]
    for r in t.itertuples():
        tu = f"{int(half_up(r.total_utility, 0)):,}"
        # the source of the utilities is stated in the text; only the retail log is marked
        mark = {"replayed": "$^{\\dagger}$"}.get(r.utilities, "")
        part_a.append(f"{r.dataset}{mark} & {r.sequences:,} & {r.items:,} & {half_up(r.elements_per_sequence)} & "
                      f"{half_up(r.avg_length)} & {half_up(r.items_per_element)} & {tu} & {r.d_init:,} \\\\")
        part_b.append(f"{r.dataset}{mark} & "
                      + " & ".join(pct4(f"{v:.6f}") for v in mf.DATASETS[r.dataset]["sweep"]) + " \\\\")
        b = f"DB_{r.dataset}"
        put(f"{b}_sequences", f"{r.sequences:,}", src)
        put(f"{b}_items", f"{r.items:,}", src)
        put(f"{b}_max_item_id", f"{r.max_item_id:,}", src)
        put(f"{b}_avg_length", half_up(r.avg_length), src)
        put(f"{b}_elements_per_sequence", half_up(r.elements_per_sequence), src)
        put(f"{b}_items_per_element", half_up(r.items_per_element), src)
        put(f"{b}_total_utility", tu, src)
        put(f"{b}_sequences_after_dinit", f"{r.sequences - r.d_init:,}", src)
    part_a[-1] += "\\bottomrule"
    part_b[-1] += "\\bottomrule"
    lines = (["\\begin{table}[htbp]\\centering", "\\setlength{\\tabcolsep}{3pt}",
              "\\caption{Databases and thresholds}\\label{tab:datasets}",
             ] + panel_label(part_a, "(a) Databases") + ["\\end{tabular*}",
              "\\par\\medskip",
             ] + panel_label(part_b, "(b) Thresholds") + ["\\end{tabular*}",
              "\\par\\smallskip "
              + ("$^{\\dagger}$\\,Retail log; $|D|$ after its last day. "
                 if (t["utilities"] == "replayed").any() else "")
              # SC1 and SC3 sweep the four thresholds; every other scenario mines at the default
              # (AutomatedExperimentRunner: ds.suSweep in SC1 and SC3 only, ds.defaultSu elsewhere)
              + "$\\UUT$: thresholds of the single mining runs; the streams use the default.",
              "\\end{table}", ""])
    open(os.path.join(out, "table_databases.tex"), "w", encoding="utf-8").write("\n".join(lines))
    for old in ("table_datasets.tex", "table_thresholds.tex"):   # merged into table_databases.tex
        if os.path.exists(os.path.join(out, old)):
            os.remove(os.path.join(out, old))


def repeated_sequence_keys(put):
    """BMS1's most repeated long sequence and the longer sequences that contain it
    (results/invariant-repeated-sequences, analysis/repeated_sequences.py)."""
    base = os.path.join(mf.DATA_DIR, "invariant-repeated-sequences")
    g = pd.read_csv(os.path.join(base, "BMS1_repeated.csv"))
    src = "invariant-repeated-sequences/BMS1_repeated.csv"
    core = g.sort_values(["copies", "length"], ascending=False).iloc[0]
    holders = g[g["contains_core"].astype(str) == "True"]
    others = holders.drop(core.name)
    tu = float(re.search(r"TU\(D\) (\d+)", open(os.path.join(base, "console.txt"), encoding="utf-8").read()).group(1))
    put("BMS1_repeated_core_length", int(core["length"]), src)
    put("BMS1_repeated_core_copies", int(core["copies"]), src)
    put("BMS1_repeated_containing_lengths", ", ".join(str(int(x)) for x in others["length"]), src)
    put("BMS1_repeated_containing_copies", int(others["copies"].sum()), src)
    put("BMS1_repeated_sequences", int(holders["copies"].sum()), src)
    put("BMS1_repeated_in_d_init", int(holders["in_d_init"].sum()), src)
    put("BMS1_repeated_share_of_tu_pct", half_up(100 * holders["utility"].sum() / tu), src)


# ------------------------------------------------------------------------------ SC2 inference
BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 20261016


def _sc2_run_totals():
    """(database, arm) -> SC2 time summed over the increments, one value per replicate that
    finished every increment."""
    df = mf.load_scenario("SC2", replicates=True)
    inc = df[mf.is_inc(df)]
    return {k: v for k, v in _run_totals(inc, ["dataset"]).items() if v}


def bootstrap_ratio_samples(a, b, resamples=BOOTSTRAP_RESAMPLES, seed=BOOTSTRAP_SEED):
    """The resampled values of mean(a) / mean(b), each side resampled with replacement on its own."""
    rng = np.random.default_rng(seed)
    a, b = np.asarray(a, float), np.asarray(b, float)
    ra = rng.choice(a, size=(resamples, len(a)), replace=True).mean(axis=1)
    rb = rng.choice(b, size=(resamples, len(b)), replace=True).mean(axis=1)
    return ra / rb


def bootstrap_ratio(a, b, resamples=BOOTSTRAP_RESAMPLES, seed=BOOTSTRAP_SEED):
    """95% percentile interval of mean(a) / mean(b), each side resampled with replacement on
    its own (the runs of two arms are independent)."""
    lo, hi = np.percentile(bootstrap_ratio_samples(a, b, resamples, seed), [2.5, 97.5])
    return float(lo), float(hi)


def sign_test_p(wins, n):
    """One-sided sign test: the probability of at least `wins` successes in n fair coin tosses."""
    from math import comb
    return sum(comb(n, i) for i in range(wins, n + 1)) / 2 ** n


def sc2_own_uut(put):
    """SC2, remining with the proposal's own miner at UUT (OWN_UUT) against the method, per
    database: the ratio of the mean times over the increments, the extremes over the runs (the
    arm's fastest run over the method's slowest, and its slowest over the method's fastest),
    whether every run of one side is beyond every run of the other, and the explored nodes summed
    over the increments' mines of both arms in the main run. Both arms run the same miner and
    count nodes the same way (root items stopped at once included)."""
    T = _sc2_run_totals()
    df = mf.load_scenario("SC2")
    inc = df[mf.is_inc(df)]
    src = "table_SC2_inference.csv"
    for d in in_win_order((k[0] for k in T if k[1] == P and (k[0], OWN_UUT) in T), "SC2 own-UUT keys"):
        p, q = T[(d, P)], T[(d, OWN_UUT)]
        k = f"SC2_{OWN_UUT}_over_proposal_{d}"
        # the ratio of the means itself is SC2_<arm>_over_proposal_<db> of sc2_speedups
        put(f"{k}_min", f"{min(q) / max(p):.2f}", src)
        put(f"{k}_max", f"{max(q) / min(p):.2f}", src)
        side = _side(q, p)
        put(f"{k}_separation", {"separated, faster": f"separated, {OWN_UUT} faster",
                                "separated, slower": "separated, the method faster"}.get(side, side), src)
        put(f"{k}_runs", f"{len(q)} and {len(p)}", src)
        for a, tag in ((OWN_UUT, "own"), (P, "proposal")):
            g = inc[(inc["dataset"] == d) & (inc["algorithm"] == a)]
            put(f"SC2_{OWN_UUT}_{d}_nodes_{tag}", int(g["explored_nodes"].sum()), "table_SC2_totals.csv")


def sc2_inference(put, out):
    """Every SC2 arm against the method, per database: the ratio of the mean times (arm over
    method), the arm's fastest run over the method's slowest, a bootstrap interval for the ratio,
    and the runs behind each side; then a one-sided sign test over the streams for 'the method is
    faster than its closest competitor on every stream'."""
    T = _sc2_run_totals()
    rivals = [a for a in SC2_COMPETITORS if a != P]
    rows = []
    for d in in_win_order((k[0] for k in T if k[1] == P), "table_SC2_inference.csv"):
        p = T[(d, P)]
        for a in rivals + ISOLATION_ARMS + [FIXED]:
            if (d, a) not in T:
                continue
            q = T[(d, a)]
            lo, hi = bootstrap_ratio(q, p)
            rows.append(dict(dataset=d, arm=a, competitor=a in rivals, runs_method=len(p), runs_arm=len(q),
                             method_s=np.mean(p), arm_s=np.mean(q), ratio=np.mean(q) / np.mean(p),
                             fastest_over_slowest=min(q) / max(p), ci_low=lo, ci_high=hi))
    t = pd.DataFrame(rows)
    mf.write_csv(t, os.path.join(out, "table_SC2_inference.csv"))
    src = "table_SC2_inference.csv"
    for r in t.itertuples():
        b = f"SC2_inference_{r.arm}_over_proposal_{r.dataset}"
        put(f"{b}_ratio", f"{r.ratio:.2f}", src)
        put(f"{b}_fastest_over_slowest", f"{r.fastest_over_slowest:.2f}", src)
        put(f"{b}_ci95", f"{r.ci_low:.2f} to {r.ci_high:.2f}", src)
        put(f"{b}_runs", f"{r.runs_arm} and {r.runs_method}", src)
    comp = t[t["competitor"]]
    closest = comp.loc[comp.groupby("dataset")["ratio"].idxmin()]
    wins = int((closest["ratio"] > 1).sum())
    put("SC2_sign_test_streams", f"{wins}/{len(closest)}", src)
    put("SC2_sign_test_p", f"{sign_test_p(wins, len(closest)):.4f}", src)
    for r in closest.itertuples():
        put(f"SC2_inference_closest_{r.dataset}", f"{r.arm}: {r.ratio:.2f}, fastest over slowest "
            f"{r.fastest_over_slowest:.2f}, interval {r.ci_low:.2f} to {r.ci_high:.2f} "
            f"({r.runs_arm} and {r.runs_method} runs)", src)
    # The published baselines and remining below the threshold, without remining at the threshold
    # with the proposal's own miner: the streams where the method is faster than all of them, with
    # an interval above 1, and the closest of them; then the streams where remining at the threshold
    # is faster, with an interval below 1.
    pub = comp[comp["arm"] != OWN_UUT]
    near = pub.loc[pub.groupby("dataset")["ratio"].idxmin()]
    ahead = near[near["ci_low"] > 1]
    put("SC2_faster_than_published_and_remine_below_streams", f"{len(ahead)}/{len(near)}", src)
    m = near.loc[near["ratio"].idxmin()]
    put("SC2_closest_published_or_remine_below", f"{m.arm} on {m.dataset}: {m.ratio:.2f}, interval "
        f"{m.ci_low:.2f} to {m.ci_high:.2f}", src)
    own = comp[(comp["arm"] == OWN_UUT) & (comp["ci_high"] < 1)]
    put("SC2_remine_uut_faster_streams", f"{len(own)}/{int(comp['dataset'].nunique())}"
        + (f" ({', '.join(own['dataset'])})" if len(own) else ""), src)
    return t

def half_up(value, digits=2):
    """value to the given decimals, rounded half up on its decimal string: in binary 8.995
    lies just below itself and would print 8.99."""
    from decimal import Decimal, ROUND_HALF_UP
    return format(Decimal(repr(float(value))).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP), "f")


def pct4(value):
    """A ratio written as a percentage with four significant digits, rounded half up on its
    decimal string (not on the binary float)."""
    from decimal import Decimal, ROUND_HALF_UP
    d = Decimal(str(value)) * 100
    exp = d.adjusted() - 3                       # keep four significant digits
    q = d.quantize(Decimal(1).scaleb(exp), rounding=ROUND_HALF_UP)
    return format(q, "f")


def memory_guard_stops(put):
    """SC2 arms stopped by the harness's memory guard (AutomatedExperimentRunner, MEM_SAFE_FRACTION):
    the increment after which they stopped and the heap free at that point, read from the
    warning the guard writes to run.err."""
    for tree in (mf.TIMING_TREE, mf.MEMORY_TREE):
        for err in sorted(glob.glob(os.path.join(mf.DATA_DIR, tree, "SC2", "*", "*", "run.err"))):
            m = re.search(r"protect the main thread \[(.+?)/(.+?)/SC2_INC\] availableMB=(\d+)",
                          open(err, encoding="utf-8", errors="replace").read())
            if not m:
                continue
            algo, ds, free = m.group(1), m.group(2), int(m.group(3))
            h = re.search(r"Heap max: (\d+) MB", open(os.path.join(os.path.dirname(err), "run.log"),
                                                     encoding="utf-8", errors="replace").read())
            if not h:
                raise ValueError(f"no heap size in the run.log next to {err}")
            heap_mb = int(h.group(1))
            csv = glob.glob(os.path.join(os.path.dirname(err), "*.csv"))[0]
            rows = pd.read_csv(csv)
            done = int((rows["op_type"].astype(str) == "SC2_INC").sum())
            src = os.path.relpath(err, mf.DATA_DIR).replace(os.sep, "/")
            k = f"SC2_{'mem_' if tree == mf.MEMORY_TREE else ''}{ds}_{algo}_guard"
            put(f"{k}_increments_done", done, src)
            if tree == mf.TIMING_TREE:
                # the time of the increments this same run finished before the guard stopped it
                inc = rows[(rows["op_type"].astype(str) == "SC2_INC") & (pd.to_numeric(rows["runtime_ms"]) >= 0)]
                put(f"{k}_time_until_stop_s", half_up(inc["runtime_ms"].sum() / 1000), src)
            put(f"{k}_free_mb", free, src)
            put(f"{k}_free_pct", f"{100 * free / heap_mb:.1f}", src)
            put(f"{k}_live_gb", f"{(heap_mb - free) / 1024:.1f}", src)


def bms1_whole(put):
    """BMS1 on the whole database, the reason it is measured in SC1 alone."""
    d = os.path.join(mf.DATA_DIR, "thresholds", "bms1-whole")
    path = os.path.join(d, "thresholds-pc-thai.csv")
    if not os.path.exists(path):
        print(f"[missing] {path}: no BMS1 whole-database keys")
        return
    src = "thresholds/bms1-whole"
    for _, r in pd.read_csv(path).iterrows():
        tag = pct4(r["uut"])
        if r["status"] == "ok":
            put(f"BMS1_whole_uut_{tag}_patterns", int(r["patterns"]), src)
        else:
            put(f"BMS1_whole_uut_{tag}_status", r["status"], src)
    first = open(os.path.join(d, "console.txt"), encoding="utf-8").readline()
    m = re.match(r"budgets: ([\d,]+) candidates", first)
    if not m:
        raise ValueError(f"no candidate budget in the first line of {d}/console.txt: {first!r}")
    put("BMS1_whole_candidate_budget", m.group(1), src)


def replicate_layout():
    """Which runs every arm has: one row per tree kind (timing, memory, sampled memory), scenario,
    database and arm, with the number of finished runs and their replicates (s<seed index>r<repeat>;
    the main tree is s0r0) and the number of deferred ones (a DEFERRED file in place of a run). Read
    from the DONE and DEFERRED files of results/campaign*, so docs/experiments.md states no count."""
    kinds = (("timing", "campaign"), ("memory", "campaign-mem"), ("memory, sampled", "campaign-mem-sampled"))
    cells = {}
    for kind, tree in kinds:
        roots = [("s0r0", os.path.join(mf.DATA_DIR, tree))]
        roots += [(os.path.basename(d), d) for d in sorted(glob.glob(os.path.join(mf.DATA_DIR, tree + "-replicates", "s*r*")))]
        for rep, root in roots:
            for name, slot in (("DONE", 0), ("DEFERRED", 1)):
                for f in glob.glob(os.path.join(root, "*", "*", "*", name)):
                    sc, db, arm = f.replace(os.sep, "/").split("/")[-4:-1]
                    cells.setdefault((kind, sc, db, arm), ([], []))[slot].append(rep)
    order = lambda r: (int(re.match(r"s(\d+)r(\d+)", r).group(1)), int(re.match(r"s(\d+)r(\d+)", r).group(2)))
    rows = [dict(tree=k[0], scenario=k[1], dataset=k[2], algorithm=k[3], runs=len(v[0]),
                 replicates=" ".join(sorted(v[0], key=order)), deferred=" ".join(sorted(v[1], key=order)))
            for k, v in sorted(cells.items())]
    return pd.DataFrame(rows)


def sc1_runtime_runs_keys(put, out, src="table_SC1_runtime_replicates.csv"):
    """The runs behind the means of the SC1 runtime table, read from the replicate table that
    make_figures wrote before this module runs, over the cells the table prints (a finished run
    in a column of SC1_TABLE_ORDER). SC1_runtime_runs_common is the most common number of runs;
    SC1_runtime_runs_<algorithm>_<database> the number of every cell that differs from it;
    SC1_runtime_runs_other_<database> the algorithms of such cells in table order; and
    SC1_runtime_runs the phrase in the form of the SC2 table keys."""
    path = os.path.join(out, src)
    if not os.path.exists(path):
        print(f"[not written] SC1_runtime_runs: {path} does not exist")
        return
    tab = pd.read_csv(path)
    tab = tab[tab["algorithm"].isin(mf.SC1_TABLE_ORDER) & (tab["n"] > 0)]
    if tab.empty:
        print(f"[not written] SC1_runtime_runs: {path} has no finished cell of the SC1 table")
        return
    ns = {(r.dataset, r.algorithm): int(r.n) for r in tab.itertuples()}
    counts = list(ns.values())
    common = max(set(counts), key=counts.count)
    put("SC1_runtime_runs_common", common, src)
    words = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five"}
    word = lambda n: words.get(n, str(n))
    other = []
    for d in [d for d in mf.ALL_DATASETS if d in set(tab["dataset"])]:
        algos = [a for a in mf.SC1_TABLE_ORDER if (d, a) in ns and ns[(d, a)] != common]
        for a in algos:
            put(f"SC1_runtime_runs_{a}_{d}", ns[(d, a)], src)
            other.append(f"{mf.ALGO_LABEL.get(a, a)} on {d} ({word(ns[(d, a)])})")
        if algos:
            labels = [mf.ALGO_LABEL.get(a, a) for a in algos]
            put(f"SC1_runtime_runs_other_{d}",
                labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + " and " + labels[-1], src)
    put("SC1_runtime_runs", f"mean and standard deviation of {word(common)} runs"
        + (f", except {'; '.join(other)}" if other else ""), src)


def sc2_rescan_gap_keys(put, region, pairs):
    """Differences in rescans on SC2 (fixed lower threshold): Pre-HUSPM-TSU and Pre-HUSPM-SWUmax minus
    the joint rule, per database and for each group of databases that share a difference (key named after
    the group, so a sentence naming a group that has split cites a key that no longer exists and the check of
    the manuscript fails), and the extremes of alpha and of the gain over the databases outside
    PREDICTED_LARGEST, with the database that attains them."""
    src = "table_SC2_operating_region.csv"
    t = region.set_index("dataset")
    tsu = {d: int(t.loc[d, "rescans_tsu"] - t.loc[d, "rescans"]) for d in t.index
           if pd.notna(t.loc[d, "rescans_tsu"]) and t.loc[d, "increments"] == 100}
    swu = {d: int(t.loc[d, "rescans_swumax"] - t.loc[d, "rescans"]) for d in pairs}
    for d, v in tsu.items():
        put(f"SC2_rescans_TSU_minus_joint_{d}", v, src)
    for d, v in swu.items():
        put(f"SC2_rescans_SWUmax_minus_joint_{d}", v, src)
    groups = {}
    for d, v in tsu.items():
        groups.setdefault(v, []).append(d)
    for v, ds in groups.items():
        if len(ds) > 1:
            put("SC2_rescans_TSU_minus_joint_" + "_".join(sorted(ds)), v, src)
    put("SC2_joint_eq_swumax", sum(v == 0 for v in swu.values()), src)
    # streams where the method (with its threshold selection) rescans at every increment and mines each
    # rescan at the threshold, and streams where both Pre-HUSPM-TSU and the joint rule at the fixed lower
    # threshold rescan at every increment: one key named after the whole group, valued the increments
    full = t[t["increments"] == 100]
    at_uut = sorted(d for d in full.index if full.loc[d, "method_rescans"] == 100
                    and full.loc[d, "method_rescans_at_uut"] == 100)
    if at_uut:
        put("SC2_FloorSelect_all_at_threshold_" + "_".join(at_uut), 100, src)
    for d in full.index:
        if full.loc[d, "rescans"] == 100 and full.loc[d, "rescans_tsu"] == 100:
            put(f"SC2_rescans_TSU_and_joint_all_increments_{d}", 100, src)
    put("SC2_joint_eq_swumax_databases", " ".join(sorted(d for d, v in swu.items() if v == 0)), src)
    others = [d for d in t.index if d not in mf.PREDICTED_LARGEST and pd.notna(t.loc[d, "alpha_median"])]
    if others:
        a = t.loc[others, "alpha_median"]
        g = t.loc[others, "gain_at_decisions"].dropna()
        put("SC2_alpha_decisions_others_max_median_pct", f"{100 * a.max():.1f}", src)
        put("SC2_alpha_decisions_others_min_median_pct", f"{100 * a.min():.1f}", src)
        put("SC2_alpha_decisions_others_min_dataset", a.idxmin(), src)
        put("SC2_gain_decisions_others_min", f"{g.min():.2f}", src)
        put("SC2_gain_decisions_others_max", f"{g.max():.2f}", src)
        put("SC2_gain_decisions_others_max_dataset", g.idxmax(), src)


THRESHOLD_SCAN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "src", "experiments", "ThresholdScan.java")


def threshold_probe_keys(put, path=THRESHOLD_SCAN):
    """The rule that chose the four thresholds of every database, read from experiments.ThresholdScan
    itself (not restated): the target pattern counts on D_init, the acceptance band, the two budgets at
    which a probe is abandoned, and the share of the D_init count the whole database must keep. A
    constant that is not found, or found more than once, stops the run."""
    src = os.path.relpath(path, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    text = open(path, encoding="utf-8").read()

    def one(pattern):
        m = re.findall(pattern, text)
        if len(m) != 1:
            raise ValueError(f"{src}: {len(m)} matches of {pattern!r}, one expected")
        return m[0]
    cand = int(one(r'Long\.getLong\("scan\.maxCandidates", ([\d_]+)L\)').replace("_", ""))
    budget_ms = int(one(r"private static long budgetMs = ([\d_]+)L;").replace("_", ""))
    traj = float(one(r"TRAJECTORY_MIN_RATIO = ([\d.]+);"))
    tol = set(re.findall(r"Math\.max\(1, target \* ([\d.]+)\)", text))
    if len(tol) != 1:
        raise ValueError(f"{src}: the acceptance band is written as {sorted(tol)}, one value expected")
    tol = float(tol.pop())
    targets = re.findall(r'\{"([A-Z0-9]+)",\s+new int\[\]\{([\d, ]+)\}\}', text)
    if not targets:
        raise ValueError(f"{src}: no target pattern counts found")
    put("threshold_probe_candidate_budget", f"{cand:,}", src)
    put("threshold_probe_time_limit_s", f"{budget_ms // 1000}", src)
    put("threshold_probe_acceptance_pct", f"{100 * tol:g}", src)
    put("threshold_probe_trajectory_min_pct", f"{100 * traj:g}", src)
    for name, counts in targets:
        put(f"DB_{name}_threshold_target_patterns", "; ".join(f"{int(c):,}" for c in counts.split(",")), src)



def panel_label(part, label):
    """Put the label of a table part, "(a) ...", as the first row of its tabular, above \\toprule.
    sn-jnl sets the caption of a table at its first tabular, so a label written before that tabular
    prints above the caption (measured on the manuscript)."""
    i = next((k for k, x in enumerate(part) if x.startswith("\\begin{tabular*}")), None)
    if i is None:
        sys.exit(f"panel_label: no tabular* in the part labelled {label}")
    head = part[i]
    m = re.match(r"^(\\begin\{tabular\*\}\{\\textwidth\}\{(.*)\})\\toprule$", head)
    if not m:
        sys.exit(f"panel_label: the part does not open with a tabular* and \\toprule: {head}")
    ncol = len(re.findall(r"[lrc]", re.sub(r"@\{[^{}]*(\{[^{}]*\})?[^{}]*\}", "", m.group(2))))
    return part[:i] + [m.group(1), f"\\multicolumn{{{ncol}}}{{@{{}}l}}{{{label}}} \\\\\\toprule"] + part[i + 1:]


def export_all(out_dir=None):
    out = out_dir or mf.OUT_DIR
    os.makedirs(out, exist_ok=True)
    nums = []

    def put(key, value, source):
        nums.append(dict(key=key, value=value, source=source))
    threshold_probe_keys(put)

    summ, geo = static_tables()
    mf.write_csv(summ, os.path.join(out, "table_static_summary.csv"))
    mf.write_csv(geo, os.path.join(out, "table_static_geomean.csv"))
    for _, r in summ.iterrows():
        k = f"{r['scenario']}_{'all' if r['scope'].startswith('all') else 'default'}"
        put(f"{k}_proposal_fastest", f"{r['proposal_fastest']}/{r['cells']}", "table_static_summary.csv")
        # a win counts as separated when every run of the proposal beats every run of the
        # fastest baseline; a tie is a cell whose runs overlap those of the fastest baseline
        put(f"{k}_proposal_fastest_separated", f"{r['proposal_fastest_separated']}/{r['cells']}",
            "table_static_summary.csv")
        put(f"{k}_ties_with_fastest_baseline", f"{r['ties']}/{r['cells']}", "table_static_summary.csv")
        if r["separated_cells"]:
            put(f"{k}_proposal_fastest_separated_cells", r["separated_cells"], "table_static_summary.csv")
        if r["tie_cells"]:
            put(f"{k}_tie_cells", r["tie_cells"], "table_static_summary.csv")
        put(f"{k}_pairs_agree", f"{r['pairs_agree']}/{r['pairs']}", "table_static_summary.csv")
    for _, r in geo.iterrows():
        k = f"{r['scenario']}_{'all' if r['scope'].startswith('all') else 'default'}"
        put(f"{k}_geomean_{r['baseline']}", f"{r['geomean_over_proposal']:.2f}", "table_static_geomean.csv")
        put(f"{k}_baseline_faster_{r['baseline']}", f"{r['cells_baseline_faster']}/{r['cells']}",
            "table_static_geomean.csv")
        if r["baseline_faster_on"]:
            put(f"{k}_baseline_faster_on_{r['baseline']}", r["baseline_faster_on"], "table_static_geomean.csv")

    tightness_keys(put)
    warmup_effect_keys(put)
    fs, fi = fidelity()
    for name, t in (("table_PreHUSPM_fidelity.csv", fs), ("table_PreHUSPM_fidelity_increments.csv", fi)):
        if len(t):
            mf.write_csv(t, os.path.join(out, name))
        else:
            if os.path.exists(os.path.join(out, name)):
                os.remove(os.path.join(out, name))
            print(f"[not written] {name}: no run in {FIDELITY_DIR}")
    if len(fs):
        fidelity_keys(put, fs, fi)

    at_uut = static_at_uut()
    if len(at_uut):
        mf.write_csv(at_uut, os.path.join(out, "table_static_joint_miner_uut.csv"))
        static_at_uut_keys(put, at_uut)

    c4 = sc4_cells()
    mf.write_csv(c4, os.path.join(out, "table_SC4_cells.csv"))
    rr = sc4_ratio(c4)
    if len(rr):
        put("SC4_prelarge_ratio_min", f"{rr.min():.0f}", "table_SC4_cells.csv")
        put("SC4_prelarge_ratio_max", f"{rr.max():.0f}", "table_SC4_cells.csv")
        put("SC4_prelarge_ratio_cells", len(rr), "table_SC4_cells.csv")

    m2 = sc2_memory()
    mf.write_csv(m2, os.path.join(out, "table_SC2_memory.csv"))
    if len(m2):
        lead = m2[m2["least_retained"]]
        put("SC2_memory_proposal_least", f"{int((lead['algorithm'] == P).sum())}/{lead['dataset'].nunique()}",
            "table_SC2_memory.csv")
        tied = [d for d, g in lead.groupby("dataset") if P in set(g["algorithm"]) and len(g) > 1]
        put("SC2_memory_proposal_least_tied", "; ".join(
            f"{d} with {', '.join(sorted(set(lead[lead['dataset'] == d]['algorithm']) - {P}))}" for d in tied) or "none",
            "table_SC2_memory.csv")
        sc2_memory_keys(put, m2)

    # SC1 live set, each baseline over the proposal: geometric mean, and the cells where the
    # baseline holds less or more, split by whether its measurements and the proposal's
    # overlap (two measurements per cell where the live set was measured twice)
    mr = mf.memory_ratios()
    if mr is not None:
        for r in mr.itertuples():
            k = f"SC1_mem_{'all' if r.scope.startswith('all') else 'default'}_{r.baseline}"
            src = "table_SC1_memory_ratios.csv"
            put(f"{k}_geomean", f"{r.geomean_ratio:.3g}", src)
            put(f"{k}_cells_used", f"{r.cells_used}/{r.cells}", src)
            put(f"{k}_holds_less", f"{r.baseline_holds_less}/{r.cells_used}", src)
            for col in ("less_separated", "less_overlapping", "less_one_run",
                        "more_separated", "more_overlapping", "more_one_run", "equal"):
                put(f"{k}_{col}", int(getattr(r, col)), src)
            if r.overlapping_cells:
                put(f"{k}_overlapping_cells", r.overlapping_cells, src)

    c5 = sc5_cells()
    mf.write_csv(c5, os.path.join(out, "table_SC5_cells.csv"))
    if len(c5):
        put("SC5_proposal_fastest", f"{int((c5['fastest'] == P).sum())}/{len(c5)}", "table_SC5_cells.csv")
        for state in ("separated", "overlapping", "behind", "one run"):
            put(f"SC5_runs_vs_closest_{state.replace(' ', '_')}", f"{int((c5['runs_vs_closest'] == state).sum())}/{len(c5)}",
                "table_SC5_cells.csv")
        for d, g in c5.groupby("dataset"):
            put(f"SC5_{d}_closest_over_proposal_min", f"{g['closest_over_proposal'].min():.3f}", "table_SC5_cells.csv")
            # the closest arm's fastest run over the proposal's slowest: the margin no run of either side undoes
            put(f"SC5_{d}_closest_fastest_over_proposal_slowest_min",
                f"{(g['closest_s_min'] / g['proposal_s_max']).min():.3f}", "table_SC5_cells.csv")
            put(f"SC5_{d}_runs", f"proposal {', '.join(map(str, sorted(set(g['runs_proposal']))))}; "
                f"closest {', '.join(map(str, sorted(set(g['runs_closest']))))}", "table_SC5_cells.csv")
            # the fastest way of remining per cell (Remine, Remine-HUSP-ULL, Remine-HUSP-SP, Remine-own-UUT)
            src5 = "table_SC5_cells.csv"
            cr = g["closest_remine_over_proposal"]
            put(f"SC5_{d}_closest_remine_over_proposal_mean", f"{cr.mean():.3f}", src5)
            put(f"SC5_{d}_closest_remine_over_proposal_min", f"{cr.min():.3f}", src5)
            put(f"SC5_{d}_closest_remine_over_proposal_max", f"{cr.max():.3f}", src5)
            put(f"SC5_{d}_closest_remine_fastest_over_proposal_slowest_min",
                f"{g['closest_remine_fastest_over_proposal_slowest'].min():.3f}", src5)
            put(f"SC5_{d}_closest_remine_arms", "; ".join(
                f"{a} {int((g['closest_remine'] == a).sum())}" for a in REMINE_ARMS if (g["closest_remine"] == a).any()), src5)
            put(f"SC5_{d}_closest_remine_proposal_behind_or_overlapping",
                f"{int(g['runs_vs_closest_remine'].isin(['behind', 'overlapping']).sum())}/{len(g)}", src5)
            put(f"SC5_{d}_closest_remine_runs", f"proposal {', '.join(map(str, sorted(set(g['runs_proposal']))))}; "
                f"remining {', '.join(map(str, sorted(set(g['runs_closest_remine']))))}", src5)
        # the runs behind every arm of the SC5 tables, per database (one value when every cell has it)
        rn = {}
        for (d, k, sh, a), v in sc5_run_totals().items():
            if a in REMINE_ARMS + [P, FIXED]:
                rn.setdefault((d, a), set()).add(len(v))
        for (d, a), ns in sorted(rn.items()):
            put(f"SC5_{d}_runs_{a}", ", ".join(map(str, sorted(ns))), "table_SC5_cells.csv")
        for state in ("separated", "overlapping", "behind", "one run"):
            put(f"SC5_runs_vs_closest_remine_{state.replace(' ', '_')}",
                f"{int((c5['runs_vs_closest_remine'] == state).sum())}/{len(c5)}", "table_SC5_cells.csv")
        # Remine-UUT-R: its runs per database, and every arm (Remine-UUT-R included, the proposal's
        # versions not) faster than Remine-UUT in some cell, with the number of such cells
        for d, g in c5.groupby("dataset"):
            put(f"SC5_{d}_runs_{OWN_UUT_REUSE}", ", ".join(map(str, sorted(set(g["runs_reuse"])))), "table_SC5_cells.csv")
        fa = c5["faster_than_remine_uut"].fillna("").astype(str)
        cnt = {}
        for v in fa:
            for a in v.split():
                cnt[a] = cnt.get(a, 0) + 1
        put("SC5_arms_faster_than_Remine-UUT", "; ".join(f"{a} in {n} of {len(c5)} cells" for a, n in sorted(cnt.items()))
            or "none", "table_SC5_cells.csv")
        near = c5[c5["closest_over_proposal"] < 1.10]
        put("SC5_cells_within_10pct", f"{len(near)}/{len(c5)}", "table_SC5_cells.csv")
        if len(near):
            put("SC5_closest_over_proposal_min", f"{near['closest_over_proposal'].min():.3f}", "table_SC5_cells.csv")
            put("SC5_cells_within_10pct_runs", "; ".join(sorted(set(near["runs_vs_closest"]))), "table_SC5_cells.csv")
        # median over the four shapes of Remine's time over the proposal's, per database and K,
        # and the share of increments the proposal rescans
        # the same share over every database of SC5, per K
        for k, g in c5.groupby("K"):
            put(f"SC5_K{k}_rescan_share_range", f"{100 * g['proposal_rescan_share'].min():.0f}-"
                                                 f"{100 * g['proposal_rescan_share'].max():.0f}%", "table_SC5_cells.csv")
        for (d, k), g in c5.groupby(["dataset", "K"]):
            put(f"SC5_{d}_K{k}_remine_over_proposal_median", f"{g['remine_over_proposal'].median():.2f}",
                "table_SC5_cells.csv")
            put(f"SC5_{d}_K{k}_rescan_share_range", f"{100 * g['proposal_rescan_share'].min():.0f}-"
                f"{100 * g['proposal_rescan_share'].max():.0f}%", "table_SC5_cells.csv")
        n5 = c5[c5["closest_over_proposal"] < 1.05].sort_values("closest_over_proposal")
        put("SC5_cells_within_5pct", f"{len(n5)}/{len(c5)}", "table_SC5_cells.csv")
        if len(n5):
            put("SC5_cells_within_5pct_range", f"{n5['closest_over_proposal'].min():.3f} to "
                f"{n5['closest_over_proposal'].max():.3f}", "table_SC5_cells.csv")
            put("SC5_cells_within_5pct_list", "; ".join(f"{r.dataset} K={r.K} {r.shape.lower()} {r.runs_vs_closest}"
                                                       for r in n5.itertuples()), "table_SC5_cells.csv")

    f5 = sc5_floor_selection(put)
    f5_path = os.path.join(out, "table_SC5_floor_selection.csv")
    if len(f5):
        mf.write_csv(f5.sort_values(["dataset", "K", "shape"]), f5_path)
    else:
        if os.path.exists(f5_path):
            os.remove(f5_path)
        print("[not written] table_SC5_floor_selection.csv: no finished arm of " + FS)

    o6 = sc6_by_op()
    mf.write_csv(o6, os.path.join(out, "table_SC6_by_op.csv"))
    # pooled ratios: remining's time over the method's summed over the five seeds (table_SC6_by_op.csv)
    for r in o6.itertuples():
        if pd.notna(r.remine_over_proposal):
            put(f"SC6_{r.dataset}_{r.kind.replace(' ', '_')}_pooled_remine_over_proposal",
                f"{r.remine_over_proposal:.2f}", "table_SC6_by_op.csv")
    mixed_floor_keys(put)
    mixed_seed_spread(put, out)
    window_study(put, out)
    break_even_study(put, out)
    mixed_shares(put, out)
    mixed_pooled(put, out)
    offline_optimum_nodes(put)
    becost_assumption(put)
    break_even_window_sensitivity(put, out)
    identical_search_keys(put, out)
    time_rule_keys(put, out)
    sc2_inference(put, out)
    sc2_own_uut(put)

    # The mixed streams with every remining arm: SC6 (table_SC6_by_op_arms.csv beside the
    # table above, which keeps its form), SC6D and SC6B.
    for sc, fname in (("SC6", "table_SC6_by_op_arms.csv"), ("SC6D", "table_SC6D_by_op.csv"),
                      ("SC6B", "table_SC6B_by_op.csv")):
        path = os.path.join(out, fname)
        mx = mixed_by_op(sc)
        if not len(mx):
            if os.path.exists(path):
                os.remove(path)
            print(f"[not written] {fname}: no finished arm of {sc}")
            continue
        mf.write_csv(mx, path)
        for _, r in mx.iterrows():
            kd = r["kind"].replace(" ", "_")
            base = f"{sc}_{r['dataset']}_{kd}"
            if r["kind"] != "stream":
                put(f"{base}_rescans", f"{r['rescans']}/{r['operations']}", fname)
                put(f"{base}_direct", f"{r['direct']}/{r['operations']}", fname)
            for arm in ("Remine", "Remine-HUSP-ULL", "Remine-HUSP-SP", OWN_UUT, "FixedFloor"):
                key = "proposal_over" if r["kind"] == "stream" else "over_proposal"
                m, sd, n = r.get(f"{key}_{arm}_mean"), r.get(f"{key}_{arm}_sd"), r.get(f"{key}_{arm}_seeds")
                if pd.notna(m):
                    name = f"{base}_proposal_over_{arm}" if r["kind"] == "stream" else f"{base}_{arm}_over_proposal"
                    put(name, f"{m:.2f}" + (f" ± {sd:.2f}" if pd.notna(sd) else "") + f" ({int(n)} seeds)", fname)
                if r["kind"] == "deletion beyond the budget" and pd.notna(r.get(f"{arm}_s_mean")):
                    put(f"{base}_{arm}_s", f"{r[f'{arm}_s_mean']:.3f}", fname)
            if r["kind"] == "deletion beyond the budget" and pd.notna(r["proposal_s_mean"]):
                put(f"{base}_proposal_s", f"{r['proposal_s_mean']:.3f}", fname)

    b7 = sc7_block_index()
    mf.write_csv(b7, os.path.join(out, "table_SC7_block_index.csv"))
    for _, r in b7.iterrows():
        put(f"SC7_block_index_{r['dataset']}_ms", f"{r['with_index_ms']:.0f}/{r['without_index_ms']:.0f}",
            "table_SC7_block_index.csv")
        put(f"SC7_block_index_{r['dataset']}_direct_saves_s",
            half_up(round((r["without_index_ms"] - r["with_index_ms"]) / 1000, 9)), "table_SC7_block_index.csv")
        put(f"SC7_block_index_{r['dataset']}_sequences_read",
            f"{r['sequences_read_with']}/{r['sequences_read_without']}", "table_SC7_block_index.csv")

    bs = sc7_block_size()
    bs_path = os.path.join(out, "table_SC7_block_size.csv")
    if not len(bs):
        if os.path.exists(bs_path):
            os.remove(bs_path)
        print("[not written] table_SC7_block_size.csv: no Pre-HUSPM-Joint-bsz-<n> arm in results/campaign/SC7")
    else:
        mf.write_csv(bs, bs_path)
        put("SC7_block_size_nested_monotone", f"{bs.attrs['nested_pairs_monotone']}/{bs.attrs['nested_pairs']}",
            "table_SC7_block_size.csv")
        eq = bs["counts_equal"].str.split("/", expand=True).astype(int)
        put("SC7_block_size_counts_equal", f"{int((eq[0] == eq[1]).sum())}/{len(bs)}", "table_SC7_block_size.csv")
        # the time of the whole stream at each size (one run each), and how far those single runs lie
        # above the mean of the five runs of the fixed lower threshold in SC2, the same arm and stream
        rp = os.path.join(out, "table_SC2_replicates.csv")
        ref = pd.read_csv(rp) if os.path.exists(rp) else None
        for d, g in bs.groupby("dataset"):
            # total_s is a sum of whole milliseconds divided by 1000: round off the binary residue of the
            # sum (9.204999999999998 for 9205 ms) before rounding half up
            put(f"SC7_block_size_{d}_total_s_range", f"{half_up(round(g['total_s'].min(), 6))} to {half_up(round(g['total_s'].max(), 6))}",
                "table_SC7_block_size.csv")
            r2 = ref[(ref["dataset"] == d) & (ref["algorithm"] == FIXED)] if ref is not None else []
            if len(r2):
                m, sd = float(r2["total_s_mean"].iloc[0]), float(r2["total_s_std"].iloc[0])
                put(f"SC7_block_size_{d}_fixed_floor_SC2_mean_s", half_up(m), "table_SC2_replicates.csv")
                put(f"SC7_block_size_{d}_fixed_floor_SC2_std_s", half_up(sd), "table_SC2_replicates.csv")
                put(f"SC7_block_size_{d}_fixed_floor_SC2_runs", int(r2["n"].iloc[0]), "table_SC2_replicates.csv")
                put(f"SC7_block_size_{d}_above_fixed_floor_s_range",
                    f"{half_up(round(g['total_s'].min() - m, 6))} to {half_up(round(g['total_s'].max() - m, 6))}",
                    "table_SC7_block_size.csv")
        for _, r in bs.iterrows():
            put(f"SC7_block_size_{r['dataset']}_{r['block_size']}_sequences_read", r["sequences_read"],
                "table_SC7_block_size.csv")
            put(f"SC7_block_size_{r['dataset']}_{r['block_size']}_direct_ms", f"{r['direct_ms']:.0f}",
                "table_SC7_block_size.csv")

    vs, vd = verification()
    mf.write_csv(vs, os.path.join(out, "table_verification.csv"))
    # the empty-database check, with the counts the generic columns do not carry
    eo = _console("empty-database")
    if eo is not None and _status("empty-database") == "finished":
        cx = re.findall(r"^counterexample config=(\S+) rescans=\d+ (\w+)", eo, flags=re.M)
        rs = re.findall(r"^random config=(\S+) trials=(\d+) .*?ops=(\d+) emptied=(\d+) inserts-with-reference-0=(\d+) "
                        r"mismatching-ops=(\d+)", eo, flags=re.M)
        src_e = "results/verify-joint/empty-database/console.txt"
        put("verify_empty_database_counterexample_matches", f"{sum(m == 'match' for _, m in cx)} of {len(cx)}", src_e)
        put("verify_empty_database_configurations", ", ".join(c for c, _ in cx), src_e)
        put("verify_empty_database_streams_per_configuration", rs[0][1], src_e)
        put("verify_empty_database_operations_per_configuration", rs[0][2], src_e)
        put("verify_empty_database_operations", sum(int(x[2]) for x in rs), src_e)
        put("verify_empty_database_deletions_to_empty_per_configuration", rs[0][3], src_e)
        put("verify_empty_database_insertions_with_reference_zero_per_configuration", rs[0][4], src_e)
        put("verify_empty_database_mismatches", sum(int(x[5]) for x in rs), src_e)
    mf.write_csv(vd, os.path.join(out, "table_verification_by_database.csv"))
    for _, r in vs.iterrows():
        key = "verify_" + re.sub(r"[^a-z0-9]+", "_", r["check"].lower()).strip("_")
        put(f"{key}_status", r["status"], "table_verification.csv")
        if r["status"] != "finished":
            # a check that stopped or did not end gives its status and no count: what it counted
            # up to the stop is not the result of the check
            continue
        if r["check"] == "fault injection into the rescan floor selection":
            con = _console("fault-injection-floor-selection") or ""
            faults = [f for f in re.findall(r"^fault: (.+)$", con, flags=re.M)]
            for i, fname in enumerate(faults, start=1):
                for w, n in re.findall(re.escape(fname) + r" \| window (\d+): .*?mismatching-ops=(\d+)", con):
                    put(f"verify_floor_fault_{i}_window_{w}_mismatching_operations", int(n), "table_verification.csv")
        if r["check"].startswith("patterns against the proposal after every operation, "):
            # the comparisons of each scenario, from the rows the runner wrote (the console gives
            # only the total of each command)
            vh = os.path.join(_record(r["check"].split(", ")[-1]), "verify_husps.csv")
            if os.path.exists(vh) and r["status"] == "finished":
                cmp_rows = pd.read_csv(vh)
                # the arm every other arm is compared with (it runs first on each stream)
                ref = cmp_rows[cmp_rows["status"] == "reference"]
                for sc, g in ref.groupby("scenario"):
                    put(f"{key}_{sc}_reference_arm", "; ".join(sorted({verify_arm(sc, a) for a in g["arm"]})),
                        "table_verification.csv")
                cmp_rows = cmp_rows[cmp_rows["status"] != "reference"]
                for sc, n in cmp_rows.groupby("scenario").size().items():
                    put(f"{key}_{sc}_comparisons", int(n), "table_verification.csv")
                # per database, with the mismatches (a row whose status is not "match")
                for (sc, db), g in cmp_rows.groupby(["scenario", "dataset"]):
                    put(f"{key}_{sc}_{db}_comparisons", len(g), "table_verification.csv")
                    put(f"{key}_{sc}_{db}_mismatches", int((g["status"] != "match").sum()), "table_verification.csv")
                # records written before the arms were renamed carry the old names
                cmp_rows["arm"] = [verify_arm(sc, a) for sc, a in zip(cmp_rows["scenario"], cmp_rows["arm"])]
                for (sc, arm), n in cmp_rows.groupby(["scenario", "arm"]).size().items():
                    put(f"{key}_{sc}_{arm}_comparisons", int(n), "table_verification.csv")
        cmd_name = r["check"].split(", ")[-1].removesuffix(" operations")
        meta_path = os.path.join(_record(cmd_name), "run_meta.json")
        if os.path.exists(meta_path):
            heap = re.search(r"-Xmx(\d+)([gGmM])", json.load(open(meta_path, encoding="utf-8")).get("command", ""))
            if heap:
                put(f"{key}_heap_gb", int(heap.group(1)) if heap.group(2) in "gG" else round(int(heap.group(1)) / 1024, 1),
                    "table_verification_records.csv")
        for col in ("runs", "operations", "with_target", "direct_delete", "direct_insert", "direct_modify",
                    "mismatches", "caught", "rescans_at_uut", "rescans_back_to_low", "direct_at_uut", "stopped_by_heap",
                    "patterns_initial", "patterns_increments"):
            if col in r and pd.notna(r[col]):
                put(f"{key}_{col}", int(r[col]), "table_verification.csv")
        if pd.notna(r.get("stopped_by_heap")) and r["stopped_by_heap"] > 0:
            put(f"{key}_stopped_by_heap_where", _heap_stops(_console(r["check"].split(", ")[-1]
                                                                   .removesuffix(" operations")))[1],
                "table_verification.csv")
        parts = [r.get(c) for c in ("direct_delete", "direct_insert", "direct_modify")]
        if all(pd.notna(v) for v in parts):
            put(f"{key}_direct_total", int(sum(parts)), "table_verification.csv")
    # The switching check is reported over its random and adversarial streams together: the sums
    # of the two records of each rule, written only when both finished.
    sw = re.compile(r"^direct path on real databases, (.+)-switching-(random|adversarial) operations$")
    pairs = {}
    for _, r in vs.iterrows():
        m = sw.match(r["check"])
        if m and r["status"] == "finished":
            pairs.setdefault(m.group(1), {})[m.group(2)] = r
    for rule, two in sorted(pairs.items()):
        if len(two) != 2:
            continue
        key = "verify_switching_" + re.sub(r"[^a-z0-9]+", "_", rule.lower()).strip("_") + "_both_streams"
        for col in ("runs", "operations", "mismatches", "rescans_at_uut", "rescans_back_to_low", "stopped_by_heap"):
            vals = [two[k].get(col) for k in ("random", "adversarial")]
            if all(pd.notna(v) for v in vals):
                put(f"{key}_{col}", int(sum(vals)), "table_verification.csv")
        # the operation at which each stopped run stops, over both records
        stops = [s for k in ("random", "adversarial")
                 for s in re.findall(r"at operation (\d+)", _heap_stops(_console(f"{rule}-switching-{k}"))[1] or "")]
        if stops:
            put(f"{key}_stopped_at_operations", ", ".join(sorted(set(stops), key=int)), "table_verification.csv")

    # Where each check was read from: the record, its commit and the day it ended.
    recs = []
    for name in verify_records.names(VERIFY_DIR):
        d = _record(name)
        meta = json.load(open(os.path.join(d, "run_meta.json"), encoding="utf-8"))
        recs.append(dict(check=name, record=os.path.relpath(d, VERIFY_DIR).replace(os.sep, "/"),
                         git_commit=str(meta.get("git_commit", ""))[:9], ended=str(meta.get("end", ""))[:10],
                         exit_code=meta.get("exit_code")))
    mf.write_csv(pd.DataFrame(recs), os.path.join(out, "table_verification_records.csv"))
    long_pattern_checks(put)
    measurement_check_keys(put)
    # what the data availability statement cites: addresses and the release, stated in one file
    for key, v in json.load(open(DATA_AVAILABILITY, encoding="utf-8")).items():
        if v.get("value"):
            put(key, v["value"], "analysis/data_availability.json")
        else:
            print(f"[not written] {key}: no value in analysis/data_availability.json ({v.get('source', '')})")

    # SC7 over the incremental stream: the time of each variant summed over the 100 increments,
    # and what the block index saves
    st7i = os.path.join(out, "table_SC7_incremental.csv")
    if os.path.exists(st7i):
        t7i = pd.read_csv(st7i)
        short = {"Full": "full", "-C5 (rescan every increment)": "rescan_every_increment",
                 "-C4 (no block index)": "no_block_index"}
        for ds, g in t7i.groupby("dataset"):
            v = {short[x]: float(y) for x, y in zip(g["variant"], g["runtime_s"]) if x in short}
            for k, y in v.items():
                put(f"SC7_stream_{ds}_{k}_s", half_up(y), "table_SC7_incremental.csv")
            if "full" in v and "no_block_index" in v:
                put(f"SC7_stream_{ds}_block_index_saves_s", half_up(round(v["no_block_index"] - v["full"], 9)),
                    "table_SC7_incremental.csv")
                put(f"SC7_stream_{ds}_block_index_saves_pct", half_up(round(100 * (v["no_block_index"] - v["full"]) / v["full"], 9), 1),
                    "table_SC7_incremental.csv")
            if "full" in v and "rescan_every_increment" in v:
                put(f"SC7_stream_{ds}_rescan_every_increment_over_full", half_up(round(v["rescan_every_increment"] / v["full"], 9)),
                    "table_SC7_incremental.csv")
            # the run with the rule against the five runs of the fixed lower threshold in SC2 (same arm, same
            # stream): its distance from their mean, in standard deviations
            rp = os.path.join(out, "table_SC2_replicates.csv")
            if "full" in v and os.path.exists(rp):
                r2 = pd.read_csv(rp)
                r2 = r2[(r2["dataset"] == ds) & (r2["algorithm"] == FIXED)]
                if len(r2) and float(r2["total_s_std"].iloc[0]) > 0:
                    z = (v["full"] - float(r2["total_s_mean"].iloc[0])) / float(r2["total_s_std"].iloc[0])
                    put(f"SC7_stream_{ds}_full_minus_fixed_floor_SC2_sd", half_up(round(z, 9), 1), "table_SC2_replicates.csv")

    ex = explored_one_convention()
    ex_path = os.path.join(out, "table_explored_nodes.csv")
    if ex.empty or ex["missing"].all():
        if os.path.exists(ex_path):
            os.remove(ex_path)
        print(f"[not written] table_explored_nodes.csv: no root counts in {ROOT_ITEMS}")
    else:
        if ex["missing"].any():
            print("[warning] table_explored_nodes.csv: no root count for "
                  + ", ".join(f"{r.scenario} {r.dataset} {r.su:g}" for r in ex[ex["missing"]].itertuples()))
        mf.write_csv(ex, ex_path)
        # at the default threshold: the root items the node bound stops at once, the proposal's
        # count with them, and each baseline's count over it (the convention of the baselines
        # leaves them out; these keys let a note give the other reading)
        for r in ex[ex["default"] & ~ex["missing"]].itertuples():
            k = f"{r.scenario}_{r.dataset}_default"
            put(f"{k}_root_stopped", int(r.root_stopped), "table_explored_nodes.csv")
            put(f"{k}_proposal_explored_with_root", int(r.proposal_explored), "table_explored_nodes.csv")
            put(f"{k}_proposal_explored", int(r.proposal_explored_bound), "table_explored_nodes.csv")
            for a in mf.STATIC_ORDER:
                col = f"explored_{a}"
                if a == P or col not in ex.columns or pd.isna(ex.loc[r.Index, col]):
                    continue
                put(f"{k}_proposal_with_root_over_{a}", f"{r.proposal_explored / ex.loc[r.Index, col]:.2f}",
                    "table_explored_nodes.csv")
        for sc in ("SC1", "SC3"):
            for scope, g in (("default", ex[(ex.scenario == sc) & ex["default"]]), ("all", ex[ex.scenario == sc])):
                for a in ("HUSP-SP", "HUSP-ULL", "Pre-HUSPM"):
                    v = g[f"ratio_{a}"].dropna()
                    if len(v):
                        lo, hi = g.loc[v.idxmin()], g.loc[v.idxmax()]
                        put(f"{sc}_{scope}_explored_{a}_over_proposal_min", f"{v.min():.2f} ({lo['dataset']})",
                            "table_explored_nodes.csv")
                        put(f"{sc}_{scope}_explored_{a}_over_proposal_max", f"{v.max():.2f} ({hi['dataset']})",
                            "table_explored_nodes.csv")
                        inv = 1.0 / v
                        lo, hi = g.loc[inv.idxmin()], g.loc[inv.idxmax()]
                        put(f"{sc}_{scope}_explored_proposal_over_{a}_min", f"{inv.min():.2f} ({lo['dataset']})",
                            "table_explored_nodes.csv")
                        put(f"{sc}_{scope}_explored_proposal_over_{a}_max", f"{inv.max():.2f} ({hi['dataset']})",
                            "table_explored_nodes.csv")
    st7 = os.path.join(out, "table_SC7_static.csv")
    if os.path.exists(st7):
        t7 = pd.read_csv(st7)
        if "explored_bound" in t7:
            f = t7[t7["variant"] == "Full"].set_index("dataset")["explored_bound"]
            n = t7[t7["variant"] == "-IPS"].set_index("dataset")["explored_bound"]
            r = (n / f).dropna()
            if len(r):
                put("SC7_no_IPS_explored_over_full_min", f"{r.min():.2f} ({r.idxmin()})", "table_SC7_static.csv")
                put("SC7_no_IPS_explored_over_full_max", f"{r.max():.2f} ({r.idxmax()})", "table_SC7_static.csv")
                put("SC7_no_IPS_explored_over_full_min_dataset", r.idxmin(), "table_SC7_static.csv")
                put("SC7_no_IPS_explored_over_full_max_dataset", r.idxmax(), "table_SC7_static.csv")
        sc7_static_runtime(put, t7)

    # Keys requested by name.
    def row_of(prefix):
        hit = vs[vs["check"].str.startswith(prefix)]
        return hit.iloc[0] if len(hit) else None
    r = row_of("item pruning against exhaustive enumeration")
    if r is not None and r["status"] == "finished":
        put("verify_ips_vs_exhaustive_databases", int(r["runs"]), "table_verification.csv")
        put("verify_ips_vs_exhaustive_databases_with_patterns", int(r["operations"]), "table_verification.csv")
        put("verify_ips_vs_exhaustive_mismatches", int(r["mismatches"]), "table_verification.csv")
    baseline_exhaustive_keys(put, row_of)
    for scope in ("init", "whole"):
        r = row_of(f"item pruning on and off on real databases, {scope}")
        if r is not None and r["status"] == "finished":
            put(f"verify_ips_vs_noips_real_{scope}_equal", f"{int(r['operations'])}/{int(r['runs'])}",
                "table_verification.csv")
    r = row_of("fault injection into the item pruning")
    if r is not None and r["status"] == "finished":
        put("verify_ips_faults_caught", f"{int(r['caught'])}/{int(r['operations'])}", "table_verification.csv")

    ag = agreement()
    mf.write_csv(ag, os.path.join(out, "table_agreement.csv"))
    for _, r in ag.iterrows():
        put(f"{r['scenario']}_count_agreement", f"{r['comparisons'] - r['disagreeing']}/{r['comparisons']}",
            "table_agreement.csv")
    mag = mixed_agreement()
    mf.write_csv(mag, os.path.join(out, "table_agreement_mixed.csv"))
    for _, r in mag.iterrows():
        put(f"{r['scenario']}_count_agreement", f"{r['comparisons'] - r['disagreeing']}/{r['comparisons']}",
            "table_agreement_mixed.csv")
        put(f"{r['scenario']}_count_agreement_databases", int(r["databases"]), "table_agreement_mixed.csv")
        # "the two agree after all N operations" holds only when none disagrees and none lacks an arm
        if r["disagreeing"] == 0 and r["operations_without_both_arms"] == 0:
            put(f"{r['scenario']}_count_agreement_operations", int(r["comparisons"]), "table_agreement_mixed.csv")
        else:
            print(f"[not written] {r['scenario']}_count_agreement_operations: {r['disagreeing']} operations "
                  f"disagree, {r['operations_without_both_arms']} lack one of the arms")

    df2 = mf.load_scenario("SC2")
    if df2 is not None:
        region = mf.operating_region(df2)
        totals = pd.read_csv(os.path.join(out, "table_SC2_totals.csv")) \
            if os.path.exists(os.path.join(out, "table_SC2_totals.csv")) else None
        if totals is not None and len(region):
            rp = os.path.join(out, "table_SC2_replicates.csv")
            reps = pd.read_csv(rp) if os.path.exists(rp) else None
            runtime_tex, rule_tex = sc2_tex(totals, region, reps)
            for old in ("table_SC2_time.tex", "table_SC2_remine.tex"):   # merged into table_SC2_runtime.tex
                if os.path.exists(os.path.join(out, old)):
                    os.remove(os.path.join(out, old))
            sc2_speedups(put, totals, reps)
            fsel = sc2_floor_selection(totals, reps)
            fs_path = os.path.join(out, "table_SC2_floor_selection.csv")
            if len(fsel):
                mf.write_csv(fsel, fs_path)
                sc2_floor_selection_keys(put, fsel)
            else:
                if os.path.exists(fs_path):
                    os.remove(fs_path)
                print("[not written] table_SC2_floor_selection.csv: no finished arm of " + FS)
            iso = sc2_isolation(totals, reps)
            iso_path = os.path.join(out, "table_SC2_rule_isolation.csv")
            if len(iso) and set(iso["algorithm"]) & set(ISOLATION_ARMS):
                mf.write_csv(iso, iso_path)
                sc2_isolation_keys(put, iso)
            else:
                if os.path.exists(iso_path):
                    os.remove(iso_path)
                print("[not written] table_SC2_rule_isolation.csv: no finished arm of " + ", ".join(ISOLATION_ARMS))
            open(os.path.join(out, "table_SC2_runtime.tex"), "w", encoding="utf-8").write(runtime_tex)
            # full precision (not mf.write_csv, which rounds): a check compares means and run ranges
            pd.DataFrame(SC2_RUNTIME_CELLS).to_csv(os.path.join(out, "table_SC2_runtime_cells.csv"), index=False)
            # part (a) of table_SC2_rule.tex, which analysis/summary_tables.py writes with part (b)
            open(os.path.join(out, "table_SC2_rule_a.tex"), "w", encoding="utf-8").write(rule_tex)
            h = mf.rescan_hypothesis(region)
            put("SC2_prediction", h["verdict"], "table_SC2_operating_region.csv")
            # the same test on the databases for which the prediction was fixed before the runs
            reg = region[~region["dataset"].isin(mf.PREDICTION_ADDED_LATER)]
            h_reg = mf.rescan_hypothesis(reg)
            put("SC2_prediction_registered", h_reg["verdict"], "table_SC2_operating_region.csv")
            put("SC2_prediction_registered_databases", len(h_reg["gap"]), "table_SC2_operating_region.csv")
            # alpha and the gain of the corollary, at the rescan decisions (median, min, max over
            # the 100 decisions) and, for reference, over the whole insertion stream
            src = "table_SC2_operating_region.csv"
            for r in region.itertuples():
                # the median over the increments of the batch's cost over the budget, in percent, as
                # the operating-region table prints it
                put(f"SC2_phi_over_beta_median_{r.dataset}", f"{100 * r.ratio_median:.0f}", src)
                put(f"SC2_alpha_decisions_{r.dataset}_median_pct", f"{100 * r.alpha_median:.1f}", src)
                put(f"SC2_alpha_decisions_{r.dataset}_range_pct", f"{100 * r.alpha_min:.1f} to {100 * r.alpha_max:.1f}", src)
                put(f"SC2_gain_decisions_{r.dataset}", f"{r.gain_at_decisions:.2f}", src)
                put(f"SC2_alpha_stream_{r.dataset}_pct", f"{100 * r.alpha_stream:.1f}", src)
                put(f"SC2_gain_stream_{r.dataset}", f"{r.joint_over_tsu:.2f}", src)
            # the registered prediction names the databases with the largest and the smallest
            # gain; are they still those when the gain is taken at the decisions?
            g = region.set_index("dataset")["gain_at_decisions"].dropna()
            k_l, k_s = len(mf.PREDICTED_LARGEST), len(mf.PREDICTED_SMALLEST)
            top = set(g.sort_values(ascending=False).index[:k_l])
            bottom = set(g.sort_values().index[:k_s])
            same = top == set(mf.PREDICTED_LARGEST) and bottom == set(mf.PREDICTED_SMALLEST)
            put("SC2_prediction_sets_from_decision_gain", "same" if same else
                f"differ: largest {sorted(top)}, smallest {sorted(bottom)}", src)
            pairs, more, raised = mf.rescan_order_check(region)
            put("SC2_joint_le_swumax", f"{len(pairs) - len(more)}/{len(pairs)}", "table_SC2_operating_region.csv")
            sc2_rescan_gap_keys(put, region, pairs)

    th = [dict(dataset=d, d_init=v["d_init"], default_uut=v["default_uut"], r_l=v["sl_ratio"],
               thresholds=" ".join(f"{x:.6f}" for x in v["sweep"])) for d, v in mf.DATASETS.items()]
    mf.write_csv(pd.DataFrame(th), os.path.join(out, "table_thresholds.csv"))
    datasets_table(put, out)
    assembly_keys(put)
    repeated_sequence_keys(put)
    bms1_whole(put)
    memory_guard_stops(put)

    nz = noise()
    mf.write_csv(nz, os.path.join(out, "table_noise.csv"))
    for m, g in nz.groupby("measure"):
        key = m.replace(" ", "_")
        put(f"noise_{key}_cells", len(g), "table_noise.csv")
        # as a ratio to four decimals and as a percentage to one, both from the unrounded spread
        for stat, v in (("median", g["relative_spread"].median()), ("max", g["relative_spread"].max())):
            put(f"noise_{key}_{stat}", f"{v:.4f}", "table_noise.csv")
            put(f"noise_{key}_{stat}_pct", f"{100 * v:.1f}", "table_noise.csv")
        if m == "SC1 runtime":
            big = g[g["mean"] >= 1]
            put("noise_SC1_runtime_over_1s_cells", len(big), "table_noise.csv")
            for stat, v in (("median", big["relative_spread"].median()), ("max", big["relative_spread"].max())):
                put(f"noise_SC1_runtime_over_1s_{stat}", f"{v:.4f}", "table_noise.csv")
                put(f"noise_SC1_runtime_over_1s_{stat}_pct", f"{100 * v:.1f}", "table_noise.csv")
        put(f"noise_{key}_algorithms", ", ".join(sorted(set(g["algorithm"]))), "table_noise.csv")
        put(f"noise_{key}_databases", ", ".join(d for d in mf.ALL_DATASETS if d in set(g["dataset"])), "table_noise.csv")
        if m == "SC1 live set":
            # below 5 MB the 1 MB resolution alone moves a value by 20% or more
            big = g[g["mean"] >= 5]
            put("noise_SC1_live_set_at_least_5mb_cells", len(big), "table_noise.csv")
            for stat, v in (("median", big["relative_spread"].median()), ("max", big["relative_spread"].max())):
                put(f"noise_SC1_live_set_at_least_5mb_{stat}", f"{v:.4f}", "table_noise.csv")
                put(f"noise_SC1_live_set_at_least_5mb_{stat}_pct", f"{100 * v:.1f}", "table_noise.csv")

    # the runs behind the means of the tables whose caption no longer carries them
    if not CAPTION_RUNS:
        print("[not written] SC2_time_table_runs, SC2_remine_table_runs: the SC2 tables were not written")
    for key, phrase in dict(CAPTION_RUNS).items():
        put(key, phrase, "table_SC2_replicates.csv")
    sc1_runtime_runs_keys(put, out)

    # after every table above is written: the classes read them
    comparison_classes(put, out)
    bootstrap_remine_uut(put, out)
    total_counter_keys(put, out)
    long_total_counter_keys(put, out)
    counted_record_keys(put)
    alternative_rule_keys(put, out)
    if aa_band() is not None:
        aa_transition_keys(put, "table_comparison_classes.csv")
    summary_ratio_intervals(put, out)
    checks_rows(put, nums)

    # a key written twice has two sources, and a later change of one would leave the other behind
    seen, twice = set(), []
    for n in nums:
        if n["key"] in seen:
            twice.append(n["key"])
        seen.add(n["key"])
    if twice:
        sys.exit(f"paper_numbers.csv: {len(twice)} keys written more than once: {', '.join(twice[:10])}")
    mf.write_csv(replicate_layout(), os.path.join(out, "table_replicate_layout.csv"))
    mf.write_csv(pd.DataFrame(nums), os.path.join(out, "paper_numbers.csv"))
    print(f"[saved] scenario tables and paper_numbers.csv ({len(nums)} numbers) in {out}")


if __name__ == "__main__":
    export_all()
