# Single pass against one child at a time

`verify.ItemRemovalCheck random 2000 2` run twice on the same commit: `default/` with the default
`adapt.singlePassCap` (100000; every node of these small databases takes the single pass) and `lazy/`
with `-Dadapt.singlePassCap=0` (every node builds the lists of its extensions one at a time). The two
consoles are identical byte for byte: the same patterns and utilities (0 mismatches
against brute force in each of the three modes), the same explored nodes, candidates and removed items.
