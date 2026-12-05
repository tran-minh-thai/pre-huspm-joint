# PROBE: feasibility of the heap-probe harness on the development machine

Development machine (Apple M-series, macOS, Temurin 25.0.4.1+1), not the measurement machine, other
work running. The runtimes here are not results. The runs only check that `experiments.HeapProbe`
runs the same mines as the campaigns.

Both runs used the working tree on top of commit a9fbf6485, before the harness was committed, with
`-Xmx24g -Xss64m` and no other heap flag.

| run | command (after `java -Xmx24g -Xss64m -cp <build>`) | check |
|---|---|---|
| static | `-Dstatic.warmup=false -Dalgo.only=HUSP-SP experiments.HeapProbe DUNNHUMBY HUSP-SP 3` (first version of the harness, static mode only, same code path as the `static` mode) | every mine 24,554,583 candidates and 33 patterns, as on PC-THAI |
| stream | `-Dalgo.only=Pre-HUSPM-Joint experiments.HeapProbe stream DUNNHUMBY Pre-HUSPM-Joint SC8 42` (harness sha256 974392bd...) | 501 rows; iteration, operation, patterns, candidates, explored nodes, pre-large count and rescan count equal the seed-42 rows of `results/campaign/SC8/DUNNHUMBY/Pre-HUSPM-Joint/SC8_long.csv` in 3,507 of 3,507 fields; the same comparison against seed 1337 differs in 2,193 of 3,507 |

Wall time of the stream run: 10 min 31 s.
