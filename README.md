# Pre-HUSPM-Joint

**Problem.** Keep the exact set of high-utility sequential patterns (HUSPs) of a database
while sequences are inserted, deleted and modified, without mining the whole database
again after every change.

**Method.** After a mine, Pre-HUSPM-Joint tracks every pattern whose utility is at least
`LUT_min * TU` (`LUT_min = r_l * UUT`), with its exact utility. Each operation updates
three counters: `U+` (utility inserted), `U-` (utility deleted) and `A_i` (utility inserted
in sequences that contain item `i`). The database is mined again only when

    max_i A_i - UUT * U+ + UUT * U-  >  (UUT - lambda) * TU_ref

Otherwise every tracked pattern is updated directly. One budget covers insertions and
deletions together. In the incremental scenarios a rescan chooses `lambda` by a break-even
rule: the first rescan mines at `lambda = UUT`; a later one mines at UUT when the mean number
of operations taken directly after each of the last 5 rescans (counted at `LUT_min`, through a
shadow of the counters after a rescan at UUT) is below `rho - 1`, with `rho` the number of nodes
the last mine at `LUT_min` explored over the number the last mine at UUT explored, and at
`lambda = LUT_min` otherwise. Counting nodes instead of time makes every decision the same in
every run. A modification mines at most once. The reported set is exact for either choice.

The repository holds the method, five baselines, the experiment harness, the correctness
checks and every measured result.

## Quick start

Requirements: JDK 17 or later to build and run, Python 3.9 or later (`pip install -r
analysis/requirements.txt` for figures and tables). The measurements ran on the JDK pinned in
`environment.lock.json` (Eclipse Temurin 25.0.4.1+1), which `campaign.ps1` requires.

```bash
./fetch-datasets.sh                                      # databases, checked by SHA-256 (Windows: .\fetch-datasets.ps1)
javac -encoding UTF-8 -d build $(find src -name '*.java')
HEAP=2g ./run.sh TEST SC1                                # smoke test on examples/, about 20 s (Windows: .\run.ps1 TEST SC1)
```

`fetch-datasets` downloads the seven SPMF sequence files and release `v2.0.0-utilities` of
[huspm-datasets](https://github.com/tran-minh-thai/huspm-datasets), which holds only the generated
quantities and profits, assembles the databases, and checks them against `datasets.sha256`. It
needs Python 3. Build TAFENG from the Ta-Feng file
([Kaggle](https://www.kaggle.com/datasets/chiranjivdas09/ta-feng-grocery-dataset)):

```bash
python tafeng/build_tafeng.py --zip archive.zip --out-dir datasets --name TAFENG
(cd datasets && shasum -a 256 -c ../tafeng/TAFENG.sha256)
```

## Reproduce the experiments

`./run.sh SC2` (or `.\run.ps1 SC2`) runs one scenario into `results/run-<time>-<commit>/` with a
manifest. The published results come from `campaign.ps1`. It runs one JVM per variant
(algorithm, database, scenario) and commits each finished variant. Before measuring, it refuses
any JVM other than the one pinned in `environment.lock.json`. `.\use-pinned-jdk.ps1` fetches that
JDK (the zip and SHA-256 of the lock file) into `..\jdk\` and sets `JAVA_HOME` for the session.

```powershell
.\campaign.ps1 -Scenario SC2                   # timing
.\campaign.ps1 -Scenario SC2 -MemMode live     # live-set memory
.\campaign.ps1 -Scenario SC2 -Repeat 1         # a replicate
.\campaign.ps1 -List                           # variants not yet measured
```

| Scenario | What runs | Databases |
|---|---|---|
| SC1 | static mining of `D_init` at four thresholds, six algorithms | all nine |
| SC2 | `D_init`, then 100 equal insertion batches | all but BMS1 |
| SC3 | static mining of the whole database at four thresholds | SIGN, LEVIATHAN, C8T1S5I8N5K |
| SC4 | `r_l` in {0.3, 0.5, 0.7, 0.9} | same three |
| SC5 | 25 to 100 batches cut in four shapes | same three |
| SC6, SC6D, SC6B | 20 mixed insertions, deletions and modifications; SC6D mostly deletions; SC6B with one deletion that exceeds the budget alone; five seeds | same three, TAFENG and DUNNHUMBY |
| SC8, SC8P, SC9, SC10, SC10H | long streams of 500 mixed operations: uniform, with a phase change, balanced insertions and deletions, modifications of recent sequences, uneven batches; three seeds | SIGN, LEVIATHAN, C8T1S5I8N5K, TAFENG and DUNNHUMBY (SC10H without SIGN) |
| SC7 | ablations of the miner and of the maintenance | all but BMS1 |
| FIDELITY | the Pre-HUSPM implementation under its paper's setting, on SPMF's files (`./fetch-spmf-husp.sh` or `.\fetch-spmf-husp.ps1` first) | SIGN, FIFA, BIBLE, Kosarak10k, BMS |

**Run IDs and the settings of the paper.** The run IDs name the runs in the code, the result trees and the keys; the paper prints the names below and never a run ID (`analysis/experiment_labels.py`, which every table generator uses). SC11 replays the log of Online Retail II by day; FIDELITY is not in the paper.

| run ID | name in the text | short name in a table | part of the experiments |
|---|---|---|---|
| SC1 | mines of D_init | D_init | single mining runs |
| SC3 | mines of the whole database | whole | single mining runs |
| SC4 | the pre-large ratio r_l | | single mining runs |
| SC7 (one mine) | the miner without the node check or IPS | | single mining runs |
| SC2 | insertion streams | | dynamic databases; parts of the method |
| SC7 (stream) | the rule and the block index switched off; block sizes | | parts of the method |
| SC5 | stream cuts | | choice of the lower threshold |
| SC6 | short streams, insertion-heavy | insertion-heavy | dynamic databases |
| SC6D | short streams, deletion-heavy | deletion-heavy | dynamic databases |
| SC6B | short streams with a large deletion | large deletion | dynamic databases |
| SC8 | long streams, uniform | uniform | dynamic databases |
| SC8P | long streams with a phase change | phase change | dynamic databases |
| SC9 | long streams, alternating | alternating | dynamic databases |
| SC10 | long streams with modifications in place | in place | dynamic databases |
| SC10H | long streams with heavy batches | heavy batches | dynamic databases |
| SC11 | the retail log | retail log | dynamic databases |

Short streams: 20 operations, 5 seeds. Long streams: 500 operations, 3 seeds. Together: mixed streams.

**Variant names** (`algorithm` column):
- `Pre-HUSPM-Joint` is the method: the static mine in SC1, SC3, SC4 and SC7's static ablations, the
  maintenance with the rescan threshold selection in SC2, SC5 and SC6*.
- `Pre-HUSPM-Joint-fixed-threshold` is the method at the fixed lower threshold `r_l` (SC2, SC5, SC6*).
- `Pre-HUSPM-Joint-w<n>` choose the floor by a window rule instead (UUT when the last `n` operations
  each exceeded the low budget); `-w5` is the comparison variant, `Pre-HUSPM-Joint-*` in SC7 the ablations.
- `Pre-HUSPM-Joint-be<n>` (n = 1, 2, 3, 10, 20) are the method with the mean taken over the last `n`
  rescans instead of 5; `Pre-HUSPM-Joint-time` is the method with `rho` and `delta` taken from measured
  times instead of explored nodes.
- The historical names (`Adaptive-Full`, `Adaptive-FloorSelect`, `proposed_*`) are mapped in
  `docs/arm-names.md`.
- The other variants are the baselines and controls:
  - `Pre-HUSPM-SWUmax`, `Pre-HUSPM-TSU` (`Pre-HUSPM` in the static scenarios)
  - `IncUSP-Miner+`, `USpan`, `HUSP-ULL`, `HUSP-SP`
  - `Remine-from-scratch`, `Remine-HUSP-ULL`, `Remine-HUSP-SP`
  - `Joint-miner+SWUmax`, `Joint-miner+TSU`, `Joint-rule+PreHUSPM-tracking`, `Joint-miner+SWUmax+PreHUSPM-tracking`, `Joint-rule+min-floor`, `Joint-rule+plain-floor`
  - `Joint-rule+total-counter` (mixed streams, run only when named; measured with the fixed lower
    threshold in `results/campaign-total-counter/`)

Each variant is described in `docs/experiments.md`.

**Correctness checks** (counts only, any machine; outputs in `results/verify-joint/`):

```bash
java -cp build verify.RescanRuleAcceptanceTest                       # rescan rule, hand-built cases
java -cp build verify.MixedBudgetFuzz joint 5000 11                  # random insert/delete/modify streams
java -Xmx24g -Xss64m -cp build verify.DirectPathVerifier ALL --out results/verify-joint/mine   # direct updates on the real databases
java -Xmx48g -Xss64m -cp build verify.BaselineAgreement ALL          # every miner returns the same patterns
java -Xmx4g -cp build verify.ItemRemovalCheck random 2000 1          # the miner against brute force
```

`-Dverify.husps=true` makes the runner compare every variant's patterns with the method's after
every operation.

The runner sets the rescan floor rule of each variant: the variant `Pre-HUSPM-Joint` of every incremental
scenario runs the method's rule, break-even by explored nodes over the last 5 absorptions. A check
run by hand uses the class defaults instead: without flags the floor stays at `r_l` (no selection),
and `-Dadapt.floorRule=breakEven` alone selects by measured time. The records
`results/verify-joint/*-nodes*` check the method's rule and were run with
`-Dadapt.floorRule=breakEven -Dadapt.breakEvenCost=nodes`, for example:

```bash
java -Dadapt.floorRule=breakEven -Dadapt.breakEvenCost=nodes -cp build verify.MixedBudgetFuzz joint 5000 11
java -Dadapt.floorRule=breakEven -Dadapt.breakEvenCost=nodes -Xmx24g -Xss64m -cp build \
     verify.DirectPathVerifier ALL --adversarial --ops 24 --share-alt 0.5 --out results/verify-joint/mine
java -cp build verify.RunningExampleCheck                            # the running example, 49 values
```

Each record's `run_meta.json` holds its exact command.

## Results

| Path | Content |
|---|---|
| `results/campaign/<SC>/<DB>/<ARM>/` | timing: `<SC>_*.csv` (one row per measured call), `run.log` (platform line), `DONE` (machine, commit, exit code, rows) |
| `results/campaign-mem*/` | live-set memory, same layout |
| `results/campaign*-replicates/s<seed>r<repeat>/` | replicates |
| `results/<SC>/README.md` in each tree | the scenario's tables |
| `results/verify-joint/`, `results/invariant-*/` | correctness checks and counted invariants, each with `run_meta.json` |
| `results/calibration/`, `results/machine/` | settings fixed before the campaign; the measurement machine |
| `results/v1-submitted/` | results of the first submitted version, kept unchanged |
| `figures/campaign/` | figures, tables and `paper_numbers.csv`, generated by `python3 analysis/make_figures.py` |
| `results-probe/` | probes run to decide what to measure, not measurements; the keys prefixed `probe_` in `paper_numbers.csv` are read from here and marked "(probe)" (see `results-probe/README.md`) |

In `runtime_ms`, `-1` marks a failed call, `-2` a call over the time limit and `-3` a
memory row. Every column is defined in `docs/result-columns.md`. `COMMIT_MAP.tsv` maps
older commit identifiers recorded in some result files to this repository's history.
`analysis/check_generated.py DIR` regenerates every table and figure and compares them
with `DIR`.

## Parameters

| Parameter | Value | Set by |
|---|---|---|
| `UUT` (threshold ratio) | per database, below | `src/common/Datasets.java` |
| `r_l` (`LUT_min = r_l * UUT`) | 0.80 on every database | `Datasets.java` |
| rescan rule | `joint` | `-Dadapt.trigger` |
| insertion charge of the rescan rule | `max_i A_i` (`item`); the inserted utility alone (`total`) in `Joint-rule+total-counter` | `-Dadapt.jointCounter` |
| rescan floor rule | break-even by explored nodes for `Pre-HUSPM-Joint` in the incremental scenarios, over the last 5 rescans (`Pre-HUSPM-Joint-be<n>`: the last n; `Pre-HUSPM-Joint-time`: by measured time); window `w = n` for `Pre-HUSPM-Joint-w<n>` (n = 1, 2, 3, 5, 10); fixed floor otherwise. The runner sets the rule of each variant; a check run by hand keeps the floor fixed without flags, and selects by time with `-Dadapt.floorRule=breakEven` alone | `-Dadapt.floorRule`, `-Dadapt.breakEvenCost`, `-Dadapt.breakEvenWindow`, `-Dadapt.floorWindow` |
| modification | one unit, mines at most once | `-Dadapt.mergeModification` |
| irrelevant item pruning | `once` per node | `-Dadapt.iip` |
| batches `K` | 100 (SC5: 100, 67, 50, 25) | `-Dbatch.count` |
| block size | 100 sequences, never across two batches | `-Dblock.size` |
| one-at-a-time child lists | above 100,000 sequences per node | `-Dadapt.singlePassCap` |
| seeds (SC6*) | 42, 1337, 2024, 31415, 271828 | `AutomatedExperimentRunner.SEEDS` |
| time limit | 120 min per call, 8 h per variant | `-Dtimeout.min`, `campaign.ps1 -CapSeconds` |
| memory guard | stop a variant when less than 10% of the heap is free before a batch | `AutomatedExperimentRunner` |
| static warm-up | before the first timed static mine of a JVM, untimed mines until two consecutive ones differ by less than 10%, at most 10, one over 10 s being enough | `-Dstatic.warmup` |
| live-set sampling | at least 20 ms apart, longer as the live set grows; short mines repeated until 5 samples or 120 s | `-Dmem.interval.ms`, `-Dmem.minSamples`, `-Dmem.repeatMaxMs` |
| JVM | Eclipse Temurin 25.0.4.1+1, `-Xmx48g -Xss64m` | `environment.lock.json`, `campaign.ps1` |
| machine | AMD Ryzen 9 9950X, 64 GB, Windows 11 | `results/machine/PC-THAI.json` |
| tie band | a time ratio inside the band of key `jit_tie_band` (`figures/campaign/paper_numbers.csv`) is a tie: the largest ratio between two variants that make the same search at every increment of SC2, and its reciprocal | `analysis/scenario_tables.py` (`jit_tie_band`) |

| Database | Sequences | `D_init` | Default UUT | Utilities |
|---|---:|---:|---:|---|
| SIGN | 730 | 230 | 0.065911 | generated |
| LEVIATHAN | 5,834 | 2,834 | 0.015530 | generated |
| FIFA | 20,450 | 10,450 | 0.059637 | generated |
| BIBLE | 36,369 | 21,369 | 0.022895 | generated |
| BMS1 | 59,601 | 39,601 | 0.013597 | generated |
| KOSARAK | 990,002 | 90,002 | 0.025000 | generated |
| C8T1S5I8N5K | 47,132 | 27,133 | 0.001132 | generated |
| TAFENG | 60,665 | 40,665 | 0.003557 | measured |
| DUNNHUMBY | 38,790 | 18,790 | 0.001464 | measured |

The first `D_init` sequences are mined first; the rest form the update stream. The four
threshold levels of SC1 and SC3, and the remaining settings, are listed in
`docs/experiments.md` and `docs/campaign-parameters.md`.

## Code paths not used by the measurements

`PreHUSPMAdaptiveAlgorithm` contains four paths that no measured run takes. Each is off by its
default value, and `campaign.ps1` passes none of the properties that turn them on.

| Path | Default | Used by |
|---|---|---|
| Candidate budget at a rescan (`mineWithBudget`): when a rescan exceeds the budget, `r_l` is raised by 0.05 and the database mined again | off (`-Dadapt.rescanBudget=0`, `-Dadapt.rescanMillis=0`) | the reference mine of `verify.DirectPathVerifier`, which looks for the target pattern of an adversarial operation and must not mine without bound; never by a variant |
| Adaptive band (`kappa`, `delta0`) of the rescan rules `iaumax`, `cub` and `swumax` | inactive under `joint` and under the tests of Pre-HUSPM (`pre_swumax`, `pre_tsu`), which keep the tracking of `joint` | the control rule `iaumax` of the correctness checks (`verify.MixedBudgetFuzz`, `verify.MixedBudgetProbe`, record `results/verify-joint/fuzz`), which shows that the checks detect an unsound rule; `cub` and `swumax` are kept for comparison and run in no record |
| Mining each batch for new patterns after a direct update (`mineNewPatternsPerBatch`) | `false` | nothing |
| Starting floor raised by the repetition of the database (`useDensityFloor`) | off (`-Dadapt.densityFloor`) | nothing |

The measured runs show that none of these paths was taken: every `run.log` reports the
configuration it ran with (`adapt.trigger=joint`, `adapt.iip=once`), and the column
`rescan_retries`, which counts the retries of the candidate budget, is 0 in every row of every
campaign tree.

## Layout

```
src/algorithms/   the method (PreHUSPMAdaptiveAlgorithm) and the baselines
src/common/       sequences, loader, database table, mixed-operation plans
src/verify/       correctness checks
src/experiments/  calibration and threshold tools
src/AutomatedExperimentRunner.java   scenario driver
analysis/         figures, tables, run records
docs/             protocol, parameters, result columns, figures
tafeng/           builds TAFENG from the public Ta-Feng file
examples/         a four-sequence database for the smoke test
```

## License

MIT for the code in this repository (`LICENSE`), all written by the authors: the baselines are
implemented from their papers, and `results/invariant-license-provenance/` compares every Java
source file with SPMF and with the code the HUSP-SP authors publish. No third-party code is included.
The repository does not hold the SPMF sequence files or the Ta-Feng file; `fetch-datasets` and
`tafeng/build_tafeng.py` download or read them and check them against pinned checksums, and the
databases keep the terms of their own release. Citation: `CITATION.cff`.
