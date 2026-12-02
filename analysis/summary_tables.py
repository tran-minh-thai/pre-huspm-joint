#!/usr/bin/env python3
"""Two summary tables of the paper, built from the numbers the other generators write.

    python3 analysis/summary_tables.py [--dir figures/campaign]
    python3 analysis/summary_tables.py --self-test

Run after make_figures.main_all(), scenario_tables.export_all() and analysis/long_streams.py, whose
outputs it reads from --dir:
    paper_numbers.csv, paper_numbers_long.csv   the keys (one value each, as printed)
    table_SC7_static.csv                        explored nodes of one mine (explored_bound), with and without IPS
    table_long_streams.csv                      per-operation latency of the long streams
    table_total_counter.csv                     the joint rule and the rule of PIHUP-MOD, one session

Writes into --dir:
    table_SC2_parts.tex   SC2, one row per database: the arms that change one part of the method at the
                          fixed lower threshold (rescan test, tracking, miner, discard floor), the threshold
                          selection, and the miner without IPS on one mine of the whole database
    table_mixed_long.tex  the time of the method over that of each arm: the mixed scenarios (summed over
                          the seeds) and the long streams

Every cell that the text once printed as a key is read from that key, so the table and the key cannot
differ. The cells without a key of their own (explored nodes without IPS, the 99th percentile ratio, the
PIHUP-MOD column) are computed here and checked against the keys that summarise them (range, count).
A key that is missing stops the run: a cell is never left out silently.
"""
import argparse
import csv
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SC2_DBS = ["SIGN", "LEVIATHAN", "FIFA", "BIBLE", "KOSARAK", "C8T1S5I8N5K", "TAFENG", "DUNNHUMBY"]
MIXED_DBS = ["SIGN", "LEVIATHAN", "C8T1S5I8N5K", "TAFENG", "DUNNHUMBY"]
MIXED_SCS = [("SC6", "SC6"), ("SC6D", "SC6-D"), ("SC6B", "SC6-B")]
LONG_SCS = ["SC8", "SC8P", "SC9", "SC10", "SC10H"]
DASH = "--"
NUM = re.compile(r"-?\d+(?:\.\d+)?")


def read_keys(d):
    keys = {}
    for name in ("paper_numbers.csv", "paper_numbers_long.csv"):
        with open(os.path.join(d, name), encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["key"] in keys and keys[r["key"]] != r["value"]:
                    sys.exit(f"key {r['key']} differs between key files")
                keys[r["key"]] = r["value"]
    return keys


def first(value):
    """The first number of a key's value ("0.44 (separated, faster)" -> "0.44")."""
    m = NUM.search(value)
    if not m:
        sys.exit(f"no number in '{value}'")
    return m.group(0)


def rows_of(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def sc2_parts(keys, d):
    k = lambda name: keys[name] if name in keys else sys.exit(f"table_SC2_parts: key {name} missing")
    static = {(r["dataset"], r["variant"]): r for r in rows_of(os.path.join(d, "table_SC7_static.csv"))}
    nodes = {}
    lines, problems = [], []
    for db in SC2_DBS:
        full, noips = static.get((db, "Full")), static.get((db, "-IPS"))
        if full is None or noips is None:
            sys.exit(f"table_SC2_parts: SC7 has no Full or -IPS row for {db}; the No IPS columns need all eight")
        nodes[db] = float(noips["explored_bound"]) / float(full["explored_bound"])   # the one node convention of the paper
        direct = f"SC2_floor_min_floor_over_max_floor_{db}_tracked_direct"
        cells = [first(k(f"SC2_isolation_rule_Joint-miner+TSU_over_fixed_floor_{db}")),
                 first(k(f"SC2_isolation_rule_Joint-miner+SWUmax_over_fixed_floor_{db}")),
                 first(k(f"SC2_isolation_tracking_tracked_over_fixed_floor_{db}")),
                 first(k(f"SC2_isolation_tracking_over_fixed_floor_{db}")),
                 first(k(f"SC2_isolation_miner_Pre-HUSPM-SWUmax_over_Joint-miner+SWUmax+PreHUSPM-tracking_{db}")),
                 # no increment of the stream takes the direct branch: the floor never acts
                 first(keys[direct]) if direct in keys else DASH,
                 first(keys[f"SC2_floor_plain_floor_over_max_floor_{db}_tracked_direct"]) if direct in keys else DASH,
                 first(k(f"SC2_FloorSelect_{db}_over_fixed_floor")),
                 f"{nodes[db]:.2f}",
                 first(k(f"SC7_IPS_over_full_{db}"))]
        lines.append(f"{db} & " + " & ".join(cells) + " \\\\")
    # the explored-node ratios have only their range as keys
    lo, hi = min(nodes, key=nodes.get), max(nodes, key=nodes.get)
    for name, db in (("SC7_no_IPS_explored_over_full_min", lo), ("SC7_no_IPS_explored_over_full_max", hi)):
        if k(name) != f"{nodes[db]:.2f} ({db})":
            problems.append(f"{name} is '{k(name)}', the table gives {nodes[db]:.2f} ({db})")
    tex = ["\\begin{table}[pos=htbp]\\centering",
           "\\caption{Single-change arms on SC2 and the miner without IPS}\\label{tab:sc2_parts}",
           "\\footnotesize",
           "\\setlength{\\tabcolsep}{2pt}",
           "\\begin{tabular*}{\\textwidth}{@{\\extracolsep\\fill}lrrrrrrrrrr@{}}\\toprule",
           " & \\multicolumn{2}{c}{Rule} & \\multicolumn{2}{c}{Tracking} & Miner & \\multicolumn{2}{c}{Floor} & "
           "Selection & \\multicolumn{2}{c@{}}{No IPS} \\\\",
           "\\cmidrule(lr){2-3}\\cmidrule(lr){4-5}\\cmidrule(lr){6-6}\\cmidrule(lr){7-8}\\cmidrule(lr){9-9}\\cmidrule(l){10-11}",
           "Database & TSU & SWUmax & Tracked & Time & Time & min & $L_{\\mathrm{ref}}$ & Time & Nodes & Time \\\\\\midrule"]
    tex += lines + ["\\bottomrule\\end{tabular*}",
                    "\\par\\smallskip Ratios over the fixed lower threshold, except Miner (over the same test and "
                    "tracking on the proposed miner) and No IPS (over the miner with IPS, one mine of the whole "
                    "database). Floor: tracked patterns on increments taken directly.",
                    "\\end{table}", ""]
    return "\n".join(tex), problems


def mixed_long(keys, d):
    k = lambda name: keys[name] if name in keys else sys.exit(f"table_mixed_long: key {name} missing")
    problems = []
    tc = {(r["scenario"], r["dataset"]): r for r in rows_of(os.path.join(d, "table_total_counter.csv"))}
    pihup = {}
    head = ["\\begin{table}[pos=htbp]\\centering",
            "\\caption{Time ratios in the mixed scenarios and on the long streams}\\label{tab:mixed}",
            "\\footnotesize",
            "\\setlength{\\tabcolsep}{3pt}",
            "\\begin{tabular*}{\\textwidth}{@{\\extracolsep\\fill}llrrrrrrr@{}}\\toprule",
            "Stream & Database & Remine & Remine-UUT & Remine-UUT-R & Fixed & $w=5$ & PIHUP-MOD & p99 \\\\\\midrule",
            "\\multicolumn{9}{@{}l}{\\textit{Mixed scenarios, summed over five seeds}} \\\\"]
    body = []
    for sc, label in MIXED_SCS:
        for db in MIXED_DBS:
            arm = lambda a: f"{sc}_{db}_stream_pooled_proposal_over_{a}"
            w5 = arm("window5")
            r = tc.get((sc, db))
            if r is None or not r["time_total_s"]:
                sys.exit(f"table_mixed_long: no PIHUP-MOD time for {sc} {db}")
            # the joint rule over the rule of PIHUP-MOD, both at the fixed lower threshold in one session
            pihup[(sc, db)] = float(r["time_fixed_s"]) / float(r["time_total_s"])
            cells = [first(k(arm("Remine"))), first(k(arm("Remine-UUT"))), first(k(arm("Remine-UUT-reuse"))),
                     first(k(arm("FixedFloor"))), first(keys[w5]) if w5 in keys else DASH,
                     f"{pihup[(sc, db)]:.3f}", DASH]
            body.append(f"{label} & {db} & " + " & ".join(cells) + " \\\\")
    body.append("\\midrule")
    body.append("\\multicolumn{9}{@{}l}{\\textit{Long streams, summed over three seeds}} \\\\")
    lat = {}
    for r in rows_of(os.path.join(d, "table_long_streams.csv")):
        if r["arm"] in ("Pre-HUSPM-Joint", "Remine-own-UUT-reuse") and r["latency_ms_p99"]:
            lat[(r["scenario"], r["dataset"], r["arm"])] = float(r["latency_ms_p99"])
    p99 = {}
    for sc in LONG_SCS:
        for db in MIXED_DBS:
            base = f"LONG_{sc}_{db}_"
            if base + "FixedFloor_method_over_arm_pooled" not in keys:
                continue                                    # no such stream (SC10H of SIGN)
            m, rr = lat.get((sc, db, "Pre-HUSPM-Joint")), lat.get((sc, db, "Remine-own-UUT-reuse"))
            if m is None or rr is None:
                sys.exit(f"table_mixed_long: no 99th percentile latency for {sc} {db}")
            p99[(sc, db)] = m / rr
            cells = [first(k(base + "Remine_method_over_arm_pooled")), first(k(base + "RemineUUT_method_over_arm_pooled")),
                     first(k(base + "Remine-UUT-reuse_method_over_arm_pooled")),
                     first(k(base + "FixedFloor_method_over_arm_pooled")), first(k(base + "Window5_method_over_arm_pooled")),
                     DASH, f"{p99[(sc, db)]:.3f}"]
            body.append(f"{sc} & {db} & " + " & ".join(cells) + " \\\\")
    if len(p99) != 24:
        problems.append(f"{len(p99)} long streams, not 24")
    # the cells without a key of their own, against the keys that summarise them
    below = sum(1 for v in p99.values() if v < 1)
    if k("latency_long_p99_below_RemineUUTR") != f"{below} of {len(p99)}":
        problems.append(f"latency_long_p99_below_RemineUUTR is '{k('latency_long_p99_below_RemineUUTR')}', "
                        f"the table gives {below} of {len(p99)}")
    hi = max(1 / v for v in pihup.values())
    if first(k("mixed_PIHUPMOD_time_over_joint_range").split(" to ")[1]) != f"{hi:.3f}":
        problems.append(f"mixed_PIHUPMOD_time_over_joint_range is '{k('mixed_PIHUPMOD_time_over_joint_range')}', "
                        f"the table gives at most {hi:.3f}")
    tex = head + body + ["\\bottomrule\\end{tabular*}",
                         "\\par\\smallskip Time of the proposed method over that of the arm; a value above 1.098 is "
                         "slower, below 0.911 faster. PIHUP-MOD: the joint rule over the rule of PIHUP-MOD, both at "
                         "the fixed lower threshold. p99: 99th percentile operation time over that of Remine-UUT-R.",
                         "\\end{table}", ""]
    return "\n".join(tex), problems


def self_test():
    """first() reads the leading number; a missing key stops the run (checked on an empty key set)."""
    ok = first("0.44 (separated, faster)") == "0.44" and first("1801.39") == "1801.39" and first("-0.09 to 0.18") == "-0.09"
    try:
        sc2_parts({}, os.path.join(ROOT, "figures", "campaign"))
        stopped = False
    except SystemExit as e:
        stopped = "missing" in str(e)
    print(f"self-test: first() {'ok' if ok else 'WRONG'}; a missing key {'stops the run' if stopped else 'DOES NOT stop'}")
    return 0 if ok and stopped else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(ROOT, "figures", "campaign"))
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        sys.exit(self_test())
    keys = read_keys(a.dir)
    problems = []
    for name, build in (("table_SC2_parts.tex", sc2_parts), ("table_mixed_long.tex", mixed_long)):
        tex, p = build(keys, a.dir)
        problems += p
        with open(os.path.join(a.dir, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(tex)
        print(f"[saved] {name}")
    if problems:
        print("disagreements with the keys:\n  " + "\n  ".join(problems))
        sys.exit(1)
    print("every computed cell agrees with the keys that summarise it")


if __name__ == "__main__":
    main()
