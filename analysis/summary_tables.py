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
    table_SC2_rule.tex    SC2, one table in two parts: (a) the rescan rule, the table that
                          scenario_tables.py writes as table_SC2_rule_a.tex, taken over unchanged; (b) one row
                          per database, in the order of (a): the arms that change one part of the method at
                          the fixed lower threshold (rescan test, tracking, miner, discard floor) and the
                          threshold selection
    table_mixed_short.tex the runtime of the method and its time over that of each arm on the short mixed
                          streams (summed over the seeds; label tab:mixed)
    table_mixed_long.tex  the same on the long streams (label tab:mixed_long)

Every cell that the text once printed as a key is read from that key, so the table and the key cannot
differ. The cells without a key of their own (the 99th percentile ratio, the
PIHUP-MOD column) are computed here and checked against the keys that summarise them (range, count).
A key that is missing stops the run: a cell is never left out silently.

Bold, in both tables, marks a ratio by which the configuration of its column is faster beyond the A/A tie
band (r of analysis/aa_band.py, unrounded): in table_mixed_short and table_mixed_long a ratio above r (the arm is faster; not the
p99 column), in part (b) of table_SC2_rule a time ratio below 1/r (Rule, Tracking time, Miner, Selection; not the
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


def sc2_parts(keys, d, band_r=None, order=SC2_DBS):
    """Part (b) of table_SC2_rule: the tabular, its rows in the given order of databases."""
    k = lambda name: keys[name] if name in keys else sys.exit(f"table_SC2_rule (b): key {name} missing")
    lines, problems = [], []
    for db in order:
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
                sys.exit(f"table_SC2_rule (b): {db} {col} {cells[i]} is within rounding of the tie band 1/r = {1 / band_r:.6f}")
            if b:
                BOLD.append(f"table_SC2_rule (b): {db} {col} {cells[i]}")
                cells[i] = bold(cells[i])
        lines.append(f"{db} & " + " & ".join(cells) + " \\\\")
    tex = ["\\begin{tabular*}{\\textwidth}{@{\\extracolsep\\fill}lrrrrrrrr@{}}\\toprule",
           " & \\multicolumn{2}{c}{Rule time} & \\multicolumn{2}{c}{Tracking} & Miner & \\multicolumn{2}{c}{Floor} & "
           "Selection \\\\",
           "\\cmidrule(lr){2-3}\\cmidrule(lr){4-5}\\cmidrule(lr){6-6}\\cmidrule(lr){7-8}\\cmidrule(l){9-9}",
           "Database & TSU & SWUmax & Tracked & Time & Time & min & $L_{\\mathrm{ref}}$ & Time \\\\\\midrule"]
    tex += lines + ["\\bottomrule\\end{tabular*}"]
    return tex, problems


RULE_A = "table_SC2_rule_a.tex"
NOTE_A = ("Gain: Eq.~\\eqref{eq:gain} at the median $\\alpha$; "
          "Selection: rescans of the threshold selection, in parentheses those at the threshold.")
NOTE_B = ("Ratios over the fixed lower threshold; Miner: Pre-HUSPM miner over the same rule and tracking on the proposed "
          "miner; Floor: tracked patterns on increments taken directly.")


def sc2_rule(keys, d, band_r=None):
    """table_SC2_rule: part (a), the rescan-rule table of scenario_tables.py (RULE_A), and part (b), the
    single-change arms, stacked in one table with one note. Part (a) is taken over byte for byte from its
    tabcolsep line to its \\end{tabular*}; its databases fix the order of the rows of part (b)."""
    path = os.path.join(d, RULE_A)
    if not os.path.exists(path):
        sys.exit(f"table_SC2_rule: {path} missing (run scenario_tables.export_all() first)")
    src = open(path, encoding="utf-8").read().split("\n")
    try:
        a = next(i for i, x in enumerate(src) if x.startswith("\\setlength{\\tabcolsep}"))
        b = next(i for i, x in enumerate(src) if x.startswith("\\bottomrule\\end{tabular*}"))
        note = next(x for x in src if x.startswith("\\par\\smallskip "))
    except StopIteration:
        sys.exit(f"table_SC2_rule: {path} lacks its tabcolsep line, its \\end{{tabular*}} or its note")
    if note != "\\par\\smallskip " + NOTE_A:
        sys.exit(f"table_SC2_rule: the note of {path} is not the note of part (a) this table prints:\n  {note}")
    part_a = src[a:b + 1]
    order = [x.split(" & ")[0] for x in part_a if x.endswith(" \\\\") and x.split(" & ")[0] in SC2_DBS]
    if sorted(order) != sorted(SC2_DBS):
        sys.exit(f"table_SC2_rule: part (a) holds the databases {order}, expected {SC2_DBS}")
    part_b, problems = sc2_parts(keys, d, band_r, order)
    tex = (["\\begin{table}[htbp]\\centering",
            "\\caption{Rescan rule and single-change variants, insertion streams}\\label{tab:sc2_rule}",
            # both parts at the table size of every other table of the paper
            "{"] + panel_label(part_a, "(a) Rescan rule") + ["}",
            "\\par\\medskip",
            "{",
            "\\setlength{\\tabcolsep}{2pt}"] + panel_label(part_b, "(b) Single-change variants") + ["}",
            "\\par\\smallskip\\raggedright (a) " + NOTE_A + " (b) " + NOTE_B,
            "\\end{table}", ""])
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


SHORT_NOTE = ("Pre-HUSPM-Joint: total over the five seeds. Remine to $w=5$: time of Pre-HUSPM-Joint over that of "
              "the variant (Fixed: fixed lower threshold; $w=5$: window rule). PIHUP-MOD: joint rule over PIHUP-MOD "
              "rule, both at the fixed lower threshold. --: not run on TAFENG and DUNNHUMBY.")
LONG_NOTE = ("Pre-HUSPM-Joint: total over the three seeds. Remine to $w=5$: as in Table~\\ref{tab:mixed}. "
             "p99: 99th-percentile operation time over that of Remine-UUT-R.")


def mixed_tables(keys, d, band_r=None):
    """table_mixed_short (label tab:mixed, the short mixed streams) and table_mixed_long (label
    tab:mixed_long, the long streams). Each drops the column that is empty in it: p99 in the short table,
    PIHUP-MOD in the long one until table_total_counter_long.csv exists, which adds it. The cells are classified before the column is dropped, so bold follows the
    same rule as in the single table they replace."""
    k = lambda name: keys[name] if name in keys else sys.exit(f"table_mixed: key {name} missing")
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
    def head(caption, label, last):
        cols = "r" * (7 + last.count("&"))
        return ["\\begin{table}[htbp]\\centering",
                f"\\caption{{{caption}}}\\label{{{label}}}",
                # 1.5 pt: at 3 pt the long-stream table is 27 pt wider than the 372 pt text of sn-jnl (measured)
                "\\setlength{\\tabcolsep}{1.5pt}",
                f"\\begin{{tabular*}}{{\\textwidth}}{{@{{\\extracolsep\\fill}}ll{cols}@{{}}}}\\toprule",
                f"Setting & Database & {two('Pre-HUSPM-', 'Joint (s)')} & Remine & {two('Remine-', 'UUT')} & "
                f"{two('Remine-', 'UUT-R')} & Fixed & $w=5$ & {last} \\\\\\midrule"]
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
            if cells[6] != DASH:
                sys.exit(f"table_mixed_short: {sc} {db} has a p99 cell {cells[6]}")
            body.append(f"{setting(sc)} & {db} & {t} & " + " & ".join(cells[:6]) + " \\\\")
    long_body = []
    shown.clear()
    lat = {}
    for r in rows_of(os.path.join(d, "table_long_streams.csv")):
        if r["arm"] in ("Pre-HUSPM-Joint", "Remine-own-UUT-reuse") and r["latency_ms_p99"]:
            lat[(r["scenario"], r["dataset"], r["arm"])] = float(r["latency_ms_p99"])
    p99 = {}
    # the PIHUP-MOD column of the long streams: the joint rule over the rule of PIHUP-MOD, both at the fixed
    # lower threshold in one session (scenario_tables.long_total_counter_keys); absent until that tree is measured
    tcl_path = os.path.join(d, "table_total_counter_long.csv")
    tcl = {(r["scenario"], r["dataset"]): float(r["time_fixed_s"]) / float(r["time_total_s"])
           for r in rows_of(tcl_path)} if os.path.exists(tcl_path) else None
    for sc in LONG_SCS:
        for db in MIXED_DBS:
            base = f"LONG_{sc}_{db}_"
            if base + "FixedFloor_method_over_arm_pooled" not in keys:
                continue                                    # no such stream (SC10H of SIGN)
            m, rr = lat.get((sc, db, "Pre-HUSPM-Joint")), lat.get((sc, db, "Remine-own-UUT-reuse"))
            if m is None or rr is None:
                sys.exit(f"table_mixed_long: no 99th percentile latency for {sc} {db}")
            p99[(sc, db)] = m / rr
            if tcl is not None and (sc, db) not in tcl:
                sys.exit(f"table_mixed_long: {tcl_path} has no row for {sc} {db}")
            pm = tcl[(sc, db)] if tcl is not None else None
            cells = [first(k(base + "Remine_method_over_arm_pooled")), first(k(base + "RemineUUT_method_over_arm_pooled")),
                     first(k(base + "Remine-UUT-reuse_method_over_arm_pooled")),
                     first(k(base + "FixedFloor_method_over_arm_pooled")), first(k(base + "Window5_method_over_arm_pooled")),
                     DASH if pm is None else f"{pm:.3f}", f"{p99[(sc, db)]:.3f}"]
            mark_faster_arm(cells, f"{experiment_labels.short(sc)} {db}", band_r,
                            unrounded=None if pm is None else {5: pm})
            t = proposed_time(k(base + "Method_stream_s_total"), cells, f"{experiment_labels.short(sc)} {db}")
            shown_cells = cells if pm is not None else cells[:5] + cells[6:]
            long_body.append(f"{setting(sc)} & {db} & {t} & " + " & ".join(shown_cells) + " \\\\")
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
    tail = lambda note: ["\\bottomrule\\end{tabular*}", "\\par\\smallskip\\raggedright " + note, "\\end{table}", ""]
    short = head("Runtime and time ratios, short mixed streams", "tab:mixed", two("PIHUP-", "MOD")) + body \
        + tail(SHORT_NOTE)
    if tcl is not None and len(tcl) != len(p99):
        problems.append(f"{tcl_path}: {len(tcl)} streams, the table {len(p99)}")
    if tcl is not None:
        hi_l = max(1 / v for v in tcl.values())
        if first(k("LONG_PIHUPMOD_time_over_joint_range").split(" to ")[1]) != f"{hi_l:.3f}":
            problems.append(f"LONG_PIHUPMOD_time_over_joint_range is '{k('LONG_PIHUPMOD_time_over_joint_range')}', "
                            f"the table gives at most {hi_l:.3f}")
    long = head("Runtime and time ratios, long mixed streams", "tab:mixed_long",
                "p99" if tcl is None else two("PIHUP-", "MOD") + " & p99") + long_body \
        + tail(LONG_NOTE if tcl is None else LONG_NOTE + " PIHUP-MOD: as in Table~\\ref{tab:mixed}.")
    return {"table_mixed_short.tex": "\n".join(short), "table_mixed_long.tex": "\n".join(long)}, problems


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
    stale = os.path.join(a.dir, "table_SC2_parts.tex")      # merged into table_SC2_rule.tex as its part (b)
    if os.path.exists(stale):
        os.remove(stale)
        print("[removed] table_SC2_parts.tex: now part (b) of table_SC2_rule.tex")
    tex, p = sc2_rule(keys, a.dir, r)
    out = {"table_SC2_rule.tex": tex}
    problems += p
    tables, p = mixed_tables(keys, a.dir, r)
    out.update(tables)
    problems += p
    for name, tex in out.items():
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
