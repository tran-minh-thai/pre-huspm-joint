# Run IDs and the names of the manuscript

The runs are named by run IDs (SC1 to SC11, SC6D, SC6B, SC8P, SC10H) in the code, in the result trees and
in the keys of `figures/campaign/paper_numbers*.csv`. The IDs follow the order in which the runs were
made. The manuscript groups the settings by what they measure, in five parts of its experiments section
(exactness, single mines, dynamic databases, parts of the method, choice of the lower threshold), and
prints names, never IDs. The names below are those of `analysis/experiment_labels.py`, which every table
generator uses.

| run ID | name in the text | short name in a table | part of the experiments |
|---|---|---|---|
| SC1 | mines of D_init | D_init | single mines |
| SC3 | mines of the whole database | whole | single mines |
| SC4 | the pre-large ratio r_l | | single mines |
| SC7 (one mine) | the miner without the node check or IPS | | single mines |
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
