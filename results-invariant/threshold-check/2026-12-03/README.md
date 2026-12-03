# Threshold check, 2026-12-03

experiments.ThresholdCheck replays the checks of experiments.ThresholdScan on the thresholds in use (common.Datasets),
with the probe of ThresholdScan (3,000,000,000 candidates, 180 s per probe). Header: run_meta.txt; rows: check.csv; output: check.log.

- level: 40 of 40 thresholds return a pattern count within max(1, 10% of the target) on D_init.
- cost gate (a probe at r_l times the lowest threshold): passes on D_init for all ten databases; on the whole database for all but BMS1 (abandoned at the time limit).
- trajectory gate: passes for all but BMS1 (whole database abandoned at the time limit). BMS1 is measured on D_init only.
- the default threshold is the second of the four for all ten databases.

Pattern counts and the candidate budget do not depend on the machine. Times are of the development machine; the longest probe that passed took 30.9 s (KOSARAK, whole database), far below the 180 s limit.
