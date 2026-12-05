#!/usr/bin/env bash
# Why SC11 uses one unit per occurrence and stops on 2011-09-30: the threshold probes of the
# ONLINERETAIL build, recorded. Pattern counts and candidate budgets only (no timing).
#   python3 analysis/record_run.py --out results-invariant/onlineretail-thresholds/<date> -- \
#       bash analysis/onlineretail_thresholds.sh <xlsx> <scratch dir> build
# Three builds of onlineretail/build_onlineretail.py into the scratch directory (not the repository):
#   default   SC11's database; its files must equal onlineretail/ONLINERETAIL.sha256 byte for byte,
#             which shows the probe options leave the default unchanged
#   units     every occurrence at its net units, up to 2011-09-30: D_init probed at and around the
#             thresholds where patterns appear, and at the lower threshold of the highest of them
#   november  one unit per occurrence, up to 2011-11-30: the state after the last day probed on the
#             grid of thresholds of the one-unit database
# experiments.ThresholdScan abandons a mine above its candidate budget (3,000,000,000, deterministic)
# or its wall-clock safety net (180 s); the console says which.
set -e
XLSX="$1"; S="$2"; BUILD="${3:-build}"; PY="${PY:-python3}"
J="$(cd "$BUILD" && pwd)"
ROOT="$(pwd)"
mkdir -p "$S"
shasum -a 256 "$XLSX"
for v in default units november; do
  mkdir -p "$S/$v/datasets"
  case $v in
    default)  extra=() ;;
    units)    extra=(--internal units) ;;
    november) extra=(--last-day 2011-11-30) ;;
  esac
  echo "=== build $v ${extra[*]}"
  "$PY" onlineretail/build_onlineretail.py --xlsx "$XLSX" --out-dir "$S/$v/datasets" "${extra[@]}" | tail -3
  (cd "$S/$v/datasets" && shasum -a 256 ONLINERETAIL_seq.txt ONLINERETAIL_eui.txt ONLINERETAIL_final_seq.txt)
done
echo "=== default build against onlineretail/ONLINERETAIL.sha256"
(cd "$S/default/datasets" && shasum -a 256 -c "$ROOT/onlineretail/ONLINERETAIL.sha256")
echo "=== units: D_init, one unit replaced by the net units (lower threshold of 0.014 is 0.0112)"
(cd "$S/units" && java -Xmx24g -Xss64m -cp "$J" experiments.ThresholdScan ONLINERETAIL --no-check \
     --grid 0.0112,0.012,0.013,0.014,0.015 --out "$S/units/out")
echo "=== november: the state after 2011-11-30, one unit per occurrence"
(cd "$S/november" && java -Xmx24g -Xss64m -cp "$J" experiments.ThresholdScan ONLINERETAIL --full --no-check \
     --grid 0.0045,0.005,0.0055,0.006,0.0065,0.007 --out "$S/november/out")
echo "=== default: the state after 2011-09-30 on the same grid (control)"
(cd "$S/default" && java -Xmx24g -Xss64m -cp "$J" experiments.ThresholdScan ONLINERETAIL --full --no-check \
     --grid 0.0045,0.005,0.0055,0.006,0.0065,0.007 --out "$S/default/out")
for v in units november default; do echo "--- $v"; cat "$S/$v/out"/thresholds-*.csv; done
