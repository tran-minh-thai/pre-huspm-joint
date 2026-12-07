# Figures and tables - `analysis/make_figures.py`

    python3 analysis/make_figures.py

Reads the campaign results and writes vector PDFs, CSV and LaTeX tables to
`figures/campaign/`. Needs `pandas`, `numpy` and `matplotlib` (`analysis/requirements.txt`).
The environment variables `HUSP_DATA_DIR` and `HUSP_OUT_DIR` override the input directory
(`results/`) and the output directory.

## What it reads

- `results/campaign/<SC>/<DATABASE>/<ARM>/*.csv` for runtimes and counters.
- `results/campaign-mem/<SC>/<DATABASE>/<ARM>/*.csv` for memory: the live set
  (`mem_live_mb`) and the state held after each increment (`mem_retained_mb`). The SC1 live
  set is read from `results/campaign-mem-sampled/SC1/` instead (`docs/experiments.md`).
- `results/campaign-replicates/` for the replicate tables, together with the main tree.
- `src/common/Datasets.java` for each database's default threshold, `D_init` and sweep.
  The script has no table of its own, so a threshold changed there is picked up here.
- `results/machine/<host>.json` and `environment.lock.json` for the platform sentence.

The remining rivals `Remine-from-scratch` and `Remine-own-UUT` are read from the variants that rebuild their
per-sequence data inside the clock, `Remine-from-scratch-rebuild` and `Remine-own-UUT-rebuild`
(`RIVAL_SOURCE`; `docs/experiments.md` gives the two analyses that keep the variants without the suffix).

A variant is read only when its directory holds `DONE`. A `DEFERRED` variant keeps a partial CSV and
is left out; the figures name it under the panels instead.

Every row is classified from its `op_type` suffix, then its runtime: `OK`, `OT` (`_OT` or
runtime -2), `OOM` (`_OOM`), `Fail` (`_FAILED` or runtime -1), `MemSkip` (`_BUDGET`) and `Skip`
(`_SKIPPED_POISONED`: not run after an earlier failure of the same variant or a refusal by the
memory guard). A runtime of -3 is a completed run of the memory campaign, whose time is void.
A configuration that did not finish is marked with its outcome on the figure and left out of
every sum.

## Style

Every figure follows the artwork rules of Data Mining and Knowledge Discovery: drawn at the
journal's figure width of 119 mm (the journal prints at 155 x 235 mm), at most 195 mm high,
Arial at 9 pt (8 pt only where a legend would not fit otherwise), lines of at least 0.3 pt,
fonts embedded. `save()` refuses a figure larger than 119 x 195 mm.
Multi-panel figures use a grid of three equal columns, one legend placed where no data is drawn (in the empty grid cells when there are any, else inside a panel where a measured check finds no point, segment or bar under it, else above the panels), panel names
under the axes as "(a) NAME", and the y label on the first column of each row; a two-panel figure
is centred and keeps the full width. Each method has one style in every figure, read from one table, `SERIES_STYLE` in
`make_figures.py` (colour, marker, dash pattern, bar texture):

| series | colour | marker | texture |
|---|---|---|---|
| Pre-HUSPM-Joint | `#D62728` red | star | `\|\|\|\|` |
| Pre-HUSPM, Pre-HUSPM-SWUmax | `#1F77B4` blue | diamond | `....` |
| Pre-HUSPM-TSU | `#B8860B` dark goldenrod | plus (filled) | `----` |
| IncUSP-Miner+ | `#2CA02C` green | triangle up | `xxxx` |
| Remine-from-scratch | `#000000` black | x | `++` |
| Remine-own-UUT (Remine-UUT) | `#E7298A` pink | plus | `oo` |
| HUSP-ULL | `#7B3294` purple | square | `////` |
| HUSP-SP | `#8C564B` brown | triangle down | `\\\\` |
| USpan | `#01665E` dark teal | circle | none |

The colours are dark and of distinct hues: every two of the nine differ by a CIE76 distance of at
least 44.8 (Pre-HUSPM against USpan, the closest pair; 51.9 among the six incremental series), and
each has a contrast ratio of at least 3.2 against white. Series that are not methods (variants,
stream cuts, databases) take `SERIES_COLORS` in drawing order, starting with the proposal's colour. In the ablation
figure the full variant is the proposal and keeps its texture; rescanning at every increment takes `**`,
a texture no method uses.
Nothing is filled: markers are hollow, bars are white with a coloured outline and texture, and every
series keeps its own dash pattern and marker, so a black-and-white print still reads.

## Figures (`main()`)

| file | scenario | content |
|---|---|---|
| `fig_scalability_runtime_ms.pdf` | SC3 | runtime against UUT, six algorithms, SIGN / LEVIATHAN / C8T1S5I8N5K |
| `fig_scalability_explored_nodes.pdf` | SC3 | explored nodes against UUT, same panels; a node counts when its candidate extensions are scanned, so the proposal's root items stopped at once by its node bound are subtracted (`results/invariant-root-items`, `docs/result-columns.md`) |
| `fig_incremental_cumulative.pdf` | SC2 | cumulative runtime over the 100 increments (initial mine excluded), six variants (Remine-UUT, the variant `Remine-own-UUT` read from its rebuild variant, among them), the SC2 databases; a curve that stops early ends in a cross, and variants with no curve are named under the panels |
| `fig_C5_ablation.pdf` | SC7 | runtime summed over the 100 increments and number of rescans, adaptive rescan decision against a rescan at every increment, SIGN and C8T1S5I8N5K |
| `fig_block_size.pdf` | SC7 | against the block size `B_sz` (the default marked): (a) sequences read on the increments without a rescan, (b) their time, (c) the time of the whole stream; SIGN and C8T1S5I8N5K |
| `fig_sl_sensitivity_prelarge_count.pdf` | SC4 | pre-large set size against `r_l`, Pre-HUSPM and the proposal, SIGN / LEVIATHAN / C8T1S5I8N5K |
| `fig_batch_ratio.pdf` | SC5 | the proposal's runtime over Remine-UUT's (its closest competitor in every cell), summed over the increments of the mean run, against K, one line per strategy; below one the proposal is faster; the two thin dashed lines bound the tie band (`jit_tie_band`) |
| `fig_memory_static.pdf` | memory SC1 | live set at each database's default threshold, six algorithms, the SC1 databases; a live set read as 0 MB (below the column's 1 MB resolution) is drawn at 1 MB |
| `fig_memory_incremental.pdf` | memory SC2 | state held after each increment (`mem_retained_mb`), the six variants of `fig_incremental_cumulative.pdf`, the SC2 databases |

`main_all()` adds `fig_scalability_SC1_runtime_ms.pdf` and
`fig_scalability_SC1_explored_nodes.pdf` (SC1 on all its databases) and
`fig_sl_sensitivity_runtime_ms.pdf` (SC4 runtime against `r_l`).

## Tables

| file | content |
|---|---|
| `table_SC1_summary.csv` | SC1 at the default threshold: runtime, live set, explored nodes, patterns and status per algorithm |
| `table_SC1_speedup.csv` | each algorithm's runtime over the proposal's, per database |
| `table_SC1_memory_ratios.csv` | SC1 live set, each baseline over the proposal: geometric mean over the cells where both completed, at all four thresholds and at the default one, with the cells left out and why |
| `table_SC1_runtime_replicates.csv`, `table_SC1_runtime.tex` | SC1 runtime at the default threshold over the replicates: n, mean, sample standard deviation, minimum, maximum, replicates that did not finish. The table has the six algorithms and, in its last column, `Joint-miner@UUT` (Miner-UUT), the proposal's miner with its cutoff at UUT; the lowest mean of each row, over all seven columns, is in bold |
| `table_static_joint_miner_uut.csv` | SC1 and SC3 per database and threshold, `Joint-miner@UUT` against HUSP-ULL and HUSP-SP at the same cutoff: runtime over the runs (mean, deviation, min, max), HUSP count against HUSP-ULL's, explored nodes with and without the root items stopped at once, the SC1 live set, each rival's runtime, nodes and live set over the miner's with the separation of the runs, and the proposal at r_l * UUT over the miner |
| `table_PreHUSPM_fidelity.csv`, `table_PreHUSPM_fidelity_increments.csv` | the reimplemented Pre-HUSPM (SWUmax and TSU) in the setting of its paper on SPMF's files with utilities (`results/campaign/FIDELITY`): per database and variant the rescans and the final cumulative time, TSU over SWUmax; per increment the rescan flags and cumulative times of both |
| `table_SC2_totals.csv` | SC2 per variant: increments completed, seconds over them, rescans, first failure |
| `table_SC2_operating_region.csv` | SC2, the proposal's rescan test per database: `iau_max / sft_val` median, minimum and maximum, increments within the budget, rescans, and a check that the rescans equal the increments above 1; alpha = 1 / `iau_tightness` at the decisions (median, minimum, maximum, increments with alpha <= UUT), alpha over the whole insertion stream and a check against `results/invariant-insertion-alpha`; the budget factor (1 - UUT) / (alpha - UUT) and the rescans of Pre-HUSPM-TSU and Pre-HUSPM-SWUmax beside the proposal's, read against the prediction registered in `make_figures.rescan_hypothesis` |
| `table_SC2_replicates.csv` | SC2 runtime summed over the increments, spread over the replicates, per database and variant that has replicates |
| `table_SC2_runtime.tex` | the SC2 runtime table in two parts: the incremental methods, then remining after every operation (the proposal printed in both); the lowest time of a row, over all nine variants, in bold |
| `table_SC6_seeds.csv`, `table_SC6_seed_summary.csv` | SC6 per database and seed: the proposal's and remining's time over the twenty operations, their ratio, and whether every pattern count agreed; then the ratio's spread over the seeds |
| `table_SC7_static.csv`, `table_SC7_ablation.tex` | SC7 on one mine: full, IUB off, Pre-HUSPM - runtime, explored nodes, IUB cuts |
| `table_SC7_incremental.csv` | SC7 over the increments: full, adaptive rescan off, block index off - increments completed, runtime, rescans, `blocks_read` summed, mean pre-large set, final pattern count |
| `table_SC2_window.csv`, `table_SC2_window.tex` | the rescan floor selection at `w` in {1, 2, 3, 5, 10} in SC2 (the variants `Pre-HUSPM-Joint-w<n>`; w = 5 is the comparison variant of the method's break-even rule): per database the time (mean, deviation, runs), the rescans and those mined at UUT, the time over the fixed floor and over the fastest competitor of the SC2 and remining tables, and whether the runs separate. The LaTeX table prints the time over the fixed floor with the rescans at UUT |
| `table_SC2_window_loo.csv` | for each SC2 database, the window `analysis/window_rule.py` picks on the other streams, and the database's result at that window |
| `table_SC5_window.csv`, `table_SC6_window.csv` | the same windows in SC5 (per cell: time over the fixed floor, against the fastest competitor) and in SC6, SC6D and SC6B (the stream's time over remining's and over the fixed floor's, averaged over the seeds; the deletions right after a mine at UUT) |
| `table_datasets.csv`, `table_databases.tex` | the database table: sequences, items that occur, the largest item identifier, average length, elements per sequence, items per element and total utility, counted on the data files (`results/invariant-database-stats`, `analysis/database_stats.py`), with `D_init` and the default UUT of `common.Datasets`; the LaTeX table adds the four thresholds of SC1 and SC3 (`table_thresholds.csv`), the second of which is the default |
| `table_status_summary.csv` | rows per outcome for every tree, scenario and database |
| `table_verification_records.csv` | for every correctness check, the record it is read from: a check that was run again after the code changed keeps its earlier record, and the newest finished one is read (`analysis/verify_records.py`, the generations under `results/verify-joint/`), with its commit, the day it ended and its exit code. A check that did not finish gives its status and no count |
| `table_agreement_mixed.csv` | SC6, SC6D and SC6B: the operations after which the method and `Remine-from-scratch` report the same number of patterns, over every seed and run |
| `platform.tex` | one sentence describing the measurement platform, generated from the machine record and `environment.lock.json`; not written when the `DONE` files name more than one host or the host has no record |

Keys that are not read from a result file: `check_rival_rebuild_*` (the comparison of
`analysis/check_rival_rebuild.py`, run when the keys are written), `session_drift_*` (the record
`results-invariant/session-drift/2026-11-06`; the drift factor used by the analyses must equal it or
the generation stops), `<table>_table_runs` (the runs behind the means of a table whose caption does
not state them) and `DATA_*` (the addresses and the release that the data availability statement
cites, stated once in `analysis/data_availability.json`).

Two scripts outside `main_all()` write into the same directory; run them after it, since
`analysis/long_streams.py` reads the tie band from `paper_numbers.csv`:

| Script | Files | Content |
|---|---|---|
| `analysis/long_streams.py` | `table_long_streams.csv`, `table_long_index.csv`, `paper_numbers_long.csv` | the long streams SC8, SC8P, SC9, SC10 and SC10H: time per variant summed over the seeds, the ratio of the method to every other variant (on DUNNHUMBY inside each repeat the two variants share a session in), the block index along the stream |
| `analysis/floor_gap.py` | `table_floor_gap.csv`, `table_floor_absorption.csv`, `paper_numbers_floor_gap.csv` | the method against its fixed-threshold version, operation by operation: the time difference of every stream split by what the two variants did at each operation (the same mine, the method's mine at the threshold, the method mining where the fixed version updates directly), and, from the counters, how many operations a rescan at the lower threshold absorbs next to the break-even of the rule |
| `analysis/loo_summary.py` | `table_loo_summary.csv`, `paper_numbers_loo.csv` | leave-one-database-out check of the summary table: for every timed row whose ratio is a geometric mean over two or more databases, the geometric mean with each database left out, and whether every such value keeps the class of the full value under the tie band; reads the unrounded points `table_summary_points.csv`, `table_total_counter_long_points.csv` and `table_all_threshold.csv`, so it runs after `scenario_tables` and `analysis/all_threshold.py` |

The scenario READMEs under `results/campaign/<SC>/` and `results/campaign-mem/<SC>/` explain
each result. `analysis/scenario_readmes.py` regenerates the READMEs of SC2, SC5, SC6,
SC7 and the SC2 memory campaign from the result files.
