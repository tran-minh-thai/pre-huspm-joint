# Heap probe on DUNNHUMBY: registration

Written and committed before the probe runs; the commit that adds this file is the registration.
A probe, not a measurement: its numbers decide whether DUNNHUMBY is re-measured under another heap
configuration, and none of them enters a table.

## Observation that prompts it

The largest session-to-session ratio of the study, 1.664 (key `session_drift_DUNNHUMBY_max`,
record `results-invariant/session-drift/2026-11-06`), is HUSP-SP mining D_init of DUNNHUMBY at its
lowest threshold (0.1158%): 5.39 s in one session, 8.07 s and 8.61 s in another, same commit, same
counters (24,554,583 candidates, 33 patterns). In one JVM of the second session
(`results/campaign-replicates/s0r2/SC1/DUNNHUMBY/HUSP-SP/run.log`) five identical consecutive mines
took 7.60, 9.35, 5.49, 8.55 and 9.22 s. The fast one is the only one that started with 1,696 MB of
committed heap; the others started with 768 to 960 MB. Each mine allocates about 350 MB, and no
`-Xms` is set. Records show no overlapping run, no swapping (peak heap under 0.4 GB, 61.6 GB of
RAM) and no difference of JVM, flags or operating system between the sessions. No GC log was kept.

## Hypothesis

With the heap committed from the start, the spread of identical mines on DUNNHUMBY disappears and
the ratio between two sessions falls within the tie band.

## Design

- Machine: the measurement machine (PC-THAI), after the current campaign, nothing else running
  (the launcher refuses to start while another JVM runs). The power plan is recorded per session.
- JDK: the pinned runtime of `environment.lock.json` (checked by the launcher).
- Cells:
  - **static**: HUSP-SP, D_init of DUNNHUMBY, lowest threshold, five consecutive mines per JVM with
    no forced collection between them, as in the warm-up above (`experiments.HeapProbe static`,
    which calls the runner's static mine; `-Dstatic.warmup=false`).
  - **stream**: the proposed method (Pre-HUSPM-Joint), SC8 (uniform), seed 42, one stream per JVM
    (`experiments.HeapProbe stream`, which calls the runner's long-stream arm with the plan the runner
    builds for seed 42). A campaign JVM runs seeds 42, 1337 and 2024 in this order; the stream of
    seed 42 is the first third of it.
- Heap configurations: **A** `-Xmx48g -Xss64m` (as the campaigns); **B** `-Xms48g -Xmx48g -Xss64m`,
  or `-Xms8g` if a JVM cannot start with `-Xms48g` (the launcher tries 48 first and records the value
  used in `run_meta.json`).
- Per session: five JVMs per cell and configuration, A and B alternating with the first of each pair
  swapped from one JVM to the next. Every JVM writes `-Xlog:gc*`. Two sessions on different days.
- Recorded per mine (static): runtime, candidates, committed and used heap before the mine, number
  and time of the collections during the mine. Per stream: the rows of the campaign's long-stream
  file, the committed heap before the stream, collections and their time, and the GC log.
- Commands: `.\heap_probe.ps1 -Session 1`, on another day `.\heap_probe.ps1 -Session 2`; then
  `python analysis/heap_probe.py`.

## Criteria (fixed before the run)

Limits as fixed by the ticket: spread 1.098, session band 0.911 to 1.098.

- **Spread**, static: for every JVM, its slowest mine over its fastest is at most 1.098.
- **Sessions**: the median of session 2 over the median of session 1 lies in 0.911 to 1.098
  (static: medians over the 25 mines of the configuration; stream: medians over the five streams).
- **The hypothesis holds** when, in configuration B, both cells meet both criteria.
- **It fails** when a cell of configuration B exceeds either limit.
- Validity: every static mine must return 24,554,583 candidates, and every stream the same counters
  in every operation; otherwise the analysis stops without a verdict.

Reported with the verdict, not part of it:
- per mine or per stream, the number and total time of collections, A against B;
- whether configuration A showed the spread or the session shift at all;
- values that fall between the limits above and the unrounded tie band (0.91050 to 1.09830).

## Points to confirm before the run

1. **Spread of the stream cell.** A stream is one run per JVM, so "slowest over fastest within a
   JVM" has no counterpart. Proposed: within each session, the slowest of the five streams of a
   configuration over the fastest, at most 1.098. `analysis/heap_probe.py` implements this reading.
2. **If configuration A shows neither the spread nor the session shift**, the phenomenon did not
   occur during the probe and a pass of B does not show that the heap was the cause. Proposed: report
   the probe as inconclusive in that case rather than as a confirmed hypothesis.

## Harness check before the run

On the development machine (record `feasibility-dev-2026-12-03/`), the stream mode returns the
same counters as the seed-42 stream of the campaign in every operation (3,507 of 3,507 fields; 2,193
of 3,507 differ against seed 1337), and the static mode the same candidates and patterns as PC-THAI.
`python analysis/heap_probe.py --self-test` passes 8 of 8 cases and catches 4 of 4 injected faults
(spread test, session test, counter test, stream spread).

## Earlier evidence

A probe on the development machine (`results-probe/dunnhumby-instability/2026-11-06/`, SC2 of the
proposed method on DUNNHUMBY, not idle) found that a fixed, pre-touched heap (`-Xms16g
-XX:+AlwaysPreTouch`) did not narrow the run-to-run spread (slowest over fastest of six JVMs: 1.195,
against 1.135 without it). Other machine, other cell; it weighs against the hypothesis.

## Cost

Extrapolated from the campaign records, not measured: a static JVM about 1 min, a stream JVM about
15 min (seed 42 of SC8 on DUNNHUMBY spans 13.9 min in the campaign JVM of 2026-11-04). Per session
10 static and 10 stream JVMs, about 2.7 h; both sessions about 5.4 h.

## If the hypothesis holds

Changing the JVM flags changes the measurement environment of the paper, so every DUNNHUMBY cell
that is compared with another would have to be re-measured under configuration B, every arm. The
machine time of that re-measurement is estimated after the probe; nothing is re-measured before the
author decides.

## Addendum, 2026-12-03 (before the run)

The author confirmed the two points above. Added before any session of the probe ran; the text
above is unchanged.

1. **Spread of the stream cell**: within each session, the slowest of the five streams of a
   configuration over the fastest, at most 1.098, as proposed in point 1.
2. **Configuration A without the phenomenon**: if configuration A shows neither the spread nor the
   session shift (no cell of A exceeds a limit), the probe is reported as **inconclusive**, not as a
   confirmed hypothesis. A cell of B that exceeds a limit still makes the hypothesis fail, as the
   criteria above state.

`analysis/heap_probe.py` prints the verdict under both readings: the registered rule (HOLDS or
FAILS) and the rule with this addendum (HOLDS, FAILS or INCONCLUSIVE).

## Addendum, 2026-12-05 (before the run): one session

The author decided that one session suffices: same machine, same JVM flags and same code in every
JVM, and the spread that prompted the probe occurred within one JVM (the five mines above). Added
before any session ran; the text above is unchanged.

1. **One session** (`.\heap_probe.ps1 -Session 1`), configurations A and B alternating as above.
2. **The verdict uses the spread criterion alone**, in both cells: a cell of B beyond 1.098 makes the
   hypothesis fail; B within it in both cells holds if a cell of A exceeded 1.098, and is
   inconclusive otherwise (addendum of 2026-12-03).
3. **The session criterion is not evaluated.** The probe therefore does not test the shift between
   sessions (ratio 1.664) itself; `analysis/heap_probe.py` prints this next to the verdict. If a second
   session is ever recorded, the analysis also prints the registered two-session verdict.
