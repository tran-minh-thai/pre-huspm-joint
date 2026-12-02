# Quantified-sentence checks, third round: the node check

The same tool as `../2026-12-01-sc8p/`, with one more sentence: the node check of the miner stops only
root items. For every finished SC1 and SC3 run of Pre-HUSPM-Joint and Joint-miner@UUT, the stop count the
Java miner records (`pruned_iub`, every depth) is compared with the root items stopped, computed from the
definitions by `analysis/root_items.py` (`results/invariant-root-items/root_items.csv`).

- `console.txt`: 13 of 13 sentences hold; the node-check counts agree on 288 of 288 runs.
- `self_test.txt`: 14 of 14 changes caught (one change per sentence, plus a second one for the long streams).
