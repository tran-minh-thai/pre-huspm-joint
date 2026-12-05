"""The names the manuscript gives the settings of the experiments, one place for every table generator.

The run IDs (SC1 to SC11, SC6D, SC6B, SC8P, SC10H) name the runs in the repository, in the trees under
results/ and in the keys; they follow the order in which the runs were made. The manuscript groups the
settings by what they measure and never prints a run ID (docs/experiment-labels.md). A generator that
prints a setting takes its name from here; analysis paper tools check that no run ID reaches the text.
"""

# run ID -> (name in the text, short name for a table row or column, or None when no table prints it)
LABELS = {
    "SC1": ("mines of $D_{\\mathrm{init}}$", "$D_{\\mathrm{init}}$"),
    "SC3": ("mines of the whole database", "whole"),
    "SC4": ("the pre-large ratio $r_\\ell$", None),
    "SC7-static": ("the miner without the node check or IPS", None),
    "SC2": ("insertion streams", None),
    "SC7-stream": ("the rule and the block index switched off; block sizes", None),
    "SC5": ("stream cuts", None),
    "SC6": ("short streams, insertion-heavy", "insertion-heavy"),
    "SC6D": ("short streams, deletion-heavy", "deletion-heavy"),
    "SC6B": ("short streams with a large deletion", "large deletion"),
    "SC8": ("long streams, uniform", "uniform"),
    "SC8P": ("long streams with a phase change", "phase change"),
    "SC9": ("long streams, alternating", "alternating"),
    "SC10": ("long streams with modifications in place", "in place"),
    "SC10H": ("long streams with heavy batches", "heavy batches"),
    "SC11": ("the retail log", "retail log"),
}


def short(run_id):
    """The short name of a setting for a table row; stops on a run ID without one."""
    name = LABELS[run_id][1]
    if name is None:
        raise KeyError(f"{run_id} has no short name for a table")
    return name


def name(run_id):
    return LABELS[run_id][0]
