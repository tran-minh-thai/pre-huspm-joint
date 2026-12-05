"""Verdict of the heap probe on DUNNHUMBY, by the rule registered in
results-probe/heap-probe/PREREGISTRATION.md before the probe ran.

Reads the two sessions heap_probe.ps1 wrote (results-probe/heap-probe/<host>-session1 and -session2)
and prints, per cell (static, stream) and heap configuration (A, B):
  spread   static: per JVM, the slowest of its mines over the fastest;
           stream: per session, the slowest of the JVMs' stream times over the fastest
  sessions the median of session 2 over the median of session 1 (static: over all mines of the
           configuration; stream: over the JVMs' stream times)
  gc       collections and their time per mine (static) or per stream
The hypothesis holds when, in configuration B, both cells meet both limits; it fails when a cell of
B exceeds one. It also says whether configuration A showed the spread at all: if not, the
phenomenon did not occur during the probe, and a pass of B is reported as INCONCLUSIVE rather than
as a confirmed hypothesis (addendum of 2026-12-03 to the registration).

Stops, without a verdict, when a session is missing, a JVM did not finish, or two runs of a cell do
not return the same counters (then they did not run the same mine).

  python analysis/heap_probe.py [--root results-probe/heap-probe]
  python analysis/heap_probe.py --self-test
"""
import argparse
import csv
import glob
import json
import os
import re
import shutil
import statistics as st
import sys
import tempfile

SPREAD_MAX = 1.098           # registered limits (the A/A tie band, as the ticket printed it)
SESSION_BAND = (0.911, 1.098)
UNROUNDED = (0.9105016133763567, 1.0982956925158671)   # the band of key aa_tie_band, unrounded
CELLS = ("static", "stream")
CONFIGS = ("A", "B")
PROBE = re.compile(r"^probe,(\d+),(-?\d+),(\d+),(\d+),(\d+),(\d+),(\d+)\s*$", re.M)
PROBE_STREAM = re.compile(r"^probe-stream,(\d+),(\d+),(\d+),(\d+),(\d+)\s*$", re.M)
PAUSE = re.compile(r"\bPause\b.*?([\d.]+)ms\s*$")


class Stop(Exception):
    pass


def sessions(root):
    found = {}
    for d in sorted(glob.glob(os.path.join(root, "*-session[12]"))):
        found.setdefault(d[-1], []).append(d)
    for s in ("1", "2"):
        if s not in found:
            raise Stop(f"session {s} is missing under {root}")
        if len(found[s]) > 1:
            raise Stop(f"session {s} appears {len(found[s])} times: {found[s]}")
    hosts = {os.path.basename(found[s][0]).rsplit("-session", 1)[0] for s in ("1", "2")}
    if len(hosts) != 1:
        raise Stop(f"the two sessions ran on different machines: {sorted(hosts)}")
    return {s: found[s][0] for s in ("1", "2")}


def jvm_dirs(session, cell, cfg):
    dirs = sorted(glob.glob(os.path.join(session, cell, cfg, "jvm*")), key=lambda p: int(p.rsplit("jvm", 1)[1]))
    if not dirs:
        raise Stop(f"{session}: no JVM of {cell}/{cfg}")
    return dirs


def gc_log(path):
    """(pauses, total pause ms) from a -Xlog:gc* file."""
    n, ms = 0, 0.0
    if not os.path.exists(path):
        raise Stop(f"{path} is missing")
    with open(path, errors="replace") as f:
        for line in f:
            m = PAUSE.search(line)
            if m:
                n += 1
                ms += float(m.group(1))
    return n, ms


def read_static(d, mines):
    text = open(os.path.join(d, "run.log"), errors="replace").read()
    rows = [tuple(int(x) for x in m.groups()) for m in PROBE.finditer(text)]
    if len(rows) != mines or [r[0] for r in rows] != list(range(1, mines + 1)):
        raise Stop(f"{d}: {len(rows)} mines recorded, {mines} expected")
    if any(r[1] < 0 for r in rows):
        raise Stop(f"{d}: a mine failed")
    return [dict(ms=r[1], cand=r[2], committed=r[3], gc_n=r[5], gc_ms=r[6]) for r in rows]


def read_stream(d):
    p = os.path.join(d, "SC8_long.csv")
    if not os.path.exists(p):
        raise Stop(f"{p} is missing")
    rows = list(csv.DictReader(open(p)))
    if not rows:
        raise Stop(f"{p} has no rows")
    bad = [r["op_type"] for r in rows if float(r["runtime_ms"]) < 0 or re.search(r"_(OOM|OT|BUDGET|FAILED)$", r["op_type"])]
    if bad:
        raise Stop(f"{p}: {len(bad)} operations did not finish ({bad[0]})")
    seeds = {r["seed"] for r in rows}
    if seeds != {"42"}:
        raise Stop(f"{p}: seeds {sorted(seeds)}, expected 42 alone")
    stream_s = sum(float(r["runtime_ms"]) for r in rows if "INIT" not in r["op_type"]) / 1000.0
    counters = tuple((r["iteration"], r["op_type"], r["total_patterns_found"], r["candidate_count"]) for r in rows)
    m = PROBE_STREAM.search(open(os.path.join(d, "run.log"), errors="replace").read())
    if not m:
        raise Stop(f"{d}: no probe-stream line in run.log")
    _, committed, gc_n, gc_ms, wall = (int(x) for x in m.groups())
    return dict(stream_s=stream_s, counters=counters, committed=committed, gc_n=gc_n, gc_ms=gc_ms, wall_ms=wall)


def gap(x, lo, hi):
    """Whether x falls between the registered limit and the unrounded band (a borderline value)."""
    return (min(lo, UNROUNDED[0]) <= x < max(lo, UNROUNDED[0])) or (min(hi, UNROUNDED[1]) < x <= max(hi, UNROUNDED[1]))


def analyse(root, mines=5, out=print):
    ss = sessions(root)
    res, lines = {}, []
    for cell in CELLS:
        ref = None
        for cfg in CONFIGS:
            per = {}
            for s, sd in ss.items():
                runs = []
                for d in jvm_dirs(sd, cell, cfg):
                    r = read_static(d, mines) if cell == "static" else read_stream(d)
                    sig = {m["cand"] for m in r} if cell == "static" else r["counters"]
                    if ref is None:
                        ref = sig
                    elif sig != ref:
                        raise Stop(f"{d}: the counters differ from the first run of {cell}; not the same mine")
                    if cell == "stream":
                        r["gc_log"] = gc_log(os.path.join(d, "gc.log"))
                    runs.append(r)
                per[s] = runs
            if cell == "static":
                spreads = {s: [max(m["ms"] for m in r) / min(m["ms"] for m in r) for r in per[s]] for s in per}
                med = {s: st.median([m["ms"] for r in per[s] for m in r]) for s in per}
                gcn = {s: [m["gc_n"] for r in per[s] for m in r] for s in per}
                gcms = {s: [m["gc_ms"] for r in per[s] for m in r] for s in per}
                committed = {s: [m["committed"] for r in per[s] for m in r] for s in per}
            else:
                times = {s: [r["stream_s"] for r in per[s]] for s in per}
                spreads = {s: [max(times[s]) / min(times[s])] for s in per}
                med = {s: st.median(times[s]) for s in per}
                gcn = {s: [r["gc_n"] for r in per[s]] for s in per}
                gcms = {s: [r["gc_ms"] for r in per[s]] for s in per}
                committed = {s: [r["committed"] for r in per[s]] for s in per}
            ratio = med["2"] / med["1"]
            worst = max(x for s in spreads for x in spreads[s])
            ok_spread = worst <= SPREAD_MAX
            ok_session = SESSION_BAND[0] <= ratio <= SESSION_BAND[1]
            res[(cell, cfg)] = dict(worst_spread=worst, session_ratio=ratio, ok_spread=ok_spread, ok_session=ok_session,
                                    borderline=gap(worst, SPREAD_MAX, SPREAD_MAX) or gap(ratio, *SESSION_BAND))
            unit = "mine" if cell == "static" else "stream"
            lines.append(f"{cell:6s} {cfg}: spread per {'JVM' if cell == 'static' else 'session'} "
                         + "; ".join(f"session {s} " + ", ".join(f"{x:.3f}" for x in spreads[s]) for s in sorted(spreads))
                         + f" -> worst {worst:.3f} ({'within' if ok_spread else 'BEYOND'} {SPREAD_MAX})")
            lines.append(f"{'':6s} {cfg}: medians {med['1'] if cell == 'static' else round(med['1'], 2)} / "
                         f"{med['2'] if cell == 'static' else round(med['2'], 2)} "
                         f"{'ms' if cell == 'static' else 's'}, session ratio {ratio:.4f} "
                         f"({'within' if ok_session else 'OUTSIDE'} {SESSION_BAND[0]} to {SESSION_BAND[1]})"
                         + ("  [borderline: between the registered limit and the unrounded band]" if res[(cell, cfg)]["borderline"] else ""))
            lines.append(f"{'':6s} {cfg}: gc per {unit}: count median {st.median(gcn['1'] + gcn['2'])}, "
                         f"time median {st.median(gcms['1'] + gcms['2'])} ms (max {max(gcms['1'] + gcms['2'])}); "
                         f"committed heap before: {min(committed['1'] + committed['2'])} to {max(committed['1'] + committed['2'])} MB"
                         + (f"; gc.log pauses per stream {', '.join(str(r['gc_log'][0]) for s in sorted(per) for r in per[s])}"
                            if cell == "stream" else ""))
    holds = all(res[(c, "B")]["ok_spread"] and res[(c, "B")]["ok_session"] for c in CELLS)
    reproduced = not all(res[(c, "A")]["ok_spread"] and res[(c, "A")]["ok_session"] for c in CELLS)
    verdict = verdict_of(holds, reproduced)
    for l in lines:
        out(l)
    out(f"verdict (registered rule, configuration B): hypothesis {'HOLDS' if holds else 'FAILS'}")
    out(f"verdict with the addendum of 2026-12-03: {verdict}")
    out(f"configuration A showed the spread or the session shift: {'yes' if reproduced else 'NO - the phenomenon did not occur, so a pass of B says nothing about the heap'}")
    if any(r["borderline"] for r in res.values()):
        out("note: at least one value lies between the registered limits and the unrounded band; see the lines marked borderline")
    return holds, reproduced, res


def verdict_of(holds, reproduced):
    """FAILS when a cell of B exceeds a limit (registered rule); when B passes, HOLDS only if
    configuration A showed the spread or the session shift, INCONCLUSIVE otherwise (addendum)."""
    if not holds:
        return "FAILS"
    return "HOLDS" if reproduced else "INCONCLUSIVE"


# ---------------------------------------------------------------------- self-test
def _write_tree(root, static_ms, stream_s, cand=24554583, counters_shift=None, drop=None):
    """static_ms[(session, cfg)] = list of per-JVM lists of mine times; stream_s[(session, cfg)] = per-JVM times."""
    for s in ("1", "2"):
        if drop == s:
            continue
        base = os.path.join(root, f"HOST-session{s}")
        for cfg in CONFIGS:
            for k, mines in enumerate(static_ms[(s, cfg)], 1):
                d = os.path.join(base, "static", cfg, f"jvm{k}")
                os.makedirs(d)
                with open(os.path.join(d, "run.log"), "w") as f:
                    f.write("probe,mine,runtime_ms,candidates,committed_mb_before,used_mb_before,gc_count,gc_ms\n")
                    for i, ms in enumerate(mines, 1):
                        c = cand + (1 if counters_shift == ("static", s, cfg, k) else 0)
                        f.write(f"probe,{i},{ms},{c},768,300,4,60\n")
            for k, t in enumerate(stream_s[(s, cfg)], 1):
                d = os.path.join(base, "stream", cfg, f"jvm{k}")
                os.makedirs(d)
                with open(os.path.join(d, "SC8_long.csv"), "w", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["iteration", "op_type", "runtime_ms", "total_patterns_found", "candidate_count", "seed"])
                    w.writerow([0, "SC6_INIT", 1500, 12, 1000, 42])
                    pat = 13 if counters_shift == ("stream", s, cfg, k) else 12
                    for i in range(1, 11):
                        w.writerow([i, "SC6_INS", t * 100, pat, 900, 42])
                with open(os.path.join(d, "run.log"), "w") as f:
                    f.write("probe-stream,seed,committed_mb_before,gc_count,gc_ms,wall_ms\nprobe-stream,42,768,40,900,500000\n")
                with open(os.path.join(d, "gc.log"), "w") as f:
                    f.write("[1.0s][info][gc] GC(0) Pause Young (Normal) (G1 Evacuation Pause) 24M->3M(256M) 2.345ms\n" * 3)


def _case(name, expect, **kw):
    root = tempfile.mkdtemp(prefix="heap_probe_test_")
    try:
        _write_tree(root, **kw)
        try:
            holds, reproduced, _ = analyse(root, out=lambda *_: None)
            got = (verdict_of(holds, reproduced).lower(), "reproduced" if reproduced else "not reproduced")
        except Stop as e:
            got = ("stop", str(e).split(":")[0])
        ok = got[0] == expect[0] and (len(expect) < 2 or got[1] == expect[1])
        print(f"  {'ok ' if ok else 'BAD'} {name}: {got}")
        return ok
    finally:
        shutil.rmtree(root)


def self_test():
    flat = [[8000, 8100, 8050, 8020, 7990]] * 5
    spread = [[7596, 9352, 5493, 8545, 9215]] + [[8000, 8100, 8050, 8020, 7990]] * 4
    stat = {(s, c): (spread if c == "A" else flat) for s in "12" for c in CONFIGS}
    strm = {(s, c): [460, 462, 458, 461, 459] for s in "12" for c in CONFIGS}
    cases = [
        ("A spreads, B flat", ("holds", "reproduced"), dict(static_ms=stat, stream_s=strm)),
        ("B one slow mine", ("fails",),
         dict(static_ms={**stat, ("2", "B"): [[8000, 9000, 8050, 8020, 7990]] + flat[1:]}, stream_s=strm)),
        ("B session shift in the stream", ("fails",),
         dict(static_ms=stat, stream_s={**strm, ("2", "B"): [x * 1.12 for x in strm[("1", "B")]]})),
        ("B stream spread within a session", ("fails",),
         dict(static_ms=stat, stream_s={**strm, ("1", "B"): [460, 462, 458, 520, 459]})),
        ("A shows nothing", ("inconclusive", "not reproduced"),
         dict(static_ms={(s, c): flat for s in "12" for c in CONFIGS}, stream_s=strm)),
        ("session 2 missing", ("stop", "session 2 is missing under " ), dict(static_ms=stat, stream_s=strm, drop="2")),
        ("static counters differ", ("stop",), dict(static_ms=stat, stream_s=strm, counters_shift=("static", "2", "B", 3))),
        ("stream counters differ", ("stop",), dict(static_ms=stat, stream_s=strm, counters_shift=("stream", "1", "A", 2))),
    ]
    results = []
    for name, expect, kw in cases:
        if expect[0] == "stop" and len(expect) > 1:
            expect = ("stop",)
        results.append(_case(name, expect, **kw))
    print(f"self-test: {sum(results)} of {len(results)} cases as expected")
    return all(results)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                   "results-probe", "heap-probe"))
    ap.add_argument("--mines", type=int, default=5)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        sys.exit(0 if self_test() else 1)
    try:
        lines = []
        def out(x):
            print(x)
            lines.append(x)
        holds, reproduced, res = analyse(a.root, a.mines, out)
    except Stop as e:
        sys.exit(f"STOP, no verdict: {e}")
    with open(os.path.join(a.root, "verdict.txt"), "w", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    with open(os.path.join(a.root, "verdict.json"), "w", newline="\n") as f:
        json.dump({f"{c}/{g}": v for (c, g), v in res.items()} | {"holds": holds, "a_reproduced": reproduced,
                                                                         "verdict": verdict_of(holds, reproduced)}, f, indent=1)
        f.write("\n")


if __name__ == "__main__":
    main()
