# Running the measurement campaign

How the campaign is run, which variants each scenario has, and what the variants of the proposal and
of remining cost. The costs are those measured on `PC-THAI` (AMD Ryzen 9 9950X, 64 GB, Eclipse
Temurin 25.0.4.1+1, `-Xmx48g`), the machine every result in `results/campaign` and `results/campaign-mem`
comes from.

## The command

    cd <repo>; git pull; .\fetch-datasets.ps1        # first time only
    .\campaign.ps1                                   # SC2, the default
    .\campaign.ps1 -Scenario SC1                     # and so on
    .\campaign.ps1 -List                             # what is left, without running anything

One JVM per variant. Each variant writes `CLAIM` while it runs and `DONE` when it finishes, both
committed and pushed, so several machines can run the same command and divide the work
without being told who does what. `DEFERRED` marks a variant set aside on purpose, with the
reason in the file; deleting the file requeues it. `EMPTY` marks a variant that ran and wrote no
rows, because the scenario has no such variant on that database; `-List` names it. A variant whose
directory is removed is queued again, which is how a variant is re-measured after a change to
the code it runs.

`campaign.ps1` checks the JVM against `environment.lock.json` (runtime version and vendor)
before it measures anything, and compiles `src/` once per invocation.

## Running it in sessions

    .\campaign.ps1 -Scenario SC2 -SessionHours 10

The loop stops taking new variants once the budget is spent, prints how many variants it finished
and how many are left, and exits. The same command later continues where it stopped: a variant
is the unit of progress, every finished variant is already committed and pushed, and a variant
interrupted mid-run leaves only its `CLAIM`, which is offered again after `CapSeconds` plus
an hour.

The session stops between variants, never inside one, so a session overruns by however long its
last variant takes, bounded by `CapSeconds`. Among the variants of the proposal and of remining, the
longest is FIFA/Remine-from-scratch in SC2 (see "What each scenario runs").

Several scenarios can share one sitting by chaining the commands; each takes its own
`-SessionHours` budget, so give the later ones a smaller budget to keep the sitting bounded.

## The memory campaign

    .\campaign.ps1 -Scenario SC1 -MemMode live -SessionHours 10

A separate campaign, run apart from the timing campaign. The runner forces a full collection
at every sample and reads the heap right after, so its runtimes are void and recorded as -3;
what it measures is the live set. It writes to its own tree, `results/campaign-mem`, with its
own `DONE` and `CLAIM` files and the same variants per scenario, so timing rows and memory rows
never share a directory. SC1 and SC2 are measured this way.

The sampling interval stretches with the size of the live set (see
`docs/result-columns.md`), and every row records how many samples it rests on in
`gc_forced`. In the incremental scenarios every row of a variant is read against one baseline
taken before the variant's algorithm exists, so `mem_retained_mb` is the state the algorithm holds
after each increment.

## Settled parameters

| parameter | value | why |
|---|---|---|
| JDK | Eclipse Temurin 25.0.4.1+1 | One exact build, pinned in `environment.lock.json` and checked by `campaign.ps1`, because runtimes from two JVMs do not belong in one table. The source compiles on JDK 17 or later. |
| heap | `-Xmx48g` (`-HeapGb`) | One ceiling for the whole campaign, since it decides how far a memory-bound variant gets; 48 GB leaves the operating system 16 GB of 64. |
| item ids | compacted on C8T1S5I8N5K only | Its 68,240 items carry ids up to 4,999,999 and every miner sizes per-item arrays by the largest id. Each id is replaced at load by its rank in the `_eui` file (`Datasets.compactItemIds`), which keeps the item order and so the patterns. The other eight databases are close to dense and are loaded as they are. |
| `D_init` | per database, `Datasets.Entry.dInitCount` | Yan et al. (2025), Table 16 (OD.Num), for the databases both studies use; KOSARAK takes their Kosarak10k split scaled by a hundred; C8T1S5I8N5K, TAFENG and DUNNHUMBY keep an incremental stream of about 20,000 sequences. |
| increments | `K = 100` | equal increments in SC2 and the SC7 incremental ablations. |
| `r_l` | 0.80 | On all nine databases; for KOSARAK settled by the calibration (`results/calibration`, rule 2). The proposal and Pre-HUSPM read the same value. |
| item removal | `once` | `-Dadapt.iip`; chosen by the calibration (`results/calibration`, rule 1): the two variants are within 2 percent of each other in total. |
| repeats | 1 per variant; replicates as separate variants | `-Repeat n` and `-SeedIndex k` measure a replicate in a fresh JVM, into `results/campaign-replicates/s<k>r<n>`. The runs of every variant are listed in `figures/campaign/table_replicate_layout.csv`; see `docs/experiments.md`, "Repetition". |
| `SUBSET_3` | SIGN, LEVIATHAN, C8T1S5I8N5K | Small and dense, medium, and a database with more than one item per event. Used by SC3, SC4 and SC5; the mixed streams (SC6, SC6D, SC6B) and the long streams add TAFENG and DUNNHUMBY (`MIXED_SETS`). |
| `C5_ABLATION_SET` | SIGN, C8T1S5I8N5K (BMS1 listed, filtered out by scope) | The databases of SC7's incremental ablations (block index and adaptive rescan). `Pre-HUSPM-Joint-rescan-every-batch` rescans every increment, so it costs a hundred full mines. |
| BMS1 | SC1 only | On the whole database 0.025 returns two patterns and 0.020 exceeds three billion candidates (`results/thresholds/bms1-whole`); its four levels lie below 0.020. |

## What each scenario runs

The variants measured on every database, with their runs, are listed in
`figures/campaign/table_replicate_layout.csv` (generated from the result trees); its rows of the
tree `timing` whose replicates include `s0r0` are the variants of the main campaign.

| scenario | databases | variants |
|---|---|---|
| SC1 | nine | the six static algorithms (`Pre-HUSPM-Joint`, `HUSP-ULL`, `HUSP-SP`, `USpan`, `IncUSP-Miner+`, `Pre-HUSPM`) and `Joint-miner@UUT` |
| SC2 | eight (not BMS1) | `Pre-HUSPM-Joint`, `Pre-HUSPM-Joint-fixed-threshold`, `Pre-HUSPM-Joint-time`, the window variants `Pre-HUSPM-Joint-w1`, `-w2`, `-w3`, `-w5`, `-w10`, the break-even windows `Pre-HUSPM-Joint-be1`, `-be2`, `-be3`, `-be10`, `-be20`, `Pre-HUSPM-SWUmax`, `Pre-HUSPM-TSU`, `IncUSP-Miner+`, `Remine-from-scratch`, `Remine-own-UUT`, their `-rebuild` variants, `Remine-HUSP-ULL`, `Remine-HUSP-SP`, `Joint-miner+SWUmax`, `Joint-miner+TSU`, `Joint-rule+PreHUSPM-tracking`, `Joint-miner+SWUmax+PreHUSPM-tracking`, `Joint-rule+min-floor`, `Joint-rule+plain-floor` |
| SC3 | SIGN, LEVIATHAN, C8T1S5I8N5K | as SC1 |
| SC4 | the same three | `Pre-HUSPM` and `Pre-HUSPM-Joint` |
| SC5 | the same three | the SC2 variants without the six `Joint-miner+...` and `Joint-rule+...` variants |
| SC6, SC6D, SC6B | the same three, TAFENG and DUNNHUMBY | `Pre-HUSPM-Joint`, `Pre-HUSPM-Joint-fixed-threshold`, `Pre-HUSPM-Joint-time`, the five `-be<n>` variants, `Remine-from-scratch`, `Remine-own-UUT`, their `-rebuild` variants, `Remine-HUSP-ULL`, `Remine-HUSP-SP`; in SC6 also `Joint-rule+min-floor` and `Joint-rule+plain-floor`; the five window variants on SIGN, LEVIATHAN and C8T1S5I8N5K |
| SC6, SC6D, SC6B, `-Tree campaign-total-counter` | the same five | `Pre-HUSPM-Joint-fixed-threshold` and `Joint-rule+total-counter`, side by side in one session, seeds 0 to 4 (`-SeedIndex`); read only by the total-counter keys |
| SC7 | eight (not BMS1); the incremental ablations on SIGN and C8T1S5I8N5K | `Pre-HUSPM-Joint`, `Pre-HUSPM-Joint-no-IUB`, `Pre-HUSPM-Joint-no-IPS`, `Pre-HUSPM`; `Pre-HUSPM-Joint-rescan-rule`, `Pre-HUSPM-Joint-rescan-every-batch`, `Pre-HUSPM-Joint-no-block-index` and the block sizes `Pre-HUSPM-Joint-bsz-1`, `-5`, `-10`, `-50`, `-200` |
| SC8, SC8P, SC9, SC10, SC10H | SIGN, LEVIATHAN, C8T1S5I8N5K, TAFENG, DUNNHUMBY (SC10H without SIGN) | `Pre-HUSPM-Joint`, `Pre-HUSPM-Joint-fixed-threshold`, `Pre-HUSPM-Joint-w5`, `Remine-from-scratch`, `Remine-own-UUT`, their `-rebuild` variants; in SC9 also `Pre-HUSPM-Joint-index-rebuild` |
| SC11 | ONLINERETAIL | the variants of the long streams and `Joint-rule+total-counter` |
| SC11, live memory | ONLINERETAIL | the same |
| SC1, live memory | nine | the six static algorithms; `Joint-miner@UUT` too in the sampled tree |
| SC2, live memory | eight | `Pre-HUSPM-Joint`, `Pre-HUSPM-Joint-fixed-threshold`, `Pre-HUSPM-Joint-time`, `Pre-HUSPM-Joint-w5`, `Pre-HUSPM-SWUmax`, `Pre-HUSPM-TSU`, `IncUSP-Miner+`, `Remine-from-scratch`, `Remine-own-UUT`, their `-rebuild` variants, `Joint-rule+PreHUSPM-tracking`, `Joint-miner+SWUmax+PreHUSPM-tracking`, `Joint-rule+min-floor`, `Joint-rule+plain-floor` |
| SC9, live memory | the five of the long streams | `Pre-HUSPM-Joint`, `Pre-HUSPM-Joint-index-rebuild` |
