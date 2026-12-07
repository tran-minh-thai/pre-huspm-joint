#!/usr/bin/env python3
"""Leave-one-database-out check of the timed ratios of the summary table.

    python3 analysis/loo_summary.py [--out figures/campaign]     # table and keys
    python3 analysis/loo_summary.py --self-test

For every timed row of the summary table whose ratio is a geometric mean over the settings of two or more
databases, the geometric mean is recomputed with the settings of each database left out in turn. A row
keeps its class when every leave-one-out value falls in the class of the full value under the tie band of
the A/A runs (above r faster, below 1/r slower, a tie in between; the classes of the paper).

Inputs, unrounded (the classes are decided on unrounded ratios):
  table_summary_points.csv              per comparison of the summary families (scenario_tables)
  table_total_counter_long_points.csv   per long stream, joint rule against the PIHUP-MOD rule (scenario_tables)
  table_all_threshold.csv               per unit, against always at the threshold (all_threshold)
Each row's geometric mean of its points must print as the key the table shows; a row whose points do not
give its key stops the run, so the check always reads the comparisons the table summarises.

Writes table_loo_summary.csv and paper_numbers_loo.csv (keys LOO_summary_*). Run after scenario_tables and
all_threshold.
"""
import argparse
import csv
import glob
import math
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
OUT = os.environ.get("HUSP_OUT_DIR") or os.path.join(REPO, "figures", "campaign")
sys.path.insert(0, HERE)

DATASETS = ("SIGN", "LEVIATHAN", "FIFA", "BIBLE", "BMS1", "KOSARAK", "C8T1S5I8N5K", "TAFENG", "DUNNHUMBY")
POINTS = "table_summary_points.csv"
TC_POINTS = "table_total_counter_long_points.csv"
ALL = "table_all_threshold.csv"
OWN_KEYS = "paper_numbers_loo.csv"

# The timed rows of the summary table, in its order: (comparison as the table prints it, source, selector,
# geometric-mean key). source "points": a family of table_summary_points.csv; "tc": the long PIHUP-MOD
# points; "all": table_all_threshold.csv, the units of a scenario or of a setting.
ROWS = [
    ("vs. IncUSP-Miner+, insertion streams", "points", "SC2_method_vs_IncUSP-Miner+"),
    ("vs. Remine-UUT, insertion streams", "points", "SC2_method_vs_Remine-own-UUT"),
    ("vs. Remine-UUT-R, insertion streams", "points", "SC2_method_vs_Remine-own-UUT-reuse"),
    ("vs. Remine, short streams", "points", "mixed_pooled_stream_vs_Remine"),
    ("vs. Remine-UUT, short streams", "points", "mixed_pooled_stream_vs_Remine-UUT"),
    ("vs. Remine-UUT-R, short streams", "points", "mixed_pooled_stream_vs_Remine-UUT-reuse"),
    ("vs. Remine, retail log", "orii", "ORII_Remine"),
    ("vs. Remine-UUT, retail log", "orii", "ORII_RemineUUT"),
    ("vs. Remine-UUT-R, retail log", "orii", "ORII_Remine-UUT-reuse"),
    ("joint rule vs. PIHUP-MOD, short streams", "points", "mixed_joint_rule_vs_PIHUPMOD"),
    ("joint rule vs. PIHUP-MOD, long streams", "tc", "LONG_joint_rule_vs_PIHUPMOD"),
    ("joint rule vs. PIHUP-MOD, retail log", "orii", "ORII_joint_rule_vs_PIHUPMOD"),
    ("Miner-UUT vs. HUSP-ULL, D_init", "points", "SC1_miner_at_threshold_vs_HUSP-ULL"),
    ("Miner-UUT vs. HUSP-ULL, D_init, cold", "points", "SC1_cold_miner_at_threshold_vs_HUSP-ULL"),
    ("Miner-UUT vs. HUSP-SP, D_init, cold", "points", "SC1_cold_miner_at_threshold_vs_HUSP-SP"),
    ("Miner-UUT vs. HUSP-ULL, whole database, cold", "points", "SC3_cold_miner_at_threshold_vs_HUSP-ULL"),
    ("Miner-UUT vs. HUSP-SP, whole database, cold", "points", "SC3_cold_miner_at_threshold_vs_HUSP-SP"),
    ("proposed method vs. HUSP-ULL, D_init, cold", "points", "SC1_cold_method_vs_HUSP-ULL"),
    ("proposed method vs. HUSP-SP, D_init, cold", "points", "SC1_cold_method_vs_HUSP-SP"),
    ("proposed method vs. HUSP-ULL, D_init", "points", "SC1_method_vs_HUSP-ULL"),
    ("vs. fixed lower threshold, short streams", "points", "mixed_pooled_stream_vs_FixedFloor"),
    ("vs. fixed lower threshold, retail log", "orii", "ORII_FixedFloor"),
    ("vs. fixed lower threshold, long streams", "points", "LONG_FixedFloor"),
    ("vs. always at the threshold, insertion streams", "all", "SC2"),
    ("vs. always at the threshold, stream cuts", "all", "SC5"),
    ("vs. always at the threshold, short streams", "all", "mixed"),
    ("vs. always at the threshold, long streams", "all", "LONG"),
    ("vs. always at the threshold, retail log", "all", "SC11"),
]


class Stop(Exception):
    pass


def geomean(x):
    x = list(x)
    return math.exp(sum(math.log(v) for v in x) / len(x))


def cls(v, r):
    return "faster" if v > r else ("slower" if v < 1 / r else "tie")


def dataset_of(group):
    hit = [t for t in str(group).split() if t in DATASETS]
    if len(hit) != 1:
        raise Stop(f"group {group!r}: {len(hit)} database names")
    return hit[0]


def geomean_key(source, sel):
    if source == "all":
        return f"summary_ratio_{sel}_all_threshold_geomean"
    if source == "orii":
        return f"summary_ratio_{sel}_geomean"
    return f"summary_ratio_{sel}_geomean"


def read_keys(out):
    keys = {}
    for f in sorted(glob.glob(os.path.join(out, "paper_numbers*.csv"))):
        if os.path.basename(f) == OWN_KEYS:
            continue
        for row in csv.DictReader(open(f, encoding="utf-8")):
            keys[row["key"]] = row["value"]
    return keys


def row_points(source, sel, tables):
    """[(database, unrounded ratio)] of a row; the retail log is one database (its own row)."""
    if source == "orii":
        return None
    if source == "all":
        t = tables["all"]
        g = t[(t["scenario"] == sel) | (t["setting"] == sel)]
        return [(dataset_of(u), float(v)) for u, v in zip(g["unit"], g["ratio"])] if sel != "SC11" else None
    t = tables["points"] if source == "points" else tables["tc"]
    g = t[t["family"] == sel]
    return [(dataset_of(x), float(v)) for x, v in zip(g["group"], g["ratio"])]


def analyse(tables, keys, r):
    out = []
    for label, source, sel in ROWS:
        k = geomean_key(source, sel)
        if k not in keys:
            raise Stop(f"{label}: no key {k}")
        pts = row_points(source, sel, tables)
        if pts is None:
            out.append(dict(comparison=label, key=k, settings=1, databases=1, considered=False))
            continue
        if not pts:
            raise Stop(f"{label}: no point of {sel}")
        full = geomean(v for _, v in pts)
        if f"{full:.3f}" != keys[k]:
            raise Stop(f"{label}: the points give {full:.6f}, the key {k} is {keys[k]}")
        dbs = sorted({d for d, _ in pts}, key=DATASETS.index)
        if len(dbs) < 2:
            out.append(dict(comparison=label, key=k, settings=len(pts), databases=len(dbs), considered=False))
            continue
        loo = {d: geomean(v for e, v in pts if e != d) for d in dbs}
        lo = min(loo, key=loo.get)
        hi = max(loo, key=loo.get)
        same = all(cls(v, r) == cls(full, r) for v in loo.values())
        changed = [d for d in dbs if cls(loo[d], r) != cls(full, r)]
        out.append(dict(comparison=label, key=k, settings=len(pts), databases=len(dbs), considered=True,
                        full=full, full_class=cls(full, r), loo_min=loo[lo], loo_min_left_out=lo,
                        loo_max=loo[hi], loo_max_left_out=hi, same_class=same,
                        changed_when_left_out=" ".join(changed)))
    return pd.DataFrame(out)


def keys_of(t, src="table_loo_summary.csv"):
    c = t[t["considered"]]
    same = int(c["same_class"].sum())
    rows = [("LOO_summary_rows_same_class", f"{same} of {len(c)}", src)]
    bad = c[~c["same_class"].astype(bool)]
    rows.append(("LOO_summary_rows_changed", "; ".join(bad["comparison"]) if len(bad) else "none", src))
    return rows


def load(out):
    return dict(points=pd.read_csv(os.path.join(out, POINTS)), tc=pd.read_csv(os.path.join(out, TC_POINTS)),
                all=pd.read_csv(os.path.join(out, ALL)))


# ---------------------------------------------------------------------- self-test
def self_test():
    r = 1.1
    ok = True

    def case(name, cond):
        nonlocal ok
        print(("PASS " if cond else "FAIL ") + name)
        ok &= bool(cond)

    def tables(points, tc=(), allrows=()):
        return dict(points=pd.DataFrame(points, columns=["family", "group", "ratio"]),
                    tc=pd.DataFrame(list(tc), columns=["family", "group", "ratio"]),
                    all=pd.DataFrame(list(allrows), columns=["scenario", "setting", "unit", "ratio"]))

    global ROWS
    saved = ROWS
    try:
        ROWS = [("row", "points", "F")]
        # two databases, both ratios faster: kept
        t = analyse(tables([("F", "SIGN", 1.3), ("F", "TAFENG", 1.5)]), {"summary_ratio_F_geomean": f"{geomean([1.3, 1.5]):.3f}"}, r)
        case("two databases, both faster: same class", bool(t.loc[0, "same_class"]) and t.loc[0, "considered"])
        # leaving out the strong database turns a win into a tie
        pts = [("F", "SIGN 0.1", 1.02), ("F", "SIGN 0.2", 1.03), ("F", "TAFENG", 2.0)]
        t = analyse(tables(pts), {"summary_ratio_F_geomean": f"{geomean([1.02, 1.03, 2.0]):.3f}"}, r)
        case("dropping the strong database changes the class", (not t.loc[0, "same_class"]) and t.loc[0, "changed_when_left_out"] == "TAFENG")
        case("min and max name the database left out", t.loc[0, "loo_min_left_out"] == "TAFENG" and t.loc[0, "loo_max_left_out"] == "SIGN")
        # one database: not considered
        t = analyse(tables([("F", "SIGN 0.1", 1.3), ("F", "SIGN 0.2", 1.4)]), {"summary_ratio_F_geomean": f"{geomean([1.3, 1.4]):.3f}"}, r)
        case("one database: not considered", not t.loc[0, "considered"])
        # the key disagrees with the points: stop
        try:
            analyse(tables([("F", "SIGN", 1.3), ("F", "TAFENG", 1.5)]), {"summary_ratio_F_geomean": "9.999"}, r)
            case("key mismatch stops", False)
        except Stop:
            case("key mismatch stops", True)
        # a group without a database name: stop
        try:
            analyse(tables([("F", "SC6", 1.3), ("F", "TAFENG", 1.5)]), {"summary_ratio_F_geomean": f"{geomean([1.3, 1.5]):.3f}"}, r)
            case("group without a database stops", False)
        except Stop:
            case("group without a database stops", True)
        # no key: stop
        try:
            analyse(tables([("F", "SIGN", 1.3)]), {}, r)
            case("missing key stops", False)
        except Stop:
            case("missing key stops", True)
        # band edges: exactly r is a tie, just above is faster
        case("ratio r is a tie", cls(r, r) == "tie" and cls(1 / r, r) == "tie" and cls(r * 1.0001, r) == "faster"
             and cls(1 / r / 1.0001, r) == "slower")
        # always-at-threshold units are read by scenario or setting, the unit's first word is the database
        ROWS = [("row", "all", "mixed")]
        allrows = [("SC6", "mixed", "SIGN", 1.2), ("SC6D", "mixed", "TAFENG", 0.95), ("SC2", "SC2", "SIGN", 5.0)]
        t = analyse(tables([], allrows=allrows), {"summary_ratio_mixed_all_threshold_geomean": f"{geomean([1.2, 0.95]):.3f}"}, r)
        case("setting rows read, other scenarios left out", t.loc[0, "settings"] == 2)
        ROWS = [("row", "all", "SC5")]
        allrows = [("SC5", "SC5", "C8T1S5I8N5K K=25_strat=EVEN", 1.0), ("SC5", "SC5", "SIGN K=25_strat=EVEN", 1.0)]
        t = analyse(tables([], allrows=allrows), {"summary_ratio_SC5_all_threshold_geomean": "1.000"}, r)
        case("unit with parameters gives its database", t.loc[0, "databases"] == 2)
        # keys: count and the names of changed rows
        ROWS = [("a", "points", "F"), ("b", "points", "G")]
        pts = [("F", "SIGN", 1.3), ("F", "TAFENG", 1.5), ("G", "SIGN 0.1", 1.02), ("G", "SIGN 0.2", 1.03), ("G", "TAFENG", 2.0)]
        kv = {"summary_ratio_F_geomean": f"{geomean([1.3, 1.5]):.3f}", "summary_ratio_G_geomean": f"{geomean([1.02, 1.03, 2.0]):.3f}"}
        k = dict((a, b) for a, b, _ in keys_of(analyse(tables(pts), kv, r)))
        case("keys count rows that keep their class", k["LOO_summary_rows_same_class"] == "1 of 2" and k["LOO_summary_rows_changed"] == "b")
    finally:
        ROWS = saved
    print("self-test:", "passed" if ok else "FAILED")
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        sys.exit(0 if self_test() else 1)
    import scenario_tables as st
    aa = st.aa_band()
    if aa is None:
        sys.exit("STOP: no A/A band")
    r = aa["r"]
    try:
        t = analyse(load(a.out), read_keys(a.out), r)
    except Stop as e:
        sys.exit(f"STOP, no keys: {e}")
    t.round(3).to_csv(os.path.join(a.out, "table_loo_summary.csv"), index=False, lineterminator="\n")
    rows = keys_of(t)
    with open(os.path.join(a.out, OWN_KEYS), "w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["key", "value", "source"])
        w.writerows(rows)
    print(f"band {r!r}; {int(t['considered'].sum())} rows over two or more databases of {len(t)} timed rows")
    for x in t.itertuples():
        if x.considered:
            print(f"  {x.comparison}: {x.full:.3f} ({x.full_class}); left out: min {x.loo_min:.3f} without {x.loo_min_left_out}, "
                  f"max {x.loo_max:.3f} without {x.loo_max_left_out}; {'same class' if x.same_class else 'CHANGES: ' + x.changed_when_left_out}")
        else:
            print(f"  {x.comparison}: not considered ({x.databases} database)")
    for k, v, _ in rows:
        print(f"{k} = {v}")


if __name__ == "__main__":
    main()
