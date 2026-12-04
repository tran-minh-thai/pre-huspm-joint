"""The arm that mines every rescan at the threshold (Pre-HUSPM-Joint-all-threshold) against the
proposed method, from results/campaign-all-threshold, by the analysis registered before the results
(letter of 2026-12-02, section 6.3):

  ratio    per unit, the mean over runs of the arm's time over the mean of the method's, each run's
           time summed over the operations after the first mine (rows whose op_type holds INIT are
           left out); both arms from the same tree, run side by side in the same session
  units    SC2 per database (8); SC5 per cell (48: database, K, strategy); SC6, SC6-D, SC6-B per
           (scenario, database), summed over the 5 seeds (15); long streams per (scenario, database)
           (24; 3 seeds, DUNNHUMBY 5 runs of 3 seeds); SC11 (1)
  classes  by the A/A tie band: above the band the method is faster (a win), below its inverse slower
  interval 95% percentile bootstrap, BOOTSTRAP_RESAMPLES and BOOTSTRAP_SEED of scenario_tables; the
           runs of a unit are resampled in pairs (the two arms of a run share the session and the seed);
           geometric means per scenario, per setting and over every unit, with the intervals drawn as
           summary_ratio_intervals draws them
  rescans  per arm, counted on one run of every stream (counters agree between runs, checked)
  nodes    per stream, against the offline replay (results-invariant/offline-optimum-nodes and
           offline-optimum-nodes-long): the method against the replay of the method, the arm against the
           replay of mining every rescan at the threshold. The rescans must agree exactly (the replay
           makes the same decisions). The node counts are compared and reported, not required: the
           replay prices a rescan with remining's count at that operation, an arm's count is its own,
           summed over the rows whose rescan counter rose.
           The node column is not reset by a deletion (deletionPhase of PreHUSPMAdaptiveAlgorithm resets
           no counter; insertionPhase, the initial mine and remining do, and a modification ends in
           insertionPhase), so a deletion row (op_type ending in _DEL or _DEL_BIG) carries the count of
           the rows before it, and a rescan on a deletion adds its own nodes to it. The own count of a
           deletion row is its value minus the value of the row before it in the run (the initial mine
           for the first operation); of any other row, its value. The rescan floor rule reads the nodes
           of a mine as a difference inside the mine and is not affected; neither is the time.

Stops without keys when a run is missing or unfinished, when two runs of an arm disagree on a counter,
or when the two arms report a different number of patterns after an operation.

  python analysis/all_threshold.py            # writes figures/campaign/table_all_threshold.csv and
                                              # figures/campaign/paper_numbers_all_threshold.csv
  python analysis/all_threshold.py --self-test
"""
import argparse
import csv
import glob
import os
import re
import shutil
import sys
import tempfile

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
TREE = os.path.join(REPO, "results", "campaign-all-threshold")
OUT = os.environ.get("HUSP_OUT_DIR") or os.path.join(REPO, "figures", "campaign")
REPLAY_SHORT = os.path.join(REPO, "results-invariant", "offline-optimum-nodes", "2026-11-11", "floor_policy.csv")
REPLAY_LONG = [os.path.join(REPO, "results-invariant", "offline-optimum-nodes-long", "2026-11-12", p, "floor_policy.csv")
               for p in ("others", "dunnhumby")]
METHOD, ARM = "Pre-HUSPM-Joint", "Pre-HUSPM-Joint-all-threshold"
ARMS = (METHOD, ARM)
MIXED = ("SC6", "SC6D", "SC6B")
LONG = ("SC8", "SC8P", "SC9", "SC10", "SC10H")
SETTING = {"SC2": "SC2", "SC5": "SC5", "SC11": "ORII", **{s: "mixed" for s in MIXED}, **{s: "LONG" for s in LONG}}
# runs per unit (and arm), as the campaign block ran them
RUNS = {"SC2": 5, "SC5": 3, "SC11": 3, **{s: 5 for s in MIXED}, **{s: 3 for s in LONG}}
RUNS_LONG_DUNNHUMBY = 15
SCENARIOS = ("SC2", "SC5") + MIXED + LONG + ("SC11",)

sys.path.insert(0, HERE)


class Stop(Exception):
    pass


def classify(ratio, band):
    """The class of the method against the arm: ratio = arm over method."""
    return "win" if ratio > band else ("loss" if ratio < 1 / band else "tie")


def paired_samples(new, old, resamples, seed):
    """Resampled sum(new) / sum(old), the runs drawn in pairs (one index for both arms)."""
    n, o = np.asarray(new, float), np.asarray(old, float)
    idx = np.random.default_rng(seed).integers(0, len(n), size=(resamples, len(n)))
    return n[idx].sum(axis=1) / o[idx].sum(axis=1)


def read_tree(tree):
    """Rows of every finished arm of the two arms, with scenario, replicate and unit columns."""
    frames, unfinished = [], []
    for csv_path in sorted(glob.glob(os.path.join(tree, "s*r*", "*", "*", "*", "*.csv"))):
        arm_dir = os.path.dirname(csv_path)
        arm = os.path.basename(arm_dir)
        if arm not in ARMS:
            continue
        db_dir = os.path.dirname(arm_dir)
        sc_dir = os.path.dirname(db_dir)
        rep = os.path.basename(os.path.dirname(sc_dir))
        sc, db = os.path.basename(sc_dir), os.path.basename(db_dir)
        if os.path.exists(os.path.join(arm_dir, "EMPTY")):
            continue                     # the database holds too few sequences for the scenario
        if not os.path.exists(os.path.join(arm_dir, "DONE")):
            unfinished.append(os.path.relpath(arm_dir, tree))
            continue
        f = pd.read_csv(csv_path)
        f.columns = [c.strip() for c in f.columns]
        f = f.assign(scenario=sc, replicate=rep, arm=arm, dataset_dir=db)
        frames.append(f)
    if unfinished:
        raise Stop(f"not finished: {', '.join(unfinished)}")
    if not frames:
        raise Stop(f"no finished arm under {tree}")
    df = pd.concat(frames, ignore_index=True)
    if (df["dataset"] != df["dataset_dir"]).any():
        raise Stop("a file holds another database than its directory")
    bad = df[pd.to_numeric(df["runtime_ms"], errors="coerce").fillna(-1) < 0]
    if len(bad):
        raise Stop(f"{len(bad)} rows did not finish, first {bad.iloc[0][['scenario', 'dataset', 'arm', 'replicate', 'op_type']].to_dict()}")
    op = df["op_type"].astype(str)
    cell = op.str.extract(r"^SC5_(K=\d+_strat=[A-Z]+)_")[0].fillna("")
    df["unit"] = np.where(df["scenario"] == "SC5", df["dataset"] + " " + cell, df["dataset"])
    df["run"] = df["replicate"] + "/" + df["seed"].astype(str)
    df["inc"] = ~op.str.contains("INIT")
    return df


def runs_of(df):
    """(scenario, unit, arm) -> {run: (time_s, nodes, rescans, operations)} over the operations after the first mine,
    after the checks of counters between runs and of patterns between the arms."""
    key_op = ["scenario", "unit", "seed", "op_type", "iteration"]
    counters = ["explored_nodes", "total_patterns_found", "rescan_count"]
    for (sc, u, a), g in df.groupby(["scenario", "unit", "arm"]):
        spread = g.groupby(key_op)[counters].nunique()
        if (spread > 1).any().any():
            first = spread[(spread > 1).any(axis=1)].index[0]
            raise Stop(f"{sc} {u} {a}: runs disagree on a counter at {first}")
    pat = df.groupby(key_op + ["arm"])["total_patterns_found"].first().unstack("arm")
    if pat.isna().any().any():
        raise Stop("an operation is missing in one arm")
    diff = pat[pat[METHOD] != pat[ARM]]
    if len(diff):
        raise Stop(f"{len(diff)} operations with a different number of patterns, first {diff.index[0]}")
    res = {}
    for (sc, u, a, r), whole in df.groupby(["scenario", "unit", "arm", "run"]):
        whole = whole.sort_values("iteration")
        inc_mask = whole["inc"].to_numpy()
        if (~inc_mask).sum() != 1 or inc_mask[0]:
            raise Stop(f"{sc} {u} {a} {r}: expected one initial mine before the operations")
        ex = whole["explored_nodes"].astype(np.int64).to_numpy()
        is_del = whole["op_type"].astype(str).str.contains(r"_DEL(?:_BIG)?$").to_numpy()
        own = np.where(is_del, ex - np.concatenate([[0], ex[:-1]]), ex)
        if (own < 0).any():
            raise Stop(f"{sc} {u} {a} {r}: a deletion row holds fewer nodes than the row before it")
        g = whole[inc_mask]
        own = own[inc_mask]
        rc = g["rescan_count"].astype(int).to_numpy()
        step = np.diff(np.concatenate([[0], rc]))          # the counter restarts with each stream
        if (step < 0).any() or (step > 1).any():
            raise Stop(f"{sc} {u} {a} {r}: the rescan counter moves by {sorted(set(step.tolist()))}")
        res.setdefault((sc, u, a), {})[r] = (float(g["runtime_ms"].astype(float).sum()) / 1000,
                                            int(own[step == 1].sum()), int(step.sum()), len(g),
                                            direct_after_first(step))
    return res, len(pat)


def direct_after_first(step):
    """Operations taken directly after the first rescan of a run; -1 when the run never rescans."""
    step = np.asarray(step)
    if not (step == 1).any():
        return -1
    return int((step[int(np.argmax(step == 1)):] == 0).sum())


def units(df, resamples, seed, band):
    """One row per unit, with the paired bootstrap samples kept aside."""
    per, ops_compared = runs_of(df)
    rows, samples = [], {}
    for sc in SCENARIOS:
        for u in sorted({k[1] for k in per if k[0] == sc}):
            m, a = per.get((sc, u, METHOD), {}), per.get((sc, u, ARM), {})
            if set(m) != set(a):
                raise Stop(f"{sc} {u}: the arms ran different runs ({sorted(set(m) ^ set(a))})")
            want = RUNS_LONG_DUNNHUMBY if (sc in LONG and u == "DUNNHUMBY") else RUNS[sc]
            # a run is a (replicate, seed); a mixed seed, an SC2/SC5/SC11 replicate, a long (replicate, seed)
            if len(m) != want:
                raise Stop(f"{sc} {u}: {len(m)} runs, the block ran {want}")
            keys = sorted(m)
            tm, ta = [m[k][0] for k in keys], [a[k][0] for k in keys]
            ratio = sum(ta) / sum(tm)
            smp = paired_samples(ta, tm, resamples, seed)
            lo, hi = np.percentile(smp, [2.5, 97.5])
            samples[(sc, u)] = smp
            # nodes and rescans per stream: a stream is a seed (one replicate of it; the runs agree)
            streams = {}
            for k in keys:
                s = k.split("/")[1]
                streams.setdefault(s, (m[k][1], a[k][1], m[k][2], a[k][2], m[k][3], a[k][4]))
                if m[k][3] != a[k][3]:
                    raise Stop(f"{sc} {u} {k}: the arms ran {m[k][3]} and {a[k][3]} operations")
            rows.append(dict(scenario=sc, setting=SETTING[sc], unit=u, runs=len(keys),
                             time_method_s=sum(tm) / len(tm), time_arm_s=sum(ta) / len(ta), ratio=ratio,
                             ci_low=float(lo), ci_high=float(hi), cls=classify(ratio, band),
                             streams=len(streams),
                             nodes_method=sum(v[0] for v in streams.values()),
                             nodes_arm=sum(v[1] for v in streams.values()),
                             rescans_method=sum(v[2] for v in streams.values()),
                             rescans_arm=sum(v[3] for v in streams.values()),
                             operations=sum(v[4] for v in streams.values()),
                             arm_direct_after_first_rescan=sum(v[5] for v in streams.values()) if all(v[5] >= 0 for v in streams.values()) else -1,
                             stream_nodes=";".join(f"{s}:{v[0]}:{v[1]}:{v[2]}:{v[3]}" for s, v in sorted(streams.items()))))
    return pd.DataFrame(rows), samples, ops_compared


def replay_name(sc, unit, seed):
    """The stream name of the replay tables."""
    if sc == "SC2":
        return unit
    if sc == "SC5":
        d, cell = unit.split(" ")
        return f"{d} SC5_{cell}"
    return f"{sc} {unit} seed {seed}"


def replay_check(t, replay_frames):
    """Per stream, the measured nodes against the replay; returns rows and the totals."""
    rp = pd.concat(replay_frames, ignore_index=True).set_index("stream")
    rows = []
    for r in t.itertuples():
        if r.scenario == "SC11":
            continue                     # no replay of SC11
        for part in r.stream_nodes.split(";"):
            seed, nm, na, rm, ra = part.split(":")
            name = replay_name(r.scenario, r.unit, seed)
            if name not in rp.index:
                raise Stop(f"no replay of {name}")
            x = rp.loc[name]
            rows.append(dict(stream=name, scenario=r.scenario, setting=r.setting,
                             insertions_only=r.scenario in ("SC2", "SC5"),
                             rescans_method=int(rm), replay_rescans_method=int(x["nodes_method_rescans"]),
                             rescans_arm=int(ra), replay_rescans_arm=int(x["nodes_always_threshold_rescans"]),
                             measured_method=int(nm), replay_method=int(x["nodes_method"]),
                             measured_arm=int(na), replay_arm=int(x["nodes_always_threshold"]),
                             optimum=int(x["nodes_offline_optimum"])))
    return pd.DataFrame(rows)


def geomean(x):
    return float(np.exp(np.log(np.asarray(x, float)).mean()))


def scopes(t):
    out = [(sc, t[t["scenario"] == sc]) for sc in SCENARIOS]
    out += [(s, t[t["setting"] == s]) for s in ("mixed", "LONG")]
    out += [("all", t)]
    return [(n, g) for n, g in out if len(g)]


def keys(t, samples, nodes, ops_compared, band, resamples, seed, put):
    src = "table_all_threshold.csv"
    for name, g in scopes(t):
        w, lo = int((g["cls"] == "win").sum()), int((g["cls"] == "loss").sum())
        put(f"classes_aa_{name}_method_vs_all_threshold", f"wins {w}, ties {len(g) - w - lo}, losses {lo} of {len(g)}", src)
        for c, word in (("win", "wins"), ("loss", "losses")):
            h = g[g["cls"] == c]
            if len(h):
                put(f"classes_aa_{name}_method_vs_all_threshold_{word}",
                    "; ".join(f"{x.scenario} {x.unit} {x.ratio:.3f}" for x in h.itertuples()), src)
                put(f"classes_aa_{name}_method_vs_all_threshold_{word}_range",
                    f"{h['ratio'].min():.3f} to {h['ratio'].max():.3f}", src)
        draws = np.mean([np.log(samples[(x.scenario, x.unit)]) for x in g.itertuples()], axis=0)
        c_lo, c_hi = np.percentile(np.exp(draws), [2.5, 97.5])
        k = f"summary_ratio_{name}_all_threshold"
        put(f"{k}_geomean", f"{geomean(g['ratio']):.3f}", src)
        put(f"{k}_ci95", f"{c_lo:.3f} to {c_hi:.3f}", src)
        put(f"{k}_comparisons", len(g), src)
        put(f"{k}_range", f"{g['ratio'].min():.3f} to {g['ratio'].max():.3f}", src)
        put(f"all_threshold_rescans_{name}", int(g["rescans_arm"].sum()), src)
        put(f"all_threshold_method_rescans_{name}", int(g["rescans_method"].sum()), src)
        put(f"all_threshold_streams_{name}", int(g["streams"].sum()), src)
        ops = int(g["operations"].sum())
        put(f"all_threshold_rescans_per_operation_{name}",
            f"{int(g['rescans_arm'].sum())} of {ops} operations ({100 * g['rescans_arm'].sum() / ops:.1f}%)", src)
        if (g["arm_direct_after_first_rescan"] >= 0).all():
            put(f"all_threshold_direct_after_first_rescan_{name}",
                f"{int(g['arm_direct_after_first_rescan'].sum())} of "
                f"{int(g['arm_direct_after_first_rescan'].sum() + g['rescans_arm'].sum())} operations after the first rescan", src)
        put(f"all_threshold_method_rescans_per_operation_{name}",
            f"{int(g['rescans_method'].sum())} of {ops} operations ({100 * g['rescans_method'].sum() / ops:.1f}%)", src)
    same = t[(t["nodes_method"] == t["nodes_arm"]) & (t["rescans_method"] == t["rescans_arm"])]
    put("all_threshold_same_search_units", f"{len(same)} of {len(t)}", src)
    put("all_threshold_same_search_units_classes",
        f"wins {int((same['cls'] == 'win').sum())}, ties {int((same['cls'] == 'tie').sum())}, "
        f"losses {int((same['cls'] == 'loss').sum())} of {len(same)}", src)
    if len(same):
        put("all_threshold_same_search_units_ratio_range", f"{same['ratio'].min():.3f} to {same['ratio'].max():.3f}", src)
    # the same two arms by own nodes and by time, aggregated per unit (geometric mean) and as totals
    for name, g in scopes(t):
        if g["nodes_method"].min() > 0:
            put(f"all_threshold_nodes_ratio_{name}_geomean", f"{geomean(g['nodes_arm'] / g['nodes_method']):.3f}", src)
            put(f"all_threshold_nodes_ratio_{name}_total", f"{g['nodes_arm'].sum() / g['nodes_method'].sum():.3f}", src)
        put(f"all_threshold_time_ratio_{name}_total", f"{g['time_arm_s'].sum() / g['time_method_s'].sum():.3f}", src)
    # per unit, the rescans of both arms over its streams (one run of each stream)
    for x in t.itertuples():
        tag = re.sub(r"[^A-Za-z0-9]+", "_", f"{x.scenario}_{x.unit}").strip("_")
        put(f"all_threshold_{tag}_rescans", int(x.rescans_arm), src)
        put(f"all_threshold_{tag}_method_rescans", int(x.rescans_method), src)
    put("all_threshold_resamples", resamples, src)
    put("all_threshold_rng_seed", seed, src)
    put("all_threshold_pattern_counts_agree", f"{ops_compared} of {ops_compared} operations", src)
    nsrc = "table_all_threshold_nodes.csv"
    n = len(nodes)
    rm = int((nodes["rescans_method"] == nodes["replay_rescans_method"]).sum())
    ra = int((nodes["rescans_arm"] == nodes["replay_rescans_arm"]).sum())
    put("all_threshold_rescans_replay_agree", f"{ra} of {n} streams (method {rm} of {n})", nsrc)
    if rm != n or ra != n:
        raise Stop(f"rescans differ from the replay: arm {ra}/{n}, method {rm}/{n}")
    am = int((nodes["measured_method"] == nodes["replay_method"]).sum())
    aa = int((nodes["measured_arm"] == nodes["replay_arm"]).sum())
    ins = nodes[nodes["insertions_only"]]
    ia = int(((ins["measured_method"] == ins["replay_method"]) & (ins["measured_arm"] == ins["replay_arm"])).sum())
    put("all_threshold_nodes_replay_agree", f"{aa} of {n} streams (method {am} of {n}); "
        f"both arms on the streams of insertions only {ia} of {len(ins)}", nsrc)
    for name, g in [(s, nodes[nodes["scenario"] == s]) for s in SCENARIOS] + \
                   [("insertions_only", ins), ("mixed", nodes[nodes["setting"] == "mixed"]),
                    ("LONG", nodes[nodes["setting"] == "LONG"]), ("all", nodes)]:
        if not len(g):
            continue
        put(f"all_threshold_nodes_measured_over_replay_{name}", f"{g['measured_arm'].sum() / g['replay_arm'].sum():.3f}", nsrc)
        put(f"all_threshold_method_nodes_measured_over_replay_{name}",
            f"{g['measured_method'].sum() / g['replay_method'].sum():.3f}", nsrc)
        ex = int(((g["measured_arm"] == g["replay_arm"]) & (g["measured_method"] == g["replay_method"])).sum())
        put(f"all_threshold_nodes_replay_exact_{name}", f"{ex} of {len(g)} streams", nsrc)
    # the optimum is priced in remining's counts: measured over it only where the counts coincide
    put("offline_optimum_nodes_insertions_only_method_measured_over_optimum_total",
        f"{ins['measured_method'].sum() / ins['optimum'].sum():.3f}", nsrc)
    put("offline_optimum_nodes_insertions_only_always_threshold_measured_over_optimum_total",
        f"{ins['measured_arm'].sum() / ins['optimum'].sum():.3f}", nsrc)
    put("offline_optimum_nodes_insertions_only_measured_streams", len(ins), nsrc)


def analyse(tree, replay_frames, band, resamples, seed, put):
    df = read_tree(tree)
    t, samples, ops = units(df, resamples, seed, band)
    nodes = replay_check(t, replay_frames)
    keys(t, samples, nodes, ops, band, resamples, seed, put)
    return t, nodes


def write_keys(path, rows):
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["key", "value", "source"])
        w.writerows(rows)


# ---------------------------------------------------------------------- self-test
def _fake(root, times, patterns_shift=None, drop=None, counter_shift=None, shrink=None, same=False):
    """times[(sc, db, arm)] = per-run INC time in ms; one INIT row and two operation rows per run. On
    SC6 the second operation is a deletion, whose node column carries the first operation's count (as
    deletionPhase leaves it) plus its own; shrink makes that column smaller than the row before it."""
    for (sc, db, arm), per_run in times.items():
        for i, ms in enumerate(per_run):
            rep, s = (f"s0r{i}", 42) if sc != "SC6" else (f"s{i}r0", [42, 1337, 2024, 31415, 271828][i])
            if drop == (sc, db, arm, i):
                continue
            d = os.path.join(root, rep, sc, db, arm)
            os.makedirs(d)
            open(os.path.join(d, "DONE"), "w").close()
            nodes = 100 if (arm == METHOD or same) else 150
            if counter_shift == (sc, db, arm, i):
                nodes += 1
            pat = 7 + (1 if patterns_shift == (sc, db, arm, i) else 0)
            with open(os.path.join(d, f"{sc}.csv"), "w") as f:
                f.write("algorithm,dataset,iteration,runtime_ms,explored_nodes,total_patterns_found,rescan_count,op_type,seed\n")
                f.write(f"{arm},{db},0,999,5,7,0,{sc}_INIT,{s}\n")
                f.write(f"{arm},{db},1,{ms / 2},{nodes},{pat},1,{sc}_INC,{s}\n")
                if sc == "SC6":
                    carried = nodes - 1 if shrink == (sc, db, arm, i) else 2 * nodes
                    op = "SC6_DEL_BIG" if i == 0 else "SC6_DEL"
                    f.write(f"{arm},{db},2,{ms / 2},{carried},7,2,{op},{s}\n")
                else:
                    f.write(f"{arm},{db},2,{ms / 2},{nodes},7,2,{sc}_INC,{s}\n")


def _replay(root):
    p = os.path.join(root, "replay.csv")
    r = dict(nodes_method=200, nodes_always_threshold=300, nodes_method_rescans=2, nodes_always_threshold_rescans=2)
    rows = [dict(stream="SIGN", nodes_offline_optimum=180, **r)]
    rows += [dict(stream=f"SC6 SIGN seed {s}", nodes_offline_optimum=200, **r) for s in (42, 1337, 2024, 31415, 271828)]
    pd.DataFrame(rows).to_csv(p, index=False)
    return [pd.read_csv(p)]


def self_test():
    band = 1.0982956925158671
    base = {("SC2", "SIGN", METHOD): [1000] * 5, ("SC2", "SIGN", ARM): [2000] * 5,
            ("SC6", "SIGN", METHOD): [1000] * 5, ("SC6", "SIGN", ARM): [1050] * 5}
    cases = [
        ("win and tie", dict(times=base), {"classes_aa_all_method_vs_all_threshold": "wins 1, ties 1, losses 0 of 2",
                                           "summary_ratio_SC2_all_threshold_geomean": "2.000",
                                           "all_threshold_rescans_replay_agree": "6 of 6 streams (method 6 of 6)",
                                           "all_threshold_nodes_replay_agree": "6 of 6 streams (method 6 of 6); "
                                           "both arms on the streams of insertions only 1 of 1",
                                           "offline_optimum_nodes_insertions_only_method_measured_over_optimum_total": "1.111",
                                           "all_threshold_nodes_measured_over_replay_SC6": "1.000",
                                           "all_threshold_method_nodes_measured_over_replay_SC6": "1.000",
                                           "all_threshold_same_search_units": "0 of 2",
                                           "all_threshold_SC6_SIGN_rescans": "10",
                                           "all_threshold_rescans_per_operation_all": "12 of 12 operations (100.0%)",
                                           "all_threshold_direct_after_first_rescan_all": "0 of 12 operations after the first rescan",
                                           "all_threshold_nodes_ratio_all_total": "1.500"}),
        ("same search", dict(times={**base, ("SC2", "SIGN", ARM): [1000] * 5}, same=True),
         {"all_threshold_same_search_units": "2 of 2",
          "all_threshold_same_search_units_classes": "wins 0, ties 2, losses 0 of 2"}),
        ("a deletion row below the row before it", dict(times=base, shrink=("SC6", "SIGN", ARM, 1)), "stop"),
        ("a loss", dict(times={**base, ("SC6", "SIGN", ARM): [800] * 5}),
         {"classes_aa_SC6_method_vs_all_threshold": "wins 0, ties 0, losses 1 of 1"}),
        ("a missing run", dict(times=base, drop=("SC2", "SIGN", ARM, 3)), "stop"),
        ("a run missing in both arms", dict(times={**base, ("SC2", "SIGN", METHOD): [1000] * 4,
                                                   ("SC2", "SIGN", ARM): [2000] * 4}), "stop"),
        ("patterns differ between arms", dict(times=base, patterns_shift=("SC6", "SIGN", ARM, 0)), "stop"),
        ("runs disagree on nodes", dict(times=base, counter_shift=("SC2", "SIGN", METHOD, 2)), "stop"),
        ("replay rescans differ", dict(times={**base}), "stop-replay"),
        ("replay nodes differ on a mixed stream", dict(times={**base}),
         {"all_threshold_nodes_replay_agree": "5 of 6 streams (method 6 of 6); both arms on the streams of insertions only 1 of 1",
          "all_threshold_nodes_measured_over_replay_SC6": "0.625",
          "all_threshold_method_nodes_measured_over_replay_SC6": "1.000"}),
    ]
    ok_all = []
    for steps, want in (([1, 0, 1], 1), ([0, 0, 1, 1], 0), ([0, 0], -1), ([1, 0, 0, 1, 0], 3)):
        ok = direct_after_first(steps) == want
        print(f"  {'ok ' if ok else 'BAD'} direct operations after the first rescan of {steps}: {want}")
        ok_all.append(ok)
    for name, kw, want in cases:
        root = tempfile.mkdtemp(prefix="all_threshold_test_")
        try:
            _fake(root, **kw)
            frames = _replay(root)
            if want == "stop-replay":
                frames[0].loc[0, "nodes_always_threshold_rescans"] = 3
            if name.startswith("replay nodes differ"):
                frames[0].loc[1, "nodes_always_threshold"] = 1200
            got = {}
            try:
                analyse(root, frames, band, 2000, 1, lambda k, v, s: got.__setitem__(k, str(v)))
                res = got
            except Stop as e:
                res = "stop"
            if isinstance(want, dict):
                ok = isinstance(res, dict) and all(res.get(k) == v for k, v in want.items())
            else:
                ok = res == "stop"
            print(f"  {'ok ' if ok else 'BAD'} {name}" + ("" if ok else f": got {res if not isinstance(want, dict) or res == 'stop' else {k: res.get(k) for k in want}}"))
            ok_all.append(ok)
        finally:
            shutil.rmtree(root)
    print(f"self-test: {sum(ok_all)} of {len(ok_all)} cases as expected")
    return all(ok_all)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", default=TREE)
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        sys.exit(0 if self_test() else 1)
    import scenario_tables as st
    aa = st.aa_band()
    if aa is None:
        sys.exit("STOP: no A/A band")
    band = aa["r"]
    rows = []
    try:
        t, nodes = analyse(a.tree, [pd.read_csv(p) for p in [REPLAY_SHORT] + REPLAY_LONG], band,
                           st.BOOTSTRAP_RESAMPLES, st.BOOTSTRAP_SEED, lambda k, v, s: rows.append((k, v, s)))
    except Stop as e:
        sys.exit(f"STOP, no keys: {e}")
    t.drop(columns=["stream_nodes"]).to_csv(os.path.join(a.out, "table_all_threshold.csv"), index=False, lineterminator="\n")
    nodes.to_csv(os.path.join(a.out, "table_all_threshold_nodes.csv"), index=False, lineterminator="\n")
    write_keys(os.path.join(a.out, "paper_numbers_all_threshold.csv"), rows)
    print(f"band {band!r}; {len(t)} units, {len(nodes)} streams against the replay; {len(rows)} keys")
    for k, v, _ in rows:
        print(f"{k} = {v}")


if __name__ == "__main__":
    main()
