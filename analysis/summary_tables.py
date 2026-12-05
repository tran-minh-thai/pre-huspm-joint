#!/usr/bin/env python3
"""Two summary tables of the paper, built from the numbers the other generators write.

    python3 analysis/summary_tables.py [--dir figures/campaign]
    python3 analysis/summary_tables.py --self-test

Run after make_figures.main_all(), scenario_tables.export_all() and analysis/long_streams.py, whose
outputs it reads from --dir:
    paper_numbers.csv, paper_numbers_long.csv   the keys (one value each, as printed)
    table_long_streams.csv                      per-operation latency of the long streams
    table_total_counter.csv                     the joint rule and the rule of PIHUP-MOD, one session

Writes into --dir:
    table_SC2_parts.tex   SC2, one row per database: the arms that change one part of the method at the
                          fixed lower threshold (rescan test, tracking, miner, discard floor) and the threshold
                          selection
    table_mixed_long.tex  the time of the method over that of each arm: the mixed scenarios (summed over
                          the seeds) and the long streams

Every cell that the text once printed as a key is read from that key, so the table and the key cannot
differ. The cells without a key of their own (the 99th percentile ratio, the
PIHUP-MOD column) are computed here and checked against the keys that summarise them (range, count).
A key that is missing stops the run: a cell is never left out silently.

Bold, in both tables, marks a ratio by which the configuration of its column is faster beyond the A/A tie
band (r of analysis/aa_band.py, unrounded): in table_mixed_long a ratio above r (the arm is faster; not the
p99 column), in table_SC2_parts a time ratio below 1/r (Rule, Tracking time, Miner, Selection; not the
tracked-set columns). A cell read from a key is printed rounded; its unrounded value lies within half a
unit of the last printed decimal, so it is classified when both ends of that interval fall on the same
side of the bound. A cell left undecided stops the run.
"""
import argparse
import csv
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import experiment_labels  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SC2_DBS = ["SIGN", "LEVIATHAN", "FIFA", "BIBLE", "KOSARAK", "C8T1S5I8N5K", "TAFENG", "DUNNHUMBY"]
MIXED_DBS = ["SIGN", "LEVIATHAN", "C8T1S5I8N5K", "TAFENG", "DUNNHUMBY"]
MIXED_SCS = [("SC6", "SC6"), ("SC6D", "SC6D"), ("SC6B", "SC6B")]
LONG_SCS = ["SC8", "SC8P", "SC9", "SC10", "SC10H"]
DASH = "--"
BOLD = []          # the cells set in bold, printed at the end of a run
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


def band():
    """r of the A/A tie band, unrounded (the classes of the text use the same value)."""
    import scenario_tables
    b = scenario_tables.aa_band()
    if b is None:
        sys.exit("no A/A tie band: the bold of the ratio tables cannot be set")
    return b["r"]


def side(printed, test):
    """test on the unrounded value of a printed number: True or False when both ends of its rounding
    interval agree, None when the printed value cannot decide."""
    dec = len(printed.split(".")[1]) if "." in printed else 0
    x, h = float(printed), 0.5 * 10 ** -dec
    lo, hi = test(x - h), test(x + h)
    return lo if lo == hi else None


def bold(text):
    return f"\\textbf{{{text}}}"


def rows_of(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def sc2_parts(keys, d, band_r=None):
    k = lambda name: keys[name] if name in keys else sys.exit(f"table_SC2_parts: key {name} missing")
    lines, problems = [], []
    for db in SC2_DBS:
        direct = f"SC2_floor_min_floor_over_max_floor_{db}_tracked_direct"
        cells = [first(k(f"SC2_isolation_rule_Joint-miner+TSU_over_fixed_floor_{db}")),
                 first(k(f"SC2_isolation_rule_Joint-miner+SWUmax_over_fixed_floor_{db}")),
                 first(k(f"SC2_isolation_tracking_tracked_over_fixed_floor_{db}")),
                 first(k(f"SC2_isolation_tracking_over_fixed_floor_{db}")),
                 first(k(f"SC2_isolation_miner_Pre-HUSPM-SWUmax_over_Joint-miner+SWUmax+PreHUSPM-tracking_{db}")),
                 # no increment of the stream takes the direct branch: the floor never acts
                 first(keys[direct]) if direct in keys else DASH,
                 first(keys[f"SC2_floor_plain_floor_over_max_floor_{db}_tracked_direct"]) if direct in keys else DASH,
                 first(k(f"SC2_FloorSelect_{db}_over_fixed_floor"))]
        # the time ratios (Rule TSU and SWUmax, Tracking time, Miner, Selection) below 1/r in bold
        for i, col in ((0, "Rule TSU"), (1, "Rule SWUmax"), (3, "Tracking time"), (4, "Miner"), (7, "Selection")):
            b = side(cells[i], lambda x: x < 1 / band_r)
            if b is None:
                sys.exit(f"table_SC2_parts: {db} {col} {cells[i]} is within rounding of the tie band 1/r = {1 / band_r:.6f}")
            if b:
                BOLD.append(f"table_SC2_parts: {db} {col} {cells[i]}")
                cells[i] = bold(cells[i])
        lines.append(f"{db} & " + " & ".join(cells) + " \\\\")
    tex = ["\\begin{table}[pos=htbp]\\centering",
           "\\caption{Single-change arms on the insertion streams}\\label{tab:sc2_parts}",
           "\\footnotesize",
           "\\setlength{\\tabcolsep}{2pt}",
           "\\begin{tabular*}{\\textwidth}{@{\\extracolsep\\fill}lrrrrrrrr@{}}\\toprule",
           " & \\multicolumn{2}{c}{Rule} & \\multicolumn{2}{c}{Tracking} & Miner & \\multicolumn{2}{c}{Floor} & "
           "Selection \\\\",
           "\\cmidrule(lr){2-3}\\cmidrule(lr){4-5}\\cmidrule(lr){6-6}\\cmidrule(lr){7-8}\\cmidrule(l){9-9}",
           "Database & TSU & SWUmax & Tracked & Time & Time & min & $L_{\\mathrm{ref}}$ & Time \\\\\\midrule"]
    tex += lines + ["\\bottomrule\\end{tabular*}",
                    "\\par\\smallskip Ratios over the fixed lower threshold, except Miner (over the same test and "
                    "tracking on the proposed miner). Floor: tracked patterns on increments taken directly.",
                    "\\end{table}", ""]
    return "\n".join(tex), problems


MIXED_COLUMNS = ["Remine", "Remine-UUT", "Remine-UUT-R", "Fixed", "w=5", "PIHUP-MOD", "p99"]


def mark_faster_arm(cells, row, r, unrounded=None):
    """Bold the ratios above r (the arm of the column faster beyond the tie band), every column but p99.
    unrounded: column -> the unrounded value of a cell computed here."""
    for i, col in enumerate(MIXED_COLUMNS[:-1]):
        if cells[i] == DASH:
            continue
        b = (unrounded[i] > r) if unrounded and i in unrounded else side(cells[i], lambda x: x > r)
        if b is None:
            sys.exit(f"table_mixed_long: {row} {col} {cells[i]} is within rounding of the tie band r = {r:.6f}")
        if b:
            BOLD.append(f"table_mixed_long: {row} {col} {cells[i]}")
            cells[i] = bold(cells[i])


def proposed_time(time, cells, row):
    """The proposal's time of a row, in bold when no arm of Remine to w=5 is faster beyond the tie band."""
    if any(c.startswith("\\textbf") for c in cells[:5]):
        return time
    BOLD.append(f"table_mixed_long: {row} Pre-HUSPM-Joint (s) {time}")
    return bold(time)


def mixed_long(keys, d, band_r=None):
    k = lambda name: keys[name] if name in keys else sys.exit(f"table_mixed_long: key {name} missing")
    problems = []
    two = lambda a, b: f"\\begin{{tabular}}[b]{{@{{}}r@{{}}}}{a}\\\\{b}\\end{{tabular}}"
    shown = []

    def setting(sc):
        """The name of a setting on the first row of its rows only."""
        name = experiment_labels.short(sc)
        if shown and shown[-1] == name:
            return ""
        shown.append(name)
        return name
    tc = {(r["scenario"], r["dataset"]): r for r in rows_of(os.path.join(d, "table_total_counter.csv"))}
    pihup = {}
    head = ["\\begin{table}[pos=htbp]\\centering",
            "\\caption{Runtime and time ratios on the mixed streams}\\label{tab:mixed}",
            "\\footnotesize",
            "\\setlength{\\tabcolsep}{3pt}",
            "\\begin{tabular*}{\\textwidth}{@{\\extracolsep\\fill}llrrrrrrrr@{}}\\toprule",
            f"Setting & Database & {two('Pre-HUSPM-', 'Joint (s)')} & Remine & {two('Remine-', 'UUT')} & "
            f"{two('Remine-', 'UUT-R')} & Fixed & $w=5$ & {two('PIHUP-', 'MOD')} & p99 \\\\\\midrule",
            "\\multicolumn{10}{@{}l}{\\textit{Short streams (20 operations, 5 seeds)}} \\\\"]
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
            mark_faster_arm(cells, f"{experiment_labels.short(sc)} {db}", band_r, unrounded={5: pihup[(sc, db)]})
            t = proposed_time(k(f"{sc}_{db}_stream_proposal_s_total"), cells, f"{experiment_labels.short(sc)} {db}")
            body.append(f"{setting(sc)} & {db} & {t} & " + " & ".join(cells) + " \\\\")
    body.append("\\midrule")
    body.append("\\multicolumn{10}{@{}l}{\\textit{Long streams (500 operations, 3 seeds)}} \\\\")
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
            mark_faster_arm(cells, f"{experiment_labels.short(sc)} {db}", band_r)
            t = proposed_time(k(base + "Method_stream_s_total"), cells, f"{experiment_labels.short(sc)} {db}")
            body.append(f"{setting(sc)} & {db} & {t} & " + " & ".join(cells) + " \\\\")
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
                         "\\par\\smallskip\\raggedright Pre-HUSPM-Joint: runtime summed over the seeds; Remine to $w=5$: "
                         "its time over that of the arm, with Fixed the fixed lower threshold and $w=5$ the window rule; "
                         "PIHUP-MOD: the joint rule over the rule of PIHUP-MOD at the fixed lower threshold; "
                         "p99: 99th percentile operation time over that of Remine-UUT-R.",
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
    r = 1.0982956925158671
    above, below = (lambda x: x > r), (lambda x: x < 1 / r)
    cases = [("1.099", above, True), ("1.097", above, False), ("1.098", above, None), ("0.910", below, True),
             ("0.911", below, None), ("0.912", below, False), ("0.90", below, True), ("0.91", below, None)]
    sides = all(side(p, t) is want for p, t, want in cases)
    print(f"self-test: first() {'ok' if ok else 'WRONG'}; a missing key {'stops the run' if stopped else 'DOES NOT stop'}; "
          f"rounding sides {'ok' if sides else 'WRONG'} ({len(cases)} cases)")
    return 0 if ok and stopped and sides else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=os.path.join(ROOT, "figures", "campaign"))
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        sys.exit(self_test())
    keys = read_keys(a.dir)
    r = band()
    problems = []
    for name, build in (("table_SC2_parts.tex", sc2_parts), ("table_mixed_long.tex", mixed_long)):
        tex, p = build(keys, a.dir, r)
        problems += p
        with open(os.path.join(a.dir, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(tex)
        print(f"[saved] {name}")
    if problems:
        print("disagreements with the keys:\n  " + "\n  ".join(problems))
        sys.exit(1)
    print(f"bold (tie band r = {r:.6f}, 1/r = {1 / r:.6f}): {len(BOLD)} cells")
    for x in BOLD:
        print("  " + x)
    print("every computed cell agrees with the keys that summarise it")


if __name__ == "__main__":
    main()
