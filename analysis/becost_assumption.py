#!/usr/bin/env python3
"""The assumption of the cost bound of the threshold selection on the measured streams.

    python3 analysis/becost_assumption.py --out results-invariant/becost-assumption/<date>
    python3 analysis/becost_assumption.py --self-test

The cost bound of the threshold selection against ALL_UUT (mining at the threshold at every rescan)
assumes that every unit after the first rescan has Phi(d) > 0, where Phi(d) is the trigger quantity of
the joint rule with the counters holding the unit d alone:

    insertion      Phi(d) = max_i A_i(d) - UUT * u+(d)
    deletion       Phi(d) = UUT * u-(d)
    modification   Phi(d) = max(max_i A_i(d) - UUT * u+(d) + UUT * u-(d), UUT * u-(d))

with A_i(d) the utility of the sequences that d inserts and that contain item i, and u+(d), u-(d) the
utility that d inserts and deletes. A modification is one unit (the measured arms merge its two phases).

Streams: those of the sentence on the units after a mine at the threshold, the eight SC2 streams, the
48 SC5 cells and the 75 streams of SC6, SC6D and SC6B, rebuilt as analysis/floor_policy_probe.py
rebuilds them (SC5 sizes from the runner's log, mixed operations from the plans of verify.MixedPlanDump).
Phi(d) depends on the data alone, so every run of a stream has the same units; the counts are per stream.

The first rescan: every selection mines D_init at the lower threshold, so all of them make their first
rescan at the same unit, the first at which the joint rule triggers from the initial mine. The replay
finds it and checks it against the operation of the first rescan measured for the fixed lower threshold;
a stream that disagrees is reported and the run fails.

Writes into --out: units.csv (one row per unit after the first rescan: stream, unit, kind, Phi(d) as a
fraction of UUT * TU at the last rescan is not needed, so Phi(d) itself), streams.csv (per stream: units
after the first rescan, units with Phi(d) <= 0, the smallest Phi(d)), summary.json.
"""
import argparse
import json
import pathlib
import sys
from types import SimpleNamespace

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))
import floor_policy_probe as fp  # noqa: E402
import make_figures as mf  # noqa: E402

PLANS = "results-invariant/offline-optimum-nodes/2026-11-11/plans/mixed_plans.tsv"


def phi_of_unit(stream, unit, su):
    """Phi(d) of a unit (a list of phase indices), Eq. phid with the counters holding d alone."""
    swu, ins, dele = {}, 0.0, 0.0
    for p in unit:
        sign, seqs = stream.phases[p]
        for u, items in seqs:
            if sign > 0:
                ins += u
                for i in items:
                    swu[i] = swu.get(i, 0.0) + u
            else:
                dele += u
    joint = (max(swu.values()) if swu else 0.0) - su * ins + su * dele
    kinds = {stream.kind_of[p] for p in unit}
    if kinds == {"MOD"}:
        return max(joint, su * dele), "MOD"
    return joint, kinds.pop()


def first_rescan_unit(stream, su, rl, merged):
    """The index of the first unit at which the joint rule triggers from the initial mine, or None."""
    path = fp.run(stream, su, rl, lambda u, path, r: False, merged)
    return next((u for u, x in enumerate(path) if x != "D"), None)


def measured_first_rescan_op(stream):
    rows = stream.rows[stream.rows["algorithm"] == mf.FIXED]
    per = fp.measured_per_op(rows)
    return next((i + 1 for i, (r, _) in enumerate(per) if r > 0), None)


def count(stream, su, rl):
    merged = any(k == "MOD" for k in stream.kind_of)
    units = fp.units_of(stream, merged)
    f = first_rescan_unit(stream, su, rl, merged)
    out = []
    if f is None:
        return f, units, out
    for u in range(f + 1, len(units)):
        phi, kind = phi_of_unit(stream, units[u], su)
        out.append(dict(stream=stream.label, unit=u + 1, operation=stream.op_of[units[u][0]], kind=kind, phi=phi))
    return f, units, out


def self_test():
    """Mutations of the inputs must change the count: a stream built so that one unit has Phi(d) <= 0
    (an insertion whose items each cover at most UUT of its utility) and a deletion of utility 0."""
    S = fp.Stream
    init = [(10.0, {1}), (10.0, {2})]
    # unit 1 triggers (large insertion of item 1), unit 2: two sequences with disjoint items, each half
    # of the utility, so max_i A_i(d) = 0.5 u+(d) <= UUT u+(d) when UUT = 0.5 -> Phi(d) = 0
    phases = [(+1, [(100.0, {1})]), (+1, [(5.0, {3}), (5.0, {4})]), (-1, [(0.0, {9})]), (+1, [(7.0, {5})])]
    s = S("t", "T", init, phases, [1, 2, 3, 4], ["INS", "INS", "DEL", "INS"], pd.DataFrame(), 4)
    f, units, rows = count(s, 0.5, 0.8)
    got = [r["phi"] <= 0 for r in rows]
    ok = f == 0 and got == [True, True, False]
    print(f"self-test: first rescan at unit {None if f is None else f + 1}, Phi<=0 flags {got} -> "
          f"{'caught' if ok else 'NOT caught'}")
    # control: with UUT = 0.4 the split insertion has Phi > 0 and only the zero deletion remains
    f2, _, rows2 = count(s, 0.4, 0.8)
    got2 = [r["phi"] <= 0 for r in rows2]
    ok2 = got2 == [False, True, False]
    print(f"self-test control: Phi<=0 flags {got2} -> {'as expected' if ok2 else 'WRONG'}")
    # a modification takes the larger of its joint quantity and UUT * u-(d)
    mod = S("m", "T", init, [(+1, [(100.0, {1})]), (-1, [(4.0, {1})]), (+1, [(4.0, {1})])], [1, 2, 2],
            ["INS", "MOD", "MOD"], pd.DataFrame(), 2)
    _, _, rm = count(mod, 0.5, 0.8)
    ok3 = len(rm) == 1 and abs(rm[0]["phi"] - 4.0) < 1e-12 and rm[0]["kind"] == "MOD"
    print(f"self-test modification: Phi = {rm[0]['phi'] if rm else None} (expected 4.0 = max(4 - 2 + 2, 2)) -> "
          f"{'as expected' if ok3 else 'WRONG'}")
    return 0 if ok and ok2 and ok3 else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        sys.exit(self_test())
    if not a.out:
        ap.error("--out is required")
    args = SimpleNamespace(db=fp.DBS, no_sc2=False, sc5=True, sc6=True, plans=PLANS, long=False,
                           long_plans=None, scenarios=None)
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    all_rows, per_stream, bad = [], [], []
    for s in fp.streams(args):
        su, rl = mf.DATASETS[s.db]["default_uut"], mf.DATASETS[s.db]["sl_ratio"]
        f, units, rows = count(s, su, rl)
        merged = any(k == "MOD" for k in s.kind_of)
        replay_op = None if f is None else s.op_of[units[f][0]]
        measured_op = measured_first_rescan_op(s)
        if replay_op != measured_op:
            bad.append(f"{s.label}: first rescan replayed at operation {replay_op}, measured at {measured_op}")
        nonpos = [r for r in rows if r["phi"] <= 0]
        scen = s.label.split()[0] if s.label.split()[0] in ("SC6", "SC6D", "SC6B") else (
            "SC5" if "SC5_" in s.label else "SC2")
        per_stream.append(dict(stream=s.label, scenario=scen, dataset=s.db, merged=merged,
                               first_rescan_unit=None if f is None else f + 1, first_rescan_operation=replay_op,
                               measured_first_rescan_operation=measured_op, units=len(units),
                               units_after_first_rescan=len(rows), units_phi_nonpositive=len(nonpos),
                               smallest_phi=min((r["phi"] for r in rows), default=float("nan"))))
        for r in rows:
            r["scenario"] = scen
        all_rows += rows
    pd.DataFrame(all_rows).to_csv(out / "units.csv", index=False)
    t = pd.DataFrame(per_stream)
    t.to_csv(out / "streams.csv", index=False)
    by = t.groupby("scenario")[["units_after_first_rescan", "units_phi_nonpositive"]].sum()
    summary = dict(streams=len(t), units_after_first_rescan=int(t["units_after_first_rescan"].sum()),
                   units_phi_nonpositive=int(t["units_phi_nonpositive"].sum()),
                   streams_with_phi_nonpositive=int((t["units_phi_nonpositive"] > 0).sum()),
                   streams_without_a_rescan=int(t["first_rescan_unit"].isna().sum()),
                   first_rescan_disagreements=bad,
                   by_scenario={k: {c: int(v) for c, v in r.items()} for k, r in by.iterrows()})
    json.dump(summary, open(out / "summary.json", "w"), indent=2)
    print(json.dumps(summary, indent=2))
    if bad:
        sys.exit(1)


if __name__ == "__main__":
    main()
