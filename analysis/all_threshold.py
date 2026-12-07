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

  patterns the pattern checks of the arm against Pre-HUSPM-Joint-fixed-threshold after every operation
           (results/verify-joint/husps-*-all-threshold, RECORDS): every record exits 0 and ran on the
           src tree under which the campaign was written (the tree of its commit, and its source_sha256
           recomputed from that tree: the LF digest, or the legacy Windows digest of records before 2026-12-05); every checked
           stream has one reference row per row of the arm and as many rows as the same stream of the
           campaign (operations + 1); the streams and settings no record covers are written as keys.

Stops without keys when a run is missing or unfinished, when two runs of an arm disagree on a counter,
or when the two arms report a different number of patterns after an operation.

  python analysis/all_threshold.py            # writes figures/campaign/table_all_threshold.csv and
                                              # figures/campaign/paper_numbers_all_threshold.csv
  python analysis/all_threshold.py --self-test
"""
import argparse
import csv
import glob
import json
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


# ---------------------------------------------------------------------- pattern checks of the arm
VERIFY = os.path.join(REPO, "results", "verify-joint")
REFERENCE = "Pre-HUSPM-Joint-fixed-threshold"
RECORDS = {"SC2": ["husps-sc2-all-threshold", "husps-sc2-dunnhumby-all-threshold"],
           "mixed": ["husps-mixed-all-threshold"],
           "LONG": [f"husps-long-{s}{d}-all-threshold" for s in ("sc8", "sc8p", "sc9", "sc10", "sc10h")
                    for d in ("", "-dunnhumby")],
           "ORII": ["husps-long-sc11-all-threshold"]}
VERIFY_SOURCE = "results/verify-joint/husps-*-all-threshold/verify_husps.csv"


def _git(*args):
    import subprocess
    return subprocess.run(["git", *args], cwd=REPO, check=True, capture_output=True, text=True).stdout


def source_digests(tree):
    """The source_sha256 values a record of this src tree can carry, recomputed from its blobs: the
    LF digest (paths sorted with case, LF), which record_run.digest_of writes on every system since
    2026-12-05 and which macOS wrote before; and the legacy Windows digest written before that date
    (git checks the files out with CRLF there, and WindowsPath sorts the paths without case)."""
    import hashlib
    import subprocess
    entries = [ln.split("\t", 1) for ln in _git("ls-tree", "-r", tree).splitlines()]
    files = {("src/" + path): spec.split()[2] for spec, path in entries if path.endswith(".java")}
    blobs = {p: subprocess.run(["git", "cat-file", "blob", b], cwd=REPO, check=True, capture_output=True).stdout
             for p, b in files.items()}
    out = {}
    for name, order, crlf in (("LF digest", sorted(files), False),
                              ("legacy Windows digest", sorted(files, key=lambda p: p.lower().replace("/", "\\")), True)):
        h = hashlib.sha256()
        for p in order:
            h.update(p.encode())
            h.update(b"\0")
            h.update(blobs[p].replace(b"\r\n", b"\n").replace(b"\n", b"\r\n") if crlf else blobs[p])
        out[h.hexdigest()] = name
    return out


def git_provenance(paths=("results/campaign-all-threshold",)):
    """The src tree of every commit that wrote the campaign paths (results/campaign-all-threshold by
    default; one tree, or stop), and a check that a record ran on that tree: the tree of its commit is the
    campaign's, and its source_sha256 is the LF digest or the legacy Windows digest of that tree (so the
    files compiled were the commit's; record_run.py refuses to run with src changed)."""
    commits = _git("log", "--format=%H", "--", *paths).split()
    if not commits:
        raise Stop(f"no commit wrote {', '.join(paths)}")
    trees = set(_git("rev-parse", *[c + ":src" for c in commits]).split())
    if len(trees) != 1:
        raise Stop(f"the campaign was written under {len(trees)} src trees")
    tree = trees.pop()
    digests = source_digests(tree)

    def check(name, meta):
        commit = str(meta.get("git_commit", ""))
        t = _git("rev-parse", commit + ":src").strip()
        if t != tree:
            raise Stop(f"{name}: commit {commit[:9]} has src tree {t[:9]}, the campaign {tree[:9]}")
        if meta.get("source_sha256") not in digests:
            raise Stop(f"{name}: source_sha256 {str(meta.get('source_sha256'))[:12]} is neither the LF digest nor "
                       f"the legacy Windows digest of src tree {tree[:9]}")
        return digests[meta["source_sha256"]]
    return check, tree, len(commits)


def pattern_checks(df, verify_root, records, provenance, put):
    """The pattern checks of the arm against the reference arm, record by record. Stops when a record
    is missing, did not exit 0, ran on another src tree than the campaign, holds another arm, or when
    a stream has not one reference row per row of the arm, or another number of rows than the same
    stream of the campaign (operations + 1). A comparison is a mismatch when its status is not match,
    or it reports a missing or extra pattern, a utility gap, or another number of patterns than the
    reference. The streams the records leave out are counted, not hidden."""
    src = VERIFY_SOURCE
    camp = df[df["arm"] == ARM]
    rows_of = {}
    for (sc, d, s, _), n in camp.groupby(["scenario", "dataset", "seed", "run"]).size().items():
        rows_of.setdefault((sc, d, int(s)), set()).add(int(n))
    if any(len(v) != 1 for v in rows_of.values()):
        raise Stop("runs of a stream of the campaign hold different numbers of rows")
    rows_of = {k: v.pop() for k, v in rows_of.items()}
    key = ["scenario", "dataset", "seed", "iteration"]
    total_cmp = total_bad = 0
    systems = {}
    names = []
    scope_frames = {}
    for scope, recs in records.items():
        frames = []
        for name in recs:
            d = os.path.join(verify_root, name)
            meta_path, f_path = os.path.join(d, "run_meta.json"), os.path.join(d, "verify_husps.csv")
            for p in (meta_path, f_path):
                if not os.path.exists(p):
                    raise Stop(f"{name}: no {os.path.basename(p)} under {d}")
            meta = json.load(open(meta_path, encoding="utf-8"))
            if meta.get("exit_code") != 0:
                raise Stop(f"{name}: exit code {meta.get('exit_code')!r}")
            provenance(name, meta)
            system = str(meta.get("os", "unknown")).split(" ")[0] or "unknown"
            systems[system] = systems.get(system, 0) + 1
            f = pd.read_csv(f_path)
            if set(f["arm"]) != {REFERENCE, ARM}:
                raise Stop(f"{name}: arms {sorted(set(f['arm']))}, expected {REFERENCE} and {ARM}")
            ref, cmp_ = f[f["arm"] == REFERENCE], f[f["arm"] == ARM]
            if (ref["status"] != "reference").any() or (cmp_["status"] == "reference").any():
                raise Stop(f"{name}: a reference status on the wrong arm")
            if ref.duplicated(key).any() or cmp_.duplicated(key).any() or len(ref) != len(cmp_):
                raise Stop(f"{name}: {len(cmp_)} rows of the arm, {len(ref)} reference rows, or a row twice")
            m = cmp_.merge(ref[key + ["husps"]].rename(columns={"husps": "ref_husps"}), on=key, how="left")
            if m["ref_husps"].isna().any():
                raise Stop(f"{name}: {int(m['ref_husps'].isna().sum())} rows of the arm without a reference row")
            if (m["reference_husps"] != m["ref_husps"]).any():
                raise Stop(f"{name}: the reference count of a comparison is not the reference row's count")
            frames.append(m.assign(record=name))
            names.append(name)
        r = pd.concat(frames, ignore_index=True)
        scope_frames[scope] = r
        bad = ((r["status"] != "match") | (r["missing"] != 0) | (r["extra"] != 0)
               | (pd.to_numeric(r["max_utility_gap"]).abs() > 0) | (r["husps"] != r["reference_husps"]))
        per_stream = r.groupby(["scenario", "dataset", "seed"]).size()
        for (sc, d, s), n in per_stream.items():
            want = rows_of.get((sc, d, int(s)))
            if want is None:
                raise Stop(f"{scope}: checked stream {sc} {d} seed {s} is not a stream of the campaign")
            if n != want:
                raise Stop(f"{scope}: {sc} {d} seed {s}: {n} checked rows, the campaign stream has {want}")
        in_scope = [k for k in rows_of if SETTING.get(k[0]) == scope]
        pairs = {(sc, d) for sc, d, _ in in_scope}
        got_pairs = {(sc, d) for sc, d, _ in per_stream.index}
        put(f"verify_all_threshold_{scope}_comparisons", len(r), src)
        put(f"verify_all_threshold_{scope}_mismatches", int(bad.sum()), src)
        put(f"verify_all_threshold_{scope}_streams",
            f"{len(got_pairs)} of {len(pairs)} (scenario, database) pairs, {len(per_stream)} of {len(in_scope)} streams", src)
        missing = sorted(pairs - got_pairs)
        if missing:
            put(f"verify_all_threshold_{scope}_unchecked", "; ".join(f"{sc} {d}" for sc, d in missing), src)
        total_cmp += len(r)
        total_bad += int(bad.sum())
    put("verify_all_threshold_comparisons", total_cmp, src)
    put("verify_all_threshold_mismatches", total_bad, src)
    put("verify_all_threshold_reference_arm", REFERENCE, src)
    put("verify_all_threshold_records", f"{len(names)} records: " + "; ".join(names), src)
    put("verify_all_threshold_records_by_system", "; ".join(f"{v} on {k}" for k, v in sorted(systems.items())), src)
    unchecked = sorted({SETTING[k[0]] for k in rows_of} - set(records))
    put("verify_all_threshold_settings_unchecked",
        "; ".join(f"{s} ({len({(k[0], k[1]) for k in rows_of if SETTING[k[0]] == s})} (scenario, database) pairs)" for s in unchecked) or "none", src)
    return total_cmp, total_bad, scope_frames


# ---------------------------------------------------------------------- the two exactness cells of the summary table
# The summary table reports, for the long streams and the retail log, the comparisons of every arm of the
# campaign with the reference arm (keys verify_long_all_* of scenario_tables.py and ORII_verify_* of
# replay_log.py). Those records also hold the remining arms, compared with the same reference; the records
# of the always-at-threshold arm hold only the reference arm and the arm. The cells add the comparisons of
# the arm to the comparisons already counted, and the arm is linked to the remining arms through the
# reference: the reference arm runs the same code on the same streams in both kinds of record (checked by
# a diff of the src trees in letter v126), and its pattern count after every operation must be the count
# of the record the cell already reads.
CELLS = {"LONG": ("verify_long_all", "verify_long_all_with_all_threshold"),
         "ORII": ("ORII_verify", "ORII_verify_with_all_threshold")}
REMINE_ARM = "Remine-from-scratch"
OP_KEY = ["scenario", "dataset", "seed", "iteration", "op_type"]


def stream_operations():
    """common.StreamPlans.OPERATIONS, read from the source the long streams are built by."""
    src = open(os.path.join(REPO, "src", "common", "StreamPlans.java"), encoding="utf-8").read()
    m = re.search(r"public static final int OPERATIONS = (\d+);", src)
    if not m:
        raise Stop("src/common/StreamPlans.java: no OPERATIONS constant")
    return int(m.group(1))


def read_old_keys(out):
    """The keys of figures/campaign/paper_numbers*.csv but this tool's own file."""
    keys = {}
    for f in sorted(glob.glob(os.path.join(out, "paper_numbers*.csv"))):
        if os.path.basename(f) == "paper_numbers_all_threshold.csv":
            continue
        for row in csv.DictReader(open(f, encoding="utf-8")):
            keys[row["key"]] = (row["value"], row["source"])
    return keys


def _number(old, key):
    if key not in old:
        raise Stop(f"no key {key}")
    try:
        return int(str(old[key][0]).replace(",", ""))
    except ValueError:
        raise Stop(f"{key} = {old[key][0]!r} is not a count")


def old_records(old, verify_root):
    """{scope: [directories of the current records the cell already reads]}."""
    import verify_records
    if "verify_long_all_records" not in old or "ORII_verify_comparisons" not in old:
        raise Stop("no key verify_long_all_records or ORII_verify_comparisons")
    long_names = [n for n in old["verify_long_all_records"][0].split("; ") if n]
    m = re.fullmatch(r"results/verify-joint/([^/]+)/verify_husps\.csv", old["ORII_verify_comparisons"][1])
    if not long_names or not m:
        raise Stop("the records of the two cells cannot be read from their keys")
    return {"LONG": [verify_records.record_dir(n, verify_root) for n in long_names],
            "ORII": [verify_records.record_dir(m.group(1), verify_root)]}


def reference_link(scope_frames, dirs):
    """(operations, equal, without an old row): the reference counts of the arm's records against the
    reference rows of the records the cells read. Stops when those records give two counts for one
    operation."""
    n = equal = missing = 0
    for scope, ds in dirs.items():
        fr = [pd.read_csv(os.path.join(d, "verify_husps.csv")) for d in ds]
        ref = pd.concat(fr, ignore_index=True)
        ref = ref[ref["status"] == "reference"]
        if (ref.groupby(OP_KEY)["husps"].nunique() > 1).any():
            raise Stop(f"{scope}: the records the cell reads give two reference counts for one operation")
        old_n = ref.groupby(OP_KEY)["husps"].first()
        new_n = scope_frames[scope].groupby(OP_KEY)["ref_husps"].first()
        j = new_n.to_frame("new").join(old_n.to_frame("old"), how="left")
        n += len(j)
        missing += int(j["old"].isna().sum())
        equal += int((j["new"] == j["old"]).sum())
    return n, equal, missing


def exactness_cells(scope_frames, old, link, put):
    """The keys of the two exactness cells with the always-at-threshold arm added. Stops when a key of
    a cell is missing or unfinished, when its reference is another arm, when its records hold no remining
    arm, when it counts the arm already, when a comparison of the arm is counted twice, when a stream of
    the arm has another number of rows than its operations plus the initial mine, or when the reference
    count of an operation differs from the record the cell reads."""
    src = "figures/campaign/paper_numbers*.csv; " + VERIFY_SOURCE
    if old.get("verify_long_all_status", ("",))[0] != "finished":
        raise Stop(f"verify_long_all_status is {old.get('verify_long_all_status', ('missing',))[0]!r}")
    want_rows = {"LONG": stream_operations() + 1, "ORII": _number(old, "ORII_verify_operations") + 1}
    totals = {}
    for scope, (old_p, new_p) in CELLS.items():
        if scope not in scope_frames:
            raise Stop(f"no pattern check of the arm in scope {scope}")
        r = scope_frames[scope]
        ref_arm = old.get(f"{old_p}_reference_arm", ("",))[0]
        if ref_arm != REFERENCE:
            raise Stop(f"{old_p}_reference_arm is {ref_arm!r}, the arm was checked against {REFERENCE}")
        arms = old.get(f"{old_p}_arms", ("",))[0].split("; ")
        if REMINE_ARM not in arms:
            raise Stop(f"{old_p}_arms holds no {REMINE_ARM}: the cell does not compare with remining")
        if ARM in arms:
            raise Stop(f"{old_p}_arms holds {ARM} already: adding its records would count them twice")
        if r.duplicated(OP_KEY).any():
            raise Stop(f"{scope}: {int(r.duplicated(OP_KEY).sum())} comparisons of the arm counted twice")
        per_stream = r.groupby(["scenario", "dataset", "seed"]).size()
        off = per_stream[per_stream != want_rows[scope]]
        if len(off):
            raise Stop(f"{scope}: {len(off)} streams of the arm without {want_rows[scope]} rows, e.g. "
                       f"{off.index[0]}: {int(off.iloc[0])}")
        bad = ((r["status"] != "match") | (r["missing"] != 0) | (r["extra"] != 0)
               | (pd.to_numeric(r["max_utility_gap"]).abs() > 0) | (r["husps"] != r["reference_husps"]))
        n_old, b_old = _number(old, f"{old_p}_comparisons"), _number(old, f"{old_p}_mismatches")
        n_new, b_new = n_old + len(r), b_old + int(bad.sum())
        if n_new - n_old != len(per_stream) * want_rows[scope]:
            raise Stop(f"{scope}: {n_new - n_old} comparisons added, {len(per_stream)} streams of {want_rows[scope]} rows")
        totals[scope] = (n_new, b_new)
        put(f"{new_p}_comparisons", n_new, src)
        put(f"{new_p}_mismatches", b_new, src)
        put(f"{new_p}_added", f"{len(r)} comparisons of {ARM} on {len(per_stream)} streams of {want_rows[scope]} rows "
                              f"to {n_old} of {old_p}", src)
    n, equal, missing = link
    if n == 0 or equal != n or missing:
        raise Stop(f"reference counts: {equal} of {n} operations equal to the records the cells read, {missing} without one")
    put("verify_all_threshold_reference_link",
        f"{equal} of {n} operations: the reference count after each operation equals the record the cell reads", src)
    return totals


# ---------------------------------------------------------------------- the rule of PIHUP-MOD in the two exactness cells
# The arm of PIHUP-MOD's rule at the fixed lower threshold (TOTAL_COUNTER) was checked on the long streams
# against the same reference arm (TOTAL_COUNTER_RECORDS, run on the src tree of the long steps of
# results/campaign-total-counter). The long cell adds its comparisons to the cell with the always-at-threshold
# arm; the retail-log record the cell reads holds the arm already (ORII_verify_arms), so that cell is the
# cell with the always-at-threshold arm, unchanged. Keys *_every_arm_*.
TOTAL_COUNTER = "Joint-rule+total-counter"
LONG_SCENARIOS = ("SC8", "SC8P", "SC9", "SC10", "SC10H")
TOTAL_COUNTER_CAMPAIGN = tuple(f"results/campaign-total-counter/s0r0/{sc}" for sc in LONG_SCENARIOS)
TOTAL_COUNTER_RECORDS = [f"husps-long-{s.lower()}{d}-total-counter" for s in LONG_SCENARIOS for d in ("", "-dunnhumby")]
TOTAL_COUNTER_SOURCE = "results/verify-joint/husps-long-*-total-counter/verify_husps.csv"
EVERY_ARM = {"LONG": ("verify_long_all_with_all_threshold", "verify_long_all_every_arm"),
             "ORII": ("ORII_verify_with_all_threshold", "ORII_verify_every_arm")}


def read_arm_records(verify_root, names, arm, provenance):
    """The comparisons of one arm against REFERENCE in the named records, merged with their reference
    rows (column ref_husps). Stops as pattern_checks stops on a record."""
    key = ["scenario", "dataset", "seed", "iteration"]
    frames = []
    for name in names:
        d = os.path.join(verify_root, name)
        meta_path, f_path = os.path.join(d, "run_meta.json"), os.path.join(d, "verify_husps.csv")
        for p in (meta_path, f_path):
            if not os.path.exists(p):
                raise Stop(f"{name}: no {os.path.basename(p)} under {d}")
        meta = json.load(open(meta_path, encoding="utf-8"))
        if meta.get("exit_code") != 0:
            raise Stop(f"{name}: exit code {meta.get('exit_code')!r}")
        provenance(name, meta)
        f = pd.read_csv(f_path)
        if set(f["arm"]) != {REFERENCE, arm}:
            raise Stop(f"{name}: arms {sorted(set(f['arm']))}, expected {REFERENCE} and {arm}")
        ref, cmp_ = f[f["arm"] == REFERENCE], f[f["arm"] == arm]
        if (ref["status"] != "reference").any() or (cmp_["status"] == "reference").any():
            raise Stop(f"{name}: a reference status on the wrong arm")
        if ref.duplicated(key).any() or cmp_.duplicated(key).any() or len(ref) != len(cmp_):
            raise Stop(f"{name}: {len(cmp_)} rows of the arm, {len(ref)} reference rows, or a row twice")
        m = cmp_.merge(ref[key + ["husps"]].rename(columns={"husps": "ref_husps"}), on=key, how="left")
        if m["ref_husps"].isna().any():
            raise Stop(f"{name}: {int(m['ref_husps'].isna().sum())} rows of the arm without a reference row")
        if (m["reference_husps"] != m["ref_husps"]).any():
            raise Stop(f"{name}: the reference count of a comparison is not the reference row's count")
        frames.append(m.assign(record=name))
    if not frames:
        raise Stop("no record of the arm")
    return pd.concat(frames, ignore_index=True)


def every_arm_cells(r, streams, totals, old, link, put):
    """The keys of the two exactness cells with TOTAL_COUNTER added. r: its comparisons (read_arm_records);
    streams: the (scenario, database, seed) streams the arm was timed on, which the records must cover
    exactly; totals: {scope: (comparisons, mismatches)} of the cells with the always-at-threshold arm;
    link: reference_link of r against the records the long cell reads. Stops when the arm is in the long
    cell already, or not in the retail-log cell; when a comparison is counted twice; when a stream has
    another number of rows than its operations plus the initial mine; when the records and the timed
    streams differ; or when a reference count differs from the record the cell reads."""
    src = "figures/campaign/paper_numbers*.csv; " + TOTAL_COUNTER_SOURCE
    if TOTAL_COUNTER in old.get("verify_long_all_arms", ("",))[0].split("; "):
        raise Stop(f"verify_long_all_arms holds {TOTAL_COUNTER} already: adding its records would count them twice")
    if TOTAL_COUNTER not in old.get("ORII_verify_arms", ("",))[0].split("; "):
        raise Stop(f"ORII_verify_arms holds no {TOTAL_COUNTER}: the retail-log cell would miss the arm")
    if r.duplicated(OP_KEY).any():
        raise Stop(f"{int(r.duplicated(OP_KEY).sum())} comparisons of {TOTAL_COUNTER} counted twice")
    want = stream_operations() + 1
    per_stream = r.groupby(["scenario", "dataset", "seed"]).size()
    off = per_stream[per_stream != want]
    if len(off):
        raise Stop(f"{len(off)} streams of {TOTAL_COUNTER} without {want} rows, e.g. {off.index[0]}: {int(off.iloc[0])}")
    got = {(sc, d, int(s)) for sc, d, s in per_stream.index}
    if got != set(streams):
        raise Stop(f"checked streams {len(got)}, timed streams {len(streams)}: not checked "
                   f"{sorted(set(streams) - got)[:3]}, not timed {sorted(got - set(streams))[:3]}")
    n, equal, missing = link
    if n == 0 or equal != n or missing:
        raise Stop(f"reference counts of {TOTAL_COUNTER}: {equal} of {n} operations equal to the records the long cell reads, "
                   f"{missing} without one")
    bad = ((r["status"] != "match") | (r["missing"] != 0) | (r["extra"] != 0)
           | (pd.to_numeric(r["max_utility_gap"]).abs() > 0) | (r["husps"] != r["reference_husps"]))
    for scope, (old_p, new_p) in EVERY_ARM.items():
        if scope not in totals:
            raise Stop(f"no total of {old_p}")
        n_old, b_old = totals[scope]
        add_n, add_b = (len(r), int(bad.sum())) if scope == "LONG" else (0, 0)
        put(f"{new_p}_comparisons", n_old + add_n, src)
        put(f"{new_p}_mismatches", b_old + add_b, src)
        put(f"{new_p}_added", (f"{add_n} comparisons of {TOTAL_COUNTER} on {len(per_stream)} streams of {want} rows "
                               f"to {n_old} of {old_p}") if scope == "LONG" else
            f"none: ORII_verify_arms holds {TOTAL_COUNTER}; {n_old} of {old_p}", src)
    put("verify_total_counter_long_comparisons", len(r), src)
    put("verify_total_counter_long_mismatches", int(bad.sum()), src)
    put("verify_total_counter_long_streams", len(per_stream), src)
    put("verify_total_counter_reference_link",
        f"{equal} of {n} operations: the reference count after each operation equals the record the long cell reads", src)


def timed_streams(root):
    """(scenario, database, seed) of the finished TOTAL_COUNTER arms of the long steps of the campaign."""
    out = set()
    for sc in LONG_SCENARIOS:
        for f in glob.glob(os.path.join(root, "s*r*", sc, "*", TOTAL_COUNTER, f"{sc}_long.csv")):
            if os.path.exists(os.path.join(os.path.dirname(f), "DONE")):
                g = pd.read_csv(f, usecols=["dataset", "seed"])
                out |= {(sc, d, int(s)) for d, s in zip(g["dataset"], g["seed"])}
    return out


def analyse(tree, replay_frames, band, resamples, seed, put, checks=None):
    """checks = (verify_root, records, provenance) adds the pattern checks of the arm."""
    df = read_tree(tree)
    t, samples, ops = units(df, resamples, seed, band)
    nodes = replay_check(t, replay_frames)
    keys(t, samples, nodes, ops, band, resamples, seed, put)
    if checks is not None:
        verify_root, records, provenance = checks[:3]
        _, _, frames = pattern_checks(df, verify_root, records, provenance, put)
        if len(checks) > 3:             # the old keys: add the arm to the two exactness cells
            old = checks[3]
            dirs = old_records(old, verify_root)
            totals = exactness_cells(frames, old, reference_link(frames, dirs), put)
            if len(checks) > 4:         # then the rule of PIHUP-MOD: (provenance, timing tree)
                tc_provenance, tc_tree = checks[4]
                r = read_arm_records(verify_root, TOTAL_COUNTER_RECORDS, TOTAL_COUNTER, tc_provenance)
                every_arm_cells(r, timed_streams(tc_tree), totals, old,
                                reference_link({"LONG": r}, {"LONG": dirs["LONG"]}), put)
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


def _fake_verify(root, drop_seed=None, short=False, status=None, extra=None, exit_code=0, bad_ref=False,
                 other_arm=False, refused=False, skip_record=None):
    """Records v-sc2 (SC2 SIGN seed 42) and v-mixed (SC6 SIGN, 5 seeds), three rows a stream as _fake
    writes them."""
    out = os.path.join(root, "verify")
    streams = {"v-sc2": [("SC2", 42)], "v-mixed": [("SC6", s) for s in (42, 1337, 2024, 31415, 271828)]}
    for name, ss in streams.items():
        if name == skip_record:
            continue
        d = os.path.join(out, name)
        os.makedirs(d)
        json.dump({"exit_code": exit_code if name == "v-sc2" else 0, "git_commit": "x", "os": "Darwin 25.0",
                   "refused": refused and name == "v-mixed"}, open(os.path.join(d, "run_meta.json"), "w"))
        rows = []
        for sc, seed in ss:
            if drop_seed == seed:
                continue
            for it in range(2 if (short and sc == "SC2") else 3):
                for arm in (REFERENCE, ARM):
                    st_, mi, ex, ref_n = ("reference" if arm == REFERENCE else "match"), 0, 0, 7
                    if arm == ARM and sc == "SC6" and seed == 1337 and it == 1:
                        st_ = status or st_
                        ex = extra or 0
                        ref_n = 8 if bad_ref else 7
                    name_arm = "Other-arm" if (other_arm and arm == ARM) else arm
                    rows.append(dict(scenario=sc, dataset="SIGN", seed=seed, arm=name_arm, iteration=it,
                                     op_type=f"{sc}_INC", reference_husps=ref_n, husps=7, missing=mi, extra=ex,
                                     max_utility_gap=0, status=st_))
        pd.DataFrame(rows).to_csv(os.path.join(d, "verify_husps.csv"), index=False)
    return out


def _stub_provenance(name, meta):
    if meta.get("refused"):
        raise Stop(f"{name}: another src tree")
    return "macOS"


def pattern_self_test():
    base = {("SC2", "SIGN", METHOD): [1000] * 5, ("SC2", "SIGN", ARM): [2000] * 5,
            ("SC6", "SIGN", METHOD): [1000] * 5, ("SC6", "SIGN", ARM): [1050] * 5}
    recs = {"SC2": ["v-sc2"], "mixed": ["v-mixed"]}
    clean = {"verify_all_threshold_comparisons": "18", "verify_all_threshold_mismatches": "0",
             "verify_all_threshold_SC2_streams": "1 of 1 (scenario, database) pairs, 1 of 1 streams",
             "verify_all_threshold_mixed_streams": "1 of 1 (scenario, database) pairs, 5 of 5 streams",
             "verify_all_threshold_settings_unchecked": "none",
             "verify_all_threshold_records_by_system": "2 on Darwin"}
    cases = [
        ("pattern checks, all match", {}, recs, clean),
        ("a comparison with status mismatch", dict(status="mismatch"), recs,
         {"verify_all_threshold_mismatches": "1", "verify_all_threshold_mixed_mismatches": "1",
          "verify_all_threshold_SC2_mismatches": "0"}),
        ("status match with an extra pattern", dict(extra=1), recs, {"verify_all_threshold_mismatches": "1"}),
        ("a stream the record leaves out", dict(drop_seed=31415), recs,
         {"verify_all_threshold_comparisons": "15",
          "verify_all_threshold_mixed_streams": "1 of 1 (scenario, database) pairs, 4 of 5 streams"}),
        ("a setting without a record", {}, {"mixed": ["v-mixed"]},
         {"verify_all_threshold_settings_unchecked": "SC2 (1 (scenario, database) pairs)"}),
        ("a stream shorter than the campaign's", dict(short=True), recs, "stop"),
        ("a record that did not exit 0", dict(exit_code=1), recs, "stop"),
        ("a record on another src tree", dict(refused=True), recs, "stop"),
        ("a reference count unlike the reference row", dict(bad_ref=True), recs, "stop"),
        ("another arm in a record", dict(other_arm=True), recs, "stop"),
        ("a missing record", dict(skip_record="v-mixed"), recs, "stop"),
    ]
    ok_all = []
    for name, kw, records, want in cases:
        root = tempfile.mkdtemp(prefix="all_threshold_verify_")
        try:
            _fake(root, times=base)
            vroot = _fake_verify(root, **kw)
            got = {}
            try:
                pattern_checks(read_tree(root), vroot, records, _stub_provenance,
                               lambda k, v, s: got.__setitem__(k, str(v)))
                res = got
            except Stop:
                res = "stop"
            if isinstance(want, dict):
                ok = isinstance(res, dict) and all(res.get(k) == v for k, v in want.items())
            else:
                ok = res == "stop"
            shown = res if not isinstance(res, dict) else ({k: res.get(k) for k in want} if isinstance(want, dict) else "keys, no stop")
            print(f"  {'ok ' if ok else 'BAD'} {name}" + ("" if ok else f": got {shown}"))
            ok_all.append(ok)
        finally:
            shutil.rmtree(root)
    # the two recorded digests (one record per system) are recomputed from the blobs of their commit
    for name in ("husps-sc2-all-threshold", "husps-long-sc8-all-threshold"):
        p = os.path.join(VERIFY, name, "run_meta.json")
        if not os.path.exists(p):
            print(f"  BAD source digest of {name}: no record")
            ok_all.append(False)
            continue
        meta = json.load(open(p, encoding="utf-8"))
        tree = _git("rev-parse", meta["git_commit"] + ":src").strip()
        d = source_digests(tree)
        ok = meta["source_sha256"] in d
        print(f"  {'ok ' if ok else 'BAD'} source digest of {name} recomputed from src tree {tree[:9]}"
              + (f" ({d.get(meta['source_sha256'])})" if ok else ""))
        ok_all.append(ok)
    return ok_all


def _cell_frames(long_streams=2, orii_rows=5, long_rows=None):
    long_rows = long_rows or stream_operations() + 1
    def frame(sc, d, seeds, rows):
        out = []
        for seed in seeds:
            for it in range(rows):
                out.append(dict(scenario=sc, dataset=d, seed=seed, iteration=it, op_type=f"{sc}_OP", status="match",
                                missing=0, extra=0, max_utility_gap=0, husps=7, reference_husps=7, ref_husps=7))
        return pd.DataFrame(out)
    return {"LONG": frame("SC8", "SIGN", [42, 1337][:long_streams], long_rows),
            "ORII": frame("SC11", "ONLINERETAIL", [42], orii_rows)}


def _cell_old(**kw):
    old = {"verify_long_all_status": ("finished", ""), "verify_long_all_comparisons": ("1000", ""),
           "verify_long_all_mismatches": ("0", ""), "verify_long_all_reference_arm": (REFERENCE, ""),
           "verify_long_all_arms": (f"{METHOD}; {REMINE_ARM}", ""),
           "ORII_verify_comparisons": ("3,633", "results/verify-joint/husps-long-sc11/verify_husps.csv"),
           "ORII_verify_mismatches": ("0", ""), "ORII_verify_reference_arm": (REFERENCE, ""),
           "ORII_verify_arms": (f"{METHOD}; {REMINE_ARM}", ""), "ORII_verify_operations": ("4", "")}
    old.update(kw)
    return old


def exactness_self_test():
    rows = stream_operations() + 1
    fr = _cell_frames()
    dup = {**fr, "LONG": pd.concat([fr["LONG"], fr["LONG"][fr["LONG"]["seed"] == 42]], ignore_index=True)}
    # one comparison twice in place of another: every stream keeps its length, only the duplicate shows
    swap = fr["LONG"].copy()
    swap.loc[1, "iteration"] = 0
    # one stream a row short and another a row long: the total is right, only the per-stream count shows
    uneven = fr["LONG"].copy()
    extra_row = uneven[uneven["seed"] == 1337].iloc[[-1]].assign(iteration=rows)
    uneven = pd.concat([uneven.drop(index=uneven[uneven["seed"] == 42].index[-1]), extra_row], ignore_index=True)
    clean = {"verify_long_all_with_all_threshold_comparisons": str(1000 + 2 * rows),
             "verify_long_all_with_all_threshold_mismatches": "0",
             "ORII_verify_with_all_threshold_comparisons": str(3633 + 5),
             "ORII_verify_with_all_threshold_mismatches": "0"}
    mism = _cell_frames()
    mism["ORII"].loc[2, "extra"] = 1
    cases = [
        ("exactness cells, clean", fr, _cell_old(), (10, 10, 0), clean),
        ("exactness cells, a mismatch of the arm is counted", mism, _cell_old(), (10, 10, 0),
         {"ORII_verify_with_all_threshold_mismatches": "1"}),
        ("exactness cells, a record counted twice", dup, _cell_old(), (10, 10, 0), "stop"),
        ("exactness cells, a comparison twice in place of another", {**fr, "LONG": swap}, _cell_old(), (10, 10, 0), "stop"),
        ("exactness cells, streams a row short and a row long", {**fr, "LONG": uneven}, _cell_old(), (10, 10, 0), "stop"),
        ("exactness cells, the arm already in the cell", fr,
         _cell_old(verify_long_all_arms=(f"{METHOD}; {REMINE_ARM}; {ARM}", "")), (10, 10, 0), "stop"),
        ("exactness cells, another reference arm", fr,
         _cell_old(ORII_verify_reference_arm=(REMINE_ARM, "")), (10, 10, 0), "stop"),
        ("exactness cells, no remining arm in the cell", fr,
         _cell_old(verify_long_all_arms=(METHOD, "")), (10, 10, 0), "stop"),
        ("exactness cells, a long stream of another length", _cell_frames(long_rows=rows - 1), _cell_old(),
         (10, 10, 0), "stop"),
        ("exactness cells, a reference count unlike the cell's record", fr, _cell_old(), (10, 9, 0), "stop"),
        ("exactness cells, no operation linked", fr, _cell_old(), (0, 0, 0), "stop"),
        ("exactness cells, the long cell unfinished", fr,
         _cell_old(verify_long_all_status=("incomplete", "")), (10, 10, 0), "stop"),
    ]
    ok_all = []
    for name, frames, old, link, want in cases:
        got = {}
        try:
            exactness_cells(frames, old, link, lambda k, v, s: got.__setitem__(k, str(v)))
            res = got
        except Stop:
            res = "stop"
        ok = (isinstance(want, dict) and isinstance(res, dict) and all(res.get(k) == v for k, v in want.items())) \
            or (want == "stop" and res == "stop")
        print(f"  {'ok ' if ok else 'BAD'} {name}" + ("" if ok else f": got {res}"))
        ok_all.append(ok)
    # reference_link on two fake records the cells read: one count equal, one off by one, one without a row
    root = tempfile.mkdtemp(prefix="all_threshold_link_")
    try:
        d = os.path.join(root, "old")
        os.makedirs(d)
        ref_rows = [dict(scenario="SC8", dataset="SIGN", seed=42, arm=REFERENCE, iteration=i, op_type="SC8_OP",
                         husps=7 if i != 1 else 8, status="reference") for i in range(2)]
        pd.DataFrame(ref_rows).to_csv(os.path.join(d, "verify_husps.csv"), index=False)
        new = {"LONG": _cell_frames(long_streams=1, long_rows=3)["LONG"]}
        got = reference_link(new, {"LONG": [d]})
        ok = got == (3, 1, 1)
        print(f"  {'ok ' if ok else 'BAD'} reference link counts equal, unequal and unmatched operations: {got}")
        ok_all.append(ok)
        pd.DataFrame(ref_rows + [dict(ref_rows[0], husps=9)]).to_csv(os.path.join(d, "verify_husps.csv"), index=False)
        try:
            reference_link(new, {"LONG": [d]})
            ok = False
        except Stop:
            ok = True
        print(f"  {'ok ' if ok else 'BAD'} reference link stops on two counts for one operation")
        ok_all.append(ok)
    finally:
        shutil.rmtree(root)
    return ok_all


def every_arm_self_test():
    """every_arm_cells on fake comparisons of TOTAL_COUNTER: two long streams of SC8 SIGN."""
    rows = stream_operations() + 1
    r = _cell_frames()["LONG"]
    streams = {("SC8", "SIGN", 42), ("SC8", "SIGN", 1337)}
    totals = {"LONG": (1000, 0), "ORII": (3638, 0)}
    old = _cell_old(ORII_verify_arms=(f"{METHOD}; {REMINE_ARM}; {TOTAL_COUNTER}", ""))
    link = (2 * rows, 2 * rows, 0)
    clean = {"verify_long_all_every_arm_comparisons": str(1000 + 2 * rows),
             "verify_long_all_every_arm_mismatches": "0",
             "ORII_verify_every_arm_comparisons": "3638", "ORII_verify_every_arm_mismatches": "0",
             "verify_total_counter_long_streams": "2"}
    mism = r.copy()
    mism.loc[3, "missing"] = 1
    gap = r.copy()
    gap["max_utility_gap"] = gap["max_utility_gap"].astype(float)
    gap.loc[4, "max_utility_gap"] = 0.5
    dup = pd.concat([r, r.iloc[[0]]], ignore_index=True)
    swap = r.copy()
    swap.loc[1, "iteration"] = 0
    cases = [
        ("every-arm cells, clean", r, streams, old, link, clean),
        ("every-arm cells, a missing pattern is counted", mism, streams, old, link,
         {"verify_long_all_every_arm_mismatches": "1", "ORII_verify_every_arm_mismatches": "0"}),
        ("every-arm cells, a utility gap is counted", gap, streams, old, link, {"verify_total_counter_long_mismatches": "1"}),
        ("every-arm cells, a comparison counted twice", dup, streams, old, link, "stop"),
        ("every-arm cells, a comparison twice in place of another", swap, streams, old, link, "stop"),
        ("every-arm cells, a timed stream not checked", r, streams | {("SC8", "SIGN", 2024)}, old, link, "stop"),
        ("every-arm cells, a checked stream not timed", r, {("SC8", "SIGN", 42)}, old, link, "stop"),
        ("every-arm cells, the arm already in the long cell", r, streams,
         _cell_old(verify_long_all_arms=(f"{METHOD}; {REMINE_ARM}; {TOTAL_COUNTER}", ""),
                   ORII_verify_arms=(f"{METHOD}; {TOTAL_COUNTER}", "")), link, "stop"),
        ("every-arm cells, the arm not in the retail-log cell", r, streams, _cell_old(), link, "stop"),
        ("every-arm cells, a reference count unlike the cell's record", r, streams, old, (2 * rows, 2 * rows - 1, 0), "stop"),
        ("every-arm cells, an operation without a record of the cell", r, streams, old, (2 * rows, 2 * rows - 1, 1), "stop"),
        ("every-arm cells, streams of another length", _cell_frames(long_rows=rows - 1)["LONG"], streams, old, link, "stop"),
    ]
    ok_all = []
    for name, frame, ss, o, ln, want in cases:
        got = {}
        try:
            every_arm_cells(frame, ss, totals, o, ln, lambda k, v, s_: got.__setitem__(k, str(v)))
            res = got
        except Stop:
            res = "stop"
        ok = (isinstance(want, dict) and isinstance(res, dict) and all(res.get(k) == v for k, v in want.items())) \
            or (want == "stop" and res == "stop")
        print(f"  {'ok ' if ok else 'BAD'} {name}" + ("" if ok else f": got {res}"))
        ok_all.append(ok)
    # read_arm_records: a record holding another arm stops
    root = tempfile.mkdtemp(prefix="all_threshold_tc_")
    try:
        vroot = _fake_verify(root)
        try:
            read_arm_records(vroot, ["v-sc2"], TOTAL_COUNTER, _stub_provenance)
            ok = False
        except Stop:
            ok = True
        print(f"  {'ok ' if ok else 'BAD'} every-arm records, a record of another arm stops")
        ok_all.append(ok)
        got = read_arm_records(vroot, ["v-sc2"], ARM, _stub_provenance)
        ok = len(got) == 3 and (got["ref_husps"] == 7).all()
        print(f"  {'ok ' if ok else 'BAD'} every-arm records, the comparisons of the named arm are read ({len(got)} rows)")
        ok_all.append(ok)
    finally:
        shutil.rmtree(root)
    return ok_all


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
    ok_all += pattern_self_test()
    ok_all += exactness_self_test()
    ok_all += every_arm_self_test()
    print(f"self-test: {sum(ok_all)} of {len(ok_all)} cases as expected")
    return all(ok_all)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", default=TREE)
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--verify", default=VERIFY)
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
        check, src_tree, n_commits = git_provenance()
        print(f"campaign: {n_commits} commits, src tree {src_tree}")
        tc_check, tc_tree, tc_commits = git_provenance(TOTAL_COUNTER_CAMPAIGN)
        print(f"long steps of campaign-total-counter: {tc_commits} commits, src tree {tc_tree}")
        t, nodes = analyse(a.tree, [pd.read_csv(p) for p in [REPLAY_SHORT] + REPLAY_LONG], band,
                           st.BOOTSTRAP_RESAMPLES, st.BOOTSTRAP_SEED, lambda k, v, s: rows.append((k, v, s)),
                           checks=(a.verify, RECORDS, check, read_old_keys(a.out),
                                   (tc_check, os.path.join(REPO, "results", "campaign-total-counter"))))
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
