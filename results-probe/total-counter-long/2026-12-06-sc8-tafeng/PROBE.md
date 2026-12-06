# Probe: the rule of PIHUP-MOD on a long stream (SC8, TAFENG)

Probe, not measurement: run on the development machine (MacBook, 8 GB heap) to decide whether the
long-stream run of `Joint-rule+total-counter` is worth sending to the measurement machine. Its times are
not used in any table.

Command (repository root). The build was of the working tree, whose `src/` is the `src/` of the commit
that adds this record (the arm on the long streams, in `src/AutomatedExperimentRunner.java`):

    javac -encoding UTF-8 -d build-tclong $(find src -name '*.java')
    java -Xmx8g -Xss64m -cp build-tclong -Drepeats=1 -Ddataset.only=TAFENG \
      -Dalgo.only=Pre-HUSPM-Joint-fixed-threshold,Joint-rule+total-counter \
      -Dresults.dir=results-probe/total-counter-long-2026-12-06/ AutomatedExperimentRunner SC8

The run wrote to `results-probe/total-counter-long-2026-12-06/`; the files were moved here unchanged.

Wall time 1,160 s. Both arms finished all 3 seeds x 500 operations (no timeout). The pattern count after
every operation is equal in the two arms (1,503 of 1,503 rows). Rescans at the end of each seed: 181 for
`Joint-rule+total-counter`, 35-36 for `Pre-HUSPM-Joint-fixed-threshold`; the rule does not rescan at
every operation.
