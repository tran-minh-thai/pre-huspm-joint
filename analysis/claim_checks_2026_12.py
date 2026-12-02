#!/usr/bin/env python3
"""Recompute, from the stored records, the quantified sentences of the manuscript that no table
cell states, and the value ranges of the databases.

    python3 analysis/claim_checks_2026_12.py [--self-test]

Each check prints its verdict (HOLDS or FAILS) with the numbers it compared and the number of
comparisons made. A check that compared nothing prints FAILS: zero comparisons verify nothing.
Exit code 1 when any check fails. --self-test feeds each check a copy of its input with one
value changed so that the sentence becomes false, and exits 1 unless every check catches it.
"""
import collections
import copy
import csv
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
FIG = ROOT / "figures" / "campaign"
DATA = ROOT / "datasets"
sys.path.insert(0, str(ROOT / "analysis"))
TIE_LOW, TIE_HIGH = 0.911, 1.098       # A/A tie band (results-invariant/aa-band)


def rows(name):
    with open(FIG / name, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def keys():
    out = {}
    for f in sorted(FIG.glob("paper_numbers*.csv")):
        with open(f, encoding="utf-8") as fh:
            for r in csv.reader(fh):
                if len(r) >= 2:
                    out[r[0]] = r[1]
    return out


def verdict(name, ok, n, detail):
    ok = bool(ok) and n > 0
    print(f"[{'HOLDS' if ok else 'FAILS'}] {name}  ({n} comparisons)")
    for line in detail:
        print(f"      {line}")
    return ok


# ---- inputs ------------------------------------------------------------------------------------

def load_inputs():
    import make_figures as mf
    sc1 = mf.load_scenario("SC1", replicates=True, finished_only=False)
    sc1 = sc1[sc1["dataset"] == "DUNNHUMBY"].copy()
    sc1["su"] = sc1["op_type"].str.extract(r"su=([0-9.]+)")[0]
    sc1 = [dict(su=r.su, arm=r.arm, finished=bool(r.finished), status=r.status, ms=float(r.runtime_ms))
           for r in sc1.itertuples()]
    root = {}
    with open(ROOT / "results" / "invariant-root-items" / "root_items.csv", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["ips"] == "once":
                root[(r["scenario"], r["dataset"], round(float(r["su"]), 6), r["arm"])] = int(r["root_stopped"])
    iub = []
    for sc in ("SC1", "SC3"):
        df = mf.load_scenario(sc, replicates=True, finished_only=True)
        df = df[df["arm"].isin(["Pre-HUSPM-Joint", "Joint-miner@UUT"])].copy()
        df["su"] = df["op_type"].str.extract(r"su=([0-9.]+)")[0].astype(float).round(6)
        iub += [((sc, r.dataset, r.su, r.arm), int(r.pruned_iub)) for r in df.itertuples()
                if (sc, r.dataset, r.su, r.arm) in root]
    return dict(sc1=sc1, k=keys(), root=root, iub=iub, sc2rep=rows("table_SC2_replicates.csv"),
                sc2iso=rows("table_SC2_rule_isolation.csv"),
                by_op={"SC6": rows("table_SC6_by_op.csv"), "SC6D": rows("table_SC6D_by_op.csv"),
                       "SC6B": rows("table_SC6B_by_op.csv")},
                long=rows("table_long_streams.csv"), sc4=rows("table_SC4_cells.csv"),
                win=rows("table_SC2_window.csv"), absorb=rows("table_floor_absorption.csv"))


def listed(k, key):
    """'SC6 TAFENG 1.372; SC6D ...' -> {'SC6 TAFENG': 1.372, ...}"""
    v = k.get(key, "")
    return {x.rsplit(" ", 1)[0]: float(x.rsplit(" ", 1)[1]) for x in v.split("; ") if x}


# ---- the twelve sentences -----------------------------------------------------------------------

def c1(I):
    P, det, n, ok = "Pre-HUSPM-Joint", [], 0, True
    sus = sorted({r["su"] for r in I["sc1"]})
    lowest = sus[0]
    for su in sus:
        prop = [r["ms"] for r in I["sc1"] if r["su"] == su and r["arm"] == P and r["finished"]]
        for arm in sorted({r["arm"] for r in I["sc1"]} - {P, "Joint-miner@UUT"}):
            g = [r for r in I["sc1"] if r["su"] == su and r["arm"] == arm]
            fin = [r["ms"] for r in g if r["finished"]]
            if fin:
                n += 1
                good = max(prop) < min(fin)
                ok &= good
                if not good:
                    det.append(f"su={su} {arm}: slowest proposed run {max(prop)} ms >= fastest {min(fin)} ms")
            elif su != lowest:
                ok = False
                det.append(f"su={su} {arm}: no finished run above the lowest threshold")
    st = {r["arm"]: r["status"] for r in I["sc1"] if r["su"] == lowest}
    want = {"USpan": "OT", "IncUSP-Miner+": "OOM", "Pre-HUSPM": "OOM"}
    for a, s in want.items():
        n += 1
        ok &= st.get(a) == s
    det.append(f"lowest threshold {lowest}: " + ", ".join(f"{a} {st.get(a)}" for a in want))
    det.append(f"thresholds {', '.join(sus)}; every proposed run faster than every finished run of each baseline")
    return verdict("1 SC1 DUNNHUMBY: faster at all four thresholds, every run", ok, n, det)


def c2(I):
    t = {r["algorithm"]: float(r["time_s"]) for r in I["sc2iso"] if r["dataset"] == "DUNNHUMBY"}
    a, b = t["Pre-HUSPM-SWUmax"], t["Joint-miner+SWUmax+PreHUSPM-tracking"]
    others = [float(v) for k, v in I["k"].items()
              if k.startswith("SC2_isolation_miner_Pre-HUSPM-SWUmax_over_") and not k.endswith("DUNNHUMBY")]
    r = a / b
    return verdict("2 SC2: Pre-HUSPM-SWUmax several times the same test on the proposed miner, DUNNHUMBY",
                   r >= 2 and r > max(others), 1,
                   [f"{a} s / {b} s = {r:.2f}; the other seven at most {max(others):.2f}"])


def c3(I):
    det, ok, n = [], True, 0
    get = {(r["dataset"], r["algorithm"]): r for r in I["sc2rep"]}
    for d in ("SIGN", "FIFA", "TAFENG"):
        s, f = get[(d, "Pre-HUSPM-Joint")], get[(d, "Pre-HUSPM-Joint-fixed-threshold")]
        n += 1
        good = float(s["total_s_min"]) > float(f["total_s_max"])
        ok &= good
        det.append(f"{d}: fastest selection run {s['total_s_min']} s vs slowest fixed run {f['total_s_max']} s")
    return verdict("3 SC2: on SIGN, FIFA and TAFENG every selection run slower than the fixed lower threshold",
                   ok, n, det)


def shares(I, sc):
    acc = collections.defaultdict(lambda: [0, 0])
    for r in I["by_op"][sc]:
        if r["kind"] == "stream":
            continue
        acc[r["dataset"]][0] += int(float(r["rescans"]))
        acc[r["dataset"]][1] += int(float(r["operations"]))
    return acc


def c4(I):
    s = shares(I, "SC6")
    det = [f"{d}: {x} of {n} operations rescan" for d, (x, n) in sorted(s.items())]
    four = ("SIGN", "LEVIATHAN", "C8T1S5I8N5K", "DUNNHUMBY")
    return verdict("4 SC6: every operation rescans on SIGN, LEVIATHAN, C8T1S5I8N5K, DUNNHUMBY",
                   all(s[d][0] == s[d][1] for d in four) and s["TAFENG"][0] < s["TAFENG"][1], len(four), det)


def c5(I):
    k, det, ok = I["k"], [], True
    w = listed(k, "classes_aa_mixed_pooled_modification_vs_Remine-UUT_wins")
    l = listed(k, "classes_aa_mixed_pooled_modification_vs_Remine-UUT_losses")
    ok &= len(w) == 3 and all(x.endswith("TAFENG") for x in w)
    ok &= set(l) == {"SC6D LEVIATHAN", "SC6D C8T1S5I8N5K", "SC6D DUNNHUMBY"}
    li = listed(k, "classes_aa_mixed_pooled_insertion_vs_Remine-UUT-reuse_losses")
    lm = listed(k, "classes_aa_mixed_pooled_modification_vs_Remine-UUT-reuse_losses")
    ok &= len(li) == 2 and len(lm) == 4
    lost = list(li) + list(lm)
    outside = [x for x in lost if not x.startswith("SC6D ")]
    ok &= len(outside) == 1
    rescan_all = True
    for x in {x for x in lost if x.startswith("SC6D ")}:
        d = x.split()[1]
        for r in I["by_op"]["SC6D"]:
            if r["dataset"] == d and r["kind"] in ("insertion", "modification"):
                rescan_all &= r["rescans"] == r["operations"]
    ok &= rescan_all
    det += [f"vs Remine-UUT, modifications: wins {sorted(w)}; losses {sorted(l)}",
            f"vs Remine-UUT-R: insertion losses {sorted(li)}; modification losses {sorted(lm)}; outside SC6-D: {outside}",
            f"in SC6-D every insertion and modification rescans on the losing databases: {rescan_all}"]
    return verdict("5 mixed: the three 'all' sentences", ok, len(w) + len(l) + len(lost), det)


def c6(I):
    l = listed(I["k"], "classes_aa_mixed_pooled_stream_vs_FixedFloor_losses")
    want = {"SC6 TAFENG", "SC6B TAFENG", "SC6D LEVIATHAN", "SC6D DUNNHUMBY"}
    return verdict("6 mixed: the fixed lower threshold is faster exactly in SC6/SC6-B TAFENG, SC6-D LEVIATHAN/DUNNHUMBY",
                   set(l) == want, len(l), [f"losses {l}"])


def c7(I):
    L = {(r["scenario"], r["arm"]): r for r in I["long"] if r["dataset"] == "DUNNHUMBY"}
    every_slower = ("SC8", "SC8P")       # "on SC8 and SC8P every run is slower"
    fx = {sc: L[(sc, "Pre-HUSPM-Joint-fixed-threshold")] for sc in every_slower}
    a = all(r["paired_method_faster"] in ("0", "0.0") and float(r["paired_runs"]) > 0 for r in fx.values())
    slow = {sc: float(L[(sc, "Pre-HUSPM-Joint-w5")]["method_over_arm_pooled"])
            for sc in ("SC8", "SC8P", "SC9", "SC10", "SC10H")}
    b = {sc for sc, v in slow.items() if v > TIE_HIGH} == {"SC8", "SC10"}
    reb = {r["dataset"]: float(r["method_over_arm_pooled"]) for r in I["long"]
           if r["arm"] == "Pre-HUSPM-Joint-index-rebuild"}
    # proposed / rebuild above the tie band would mean the rebuild is faster
    c = all(v <= TIE_HIGH for v in reb.values()) and len(reb) > 0
    det = [f"{sc} vs fixed lower threshold: {r['paired_method_faster']} of {r['paired_runs']} same-session pairs "
           f"with the proposed method faster, ratios {r['paired_min']} to {r['paired_max']}" for sc, r in fx.items()]
    det += [f"proposed / window rule w=5: {slow}",
           f"proposed / index rebuild on SC9 (above 1: rebuild faster): {reb}"]
    return verdict("7 long streams: SC8 and SC8P every run slower; slower than w=5 on SC8, SC10; rebuild faster nowhere",
                   a and b and c, len(fx) + len(slow) + len(reb), det)


def c8(I):
    det, ok = [], True
    for r in I["absorb"]:
        if r["scenario"] == "SC8" and r["dataset"] in ("SIGN", "LEVIATHAN", "C8T1S5I8N5K", "TAFENG"):
            m, be = float(r["absorbed_mean"]), float(r["break_even_absorption"])
            ok &= m > 3 * be
            det.append(f"{r['dataset']}: mean absorption {m:.3f}, rho-1 {be:.3f}, ratio {m / be:.1f}")
    return verdict("8 long streams: absorption far above break-even on SC8", ok, len(det), det)


def c9(I):
    st = {(r["r_l"], r["algorithm"]): r["status"] for r in I["sc4"] if r["dataset"] == "C8T1S5I8N5K"}
    ok = (st[("0.5", "Pre-HUSPM")] == "OOM" and st[("0.5", "Pre-HUSPM-Joint")] == "OK"
          and st[("0.3", "Pre-HUSPM")] == "OOM" and st[("0.3", "Pre-HUSPM-Joint")] == "OOM")
    return verdict("9 SC4 C8T1S5I8N5K: Pre-HUSPM OOM at 0.5, both at 0.3", ok, 4, [str(st)])


def c10(I):
    best = {}
    for r in I["win"]:
        t = float(r["time_s"])
        if r["dataset"] not in best or t < best[r["dataset"]][0]:
            best[r["dataset"]] = (t, r["window"])
    ok = best["SIGN"][1] == "1" and best["C8T1S5I8N5K"][1] == "1" and best["TAFENG"][1] in ("5", "10")
    return verdict("10 SC2: best window w=1 on SIGN and C8T1S5I8N5K, 5 or 10 on TAFENG", ok, 3,
                   [f"{d}: w={w} ({t} s)" for d, (t, w) in sorted(best.items())])


def c11(I):
    k, det, ok, n, fixed = I["k"], [], True, 0, []
    for sc in ("SC6", "SC6D"):
        for d in ("SIGN", "LEVIATHAN", "C8T1S5I8N5K", "TAFENG", "DUNNHUMBY"):
            after = int(k[f"{sc}_{d}_deletions_after_a_mine_at_uut"].split()[0])
            total = int(k[f"{sc}_{d}_deletions_rescanned_total"].split("/")[0])
            n += total
            ok &= after == total
            fx = int(k[f"{sc}_{d}_deletion_fixed_floor_rescans"].split("/")[0])
            if fx:
                fixed.append(f"{sc} {d}: {fx}")
    ok &= fixed == ["SC6 C8T1S5I8N5K: 1"]
    det.append(f"rescanning deletions of the proposed method, all after a mine at the threshold: {n}")
    det.append(f"deletions rescanned by the fixed lower threshold: {fixed}")
    return verdict("11 SC6, SC6-D: every rescanning deletion follows a mine at the threshold", ok, n, det)


def c12(I):
    ties = listed(I["k"], "classes_aa_mixed_pooled_stream_vs_Remine-UUT-reuse_ties")
    sh = {}
    for sc in ("SC6", "SC6D", "SC6B"):
        for d, (x, n) in shares(I, sc).items():
            sh[f"{sc} {d}"] = (x, n)
    det = [f"{t} ({v:.3f}): {sh[t][0]} of {sh[t][1]} rescan" for t, v in ties.items()]
    ok = len(ties) == 9 and all(sh[t][0] >= 0.9 * sh[t][1] for t in ties)
    L = {(r["scenario"], r["arm"]): r for r in I["long"] if r["dataset"] == "DUNNHUMBY"}
    for sc in ("SC8", "SC8P", "SC9", "SC10", "SC10H"):
        v = float(L[(sc, "Remine-own-UUT-reuse")]["method_over_arm_pooled"])
        m = L[(sc, "Pre-HUSPM-Joint")]
        ops = int(float(m["operations_per_seed"])) * int(m["seeds"])
        det.append(f"long {sc} DUNNHUMBY: proposed / Remine-UUT-R {v:.3f} "
                   f"({'tie' if TIE_LOW <= 1 / v <= TIE_HIGH else 'not a tie'}), "
                   f"{int(float(m['rescans']))} of {ops} rescan")
    return verdict("12 RQ4: the 9 mixed ties with Remine-UUT-R all rescan at least 90% of operations", ok, len(ties), det)


def c13(I):
    """The node check stops only root items: the Java count of every stop (pruned_iub, all depths)
    equals the root items stopped, computed from the definitions by analysis/root_items.py."""
    n, bad = 0, []
    for (k, v) in I["iub"]:
        n += 1
        if v != I["root"].get(k):
            bad.append((k, v, I["root"].get(k)))
    total = sum(v for _, v in I["iub"])
    return verdict("13 Ablation: the node check stops only root items", not bad and total > 0, n,
                   [f"runs whose node-check stops equal the root items stopped: {n - len(bad)} of {n}; "
                    f"stops summed over the runs {total}"] + [f"differs: {b}" for b in bad[:5]])


CHECKS = [c1, c2, c3, c4, c5, c6, c7, c8, c9, c10, c11, c12, c13]


# ---- value ranges -------------------------------------------------------------------------------

def value_ranges():
    import utility_ranges as ur
    import make_figures as mf
    names = list(mf.ALL_DATASETS)
    print("\nvalue ranges (analysis/utility_ranges.scan, the _seq.txt of each database):")
    bad = 0
    for n in names:
        r = ur.scan(n, DATA)
        bad += r["profit_le0"] + r["quantity_le0"] + r["occurrences_without_profit"] + r["unparsable_tokens"]
        print(f"  {n}: external utility {r['profit_min']:g} to {r['profit_max']:g} over {r['profit_items']} items, "
              f"{r['profit_le0']} nonpositive; quantity {r['quantity_min']:g} to {r['quantity_max']:g} over "
              f"{r['occurrences']} occurrences, {r['quantity_le0']} nonpositive; items without a profit "
              f"{r['occurrences_without_profit']}")
    # ONLINERETAIL is replayed: D_init in _seq.txt and every inserted or modified sequence in _ops.txt
    prof = ur.read_profits(DATA / "ONLINERETAIL_eui.txt")
    qs, missing = [], 0
    for f in ("ONLINERETAIL_seq.txt", "ONLINERETAIL_ops.txt"):
        for line in open(DATA / f, encoding="utf-8"):
            for it, q in re.findall(r"(\d+)\[([^\]]+)\]", line):
                qs.append(float(q))
                missing += int(it) not in prof
    bad += sum(q <= 0 for q in qs) + missing + sum(v <= 0 for v in prof.values())
    print(f"  ONLINERETAIL (_seq.txt and _ops.txt): external utility {min(prof.values()):g} to "
          f"{max(prof.values()):g} over {len(prof)} items, {sum(v <= 0 for v in prof.values())} nonpositive; "
          f"quantity {min(qs):g} to {max(qs):g} over {len(qs)} occurrences; items without a profit {missing}")
    big = collections.Counter()
    for line in open(DATA / "DUNNHUMBY_seq.txt", encoding="utf-8"):
        for it, q in re.findall(r"(\d+)\[([^\]]+)\]", line):
            if float(q) > 100:
                big[int(it)] += 1
    p = ur.read_profits(DATA / "DUNNHUMBY_eui.txt")
    print(f"  DUNNHUMBY quantities above 100: {sum(big.values())} occurrences of items "
          + ", ".join(f"{i} (profit {p[i]:g}, {c} occurrences)" for i, c in sorted(big.items())))
    return bad == 0


# ---- self-test ----------------------------------------------------------------------------------

def self_test(I):
    """One change per check that makes its sentence false; every check must then fail."""
    def m1(J):
        for r in J["sc1"]:
            if r["arm"] == "HUSP-ULL" and r["finished"]:
                r["ms"] = 1.0
                return
    def m2(J):
        for r in J["sc2iso"]:
            if r["dataset"] == "DUNNHUMBY" and r["algorithm"] == "Pre-HUSPM-SWUmax":
                r["time_s"] = "900"
    def m3(J):
        for r in J["sc2rep"]:
            if r["dataset"] == "FIFA" and r["algorithm"] == "Pre-HUSPM-Joint":
                r["total_s_min"] = "170"
    def m4(J):
        for r in J["by_op"]["SC6"]:
            if r["dataset"] == "SIGN" and r["kind"] == "deletion":
                r["rescans"] = "14"
    def m5(J):
        J["k"]["classes_aa_mixed_pooled_modification_vs_Remine-UUT_wins"] += "; SC6 SIGN 1.200"
    def m6(J):
        J["k"]["classes_aa_mixed_pooled_stream_vs_FixedFloor_losses"] += "; SC6 SIGN 0.800"
    def m7(J):
        for r in J["long"]:
            if r["arm"] == "Pre-HUSPM-Joint-index-rebuild" and r["dataset"] == "DUNNHUMBY":
                r["method_over_arm_pooled"] = "1.20"
    def m8(J):
        for r in J["absorb"]:
            if r["scenario"] == "SC8" and r["dataset"] == "TAFENG":
                r["break_even_absorption"] = "5.0"
    def m9(J):
        for r in J["sc4"]:
            if r["dataset"] == "C8T1S5I8N5K" and r["r_l"] == "0.5" and r["algorithm"] == "Pre-HUSPM":
                r["status"] = "OK"
    def m10(J):
        for r in J["win"]:
            if r["dataset"] == "SIGN" and r["window"] == "10":
                r["time_s"] = "1.0"
    def m11(J):
        J["k"]["SC6D_SIGN_deletions_after_a_mine_at_uut"] = "41 of 42 rescanned"
    def m12(J):
        for r in J["by_op"]["SC6D"]:
            if r["dataset"] == "SIGN" and r["kind"] == "deletion":
                r["rescans"] = "20"
    def m7b(J):
        for r in J["long"]:
            if (r["scenario"], r["dataset"], r["arm"]) == ("SC8P", "DUNNHUMBY", "Pre-HUSPM-Joint-fixed-threshold"):
                r["paired_method_faster"] = "1.0"
    def m13(J):
        k, v = J["iub"][0]
        J["iub"][0] = (k, v + 1)          # one child stopped by the node check
    caught = 0
    for check, mutate in zip(CHECKS + [c7], (m1, m2, m3, m4, m5, m6, m7, m8, m9, m10, m11, m12, m13, m7b)):
        J = copy.deepcopy(I)
        mutate(J)
        print(f"--- self-test, {check.__name__} on changed input:")
        caught += not check(J)
    print(f"self-test: {caught} of {len(CHECKS) + 1} changes caught")
    return caught == len(CHECKS) + 1


def main():
    I = load_inputs()
    if "--self-test" in sys.argv:
        return 0 if self_test(I) else 1
    ok = [c(I) for c in CHECKS]
    ranges_ok = value_ranges()
    print(f"\n{sum(ok)} of {len(ok)} sentences hold; value ranges {'all positive' if ranges_ok else 'NOT all positive'}")
    return 0 if all(ok) and ranges_ok else 1


if __name__ == "__main__":
    sys.exit(main())
