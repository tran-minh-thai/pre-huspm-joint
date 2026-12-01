# Quantified sentences without a table cell, and the value ranges of the databases

`analysis/claim_checks_2026_12.py` recomputes, from the stored tables and records at the commit of
`run_meta.json`, twelve sentences of the manuscript that state "every", "all", "no" or a ratio without
a table cell behind them, and the ranges of the quantities and external utilities of every database.

- `console.txt`: each check with its verdict, the numbers it compared and the number of comparisons.
  12 of 12 sentences hold; every quantity and every external utility is positive.
- `self_test.txt`: one change per check that makes its sentence false; 12 of 12 changes caught.

Ties use the A/A band 0.911 to 1.098 (`results-invariant/aa-band`). The class column `cls` of
`figures/campaign/table_comparison_classes.csv` uses a different rule; the sentences rest on the
`classes_aa_*` keys, which this tool reads.

DUNNHUMBY keeps two products of the commodity FUEL (department KIOSK-GAS), which is not the commodity
COUPON/MISC ITEMS that `dunnhumby/build_dunnhumby.py` drops. Their 6 occurrences carry QUANTITY values
of 10,393 to 30,080, which are not counts of units; every other quantity of DUNNHUMBY is at most 90.
