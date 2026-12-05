#!/usr/bin/env python3
"""Run the correctness records again, with their own commands, on the code of HEAD.

    python3 analysis/rerun_records.py --tree results/verify-joint/exact-arithmetic-2026-11-26 \
        [--max-hours 1.0 | --min-hours 1.0] [--only NAME,...] [--list]

The records are those of the "Records read" table of results/verify-joint/README.md, the ones
the paper's numbers are read from. For each, the command stored in its run_meta.json is run again
through analysis/record_run.py, with three changes and no other:
    * every path results/verify-joint/<record> of a record in the table becomes <tree>/<record>,
      so outputs, and the inputs of the check-* records, are the records of the new tree;
    * every class path (-cp DIR) becomes the build directory of this run, compiled from HEAD;
    * a leading ~ becomes the home directory.
    * every arm of -Dalgo.only that carries an old name of the proposal's arms (docs/arm-names.md)
      takes its new name for the scenarios of the command (rename_arms.new_name); the runner
      leaves out an arm it does not know, so an old name would drop the arm without an error.
The rewritten command is printed before it runs, and record_run stores it in the new record.

--max-hours / --min-hours select by the duration of the old record, so that the short ones can
run on one machine and the long ones on another. A record that already has a run_meta.json with
exit code 0 and the source digest of the working tree (record_run.source_digest, or the legacy
digest of records written before 2026-12-05, recomputed on this machine) is skipped (the same src/, whatever the
commit), so that running the same command again continues, on this machine or another one.
A record is also audited against the old one (audit): a failed operation the old run did not have
(a line "] EXC:" or "] FAILED after" in console.txt), or fewer comparisons in the lines
"... N comparisons ...", writes AUDIT_FAILED.txt in the new record and counts as a failure, since
the runner records a failed operation and goes on with exit code 0. A record with that file is not
skipped. --audit audits every record of the tree and runs nothing.
A check-* record runs after the records it reads, and only when they are in the new tree;
--exclude-checks leaves them out (they read the other records and run in seconds).

Portability: a command that started with python3 or with a virtual environment's python runs with
the interpreter of this script; a bash -c command runs with the bash of Git for Windows on Windows
(found from git --exec-path), so that the WSL launcher is never taken for it.
"""
import argparse
import datetime
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
VERIFY = "results/verify-joint"


def records():
    text = (ROOT / VERIFY / "README.md").read_text(encoding="utf-8").split("## Records read", 1)[1]
    out = []
    for line in text.splitlines():
        if line.startswith("|") and "---" not in line:
            cell = line.split("|")[2].strip()
            if cell and cell != "record read":
                out.append(cell)
    if not out:
        sys.exit("no record found in the Records read table of " + VERIFY + "/README.md")
    return out


def meta(rec):
    return json.loads((ROOT / VERIFY / rec / "run_meta.json").read_text(encoding="utf-8"))


def hours(m):
    return (datetime.datetime.fromisoformat(m["end"]) - datetime.datetime.fromisoformat(m["start"])).total_seconds() / 3600


def rewrite(command, recs, tree, build):
    c = command
    for r in sorted(recs, key=len, reverse=True):
        c = re.sub(re.escape(f"{VERIFY}/{r}") + r"(?=[/\s]|$)", f"{tree}/{r}", c)
    # a path to a record outside the table whose name is the last part of a record in the table (the
    # check-* records read husps-mixed-break-even-nodes, the table holds initial-cycle-.../husps-mixed-...)
    by_leaf = {}
    for r in recs:
        by_leaf.setdefault(os.path.basename(r), []).append(r)
    def leaf(m):
        x = m.group(1)
        if x in recs or len(by_leaf.get(x, [])) != 1:
            return m.group(0)
        return f"{tree}/{by_leaf[x][0]}"
    c = re.sub(re.escape(VERIFY) + r"/([^\s/]+)(?=[/\s]|$)", leaf, c)
    c = re.sub(r"-cp \S+", f"-cp {build}", c)
    c = rename_algo_only(c)
    if c.startswith("bash -c "):
        return c, [bash(), "-c", c[len("bash -c "):]]
    argv = shlex.split(c)
    if argv[0] == "python3" or re.search(r"[/\\]\.?venvs?[/\\].*python[0-9.]*$", argv[0]):
        argv[0] = sys.executable
        c = " ".join(["python", *argv[1:]])
    return c, argv


def rename_algo_only(command):
    """The command with the old arm names of -Dalgo.only replaced by the new ones of its scenarios."""
    import rename_arms
    scenarios = re.findall(r"(?<![\w=/.-])(SC\d+[A-Z]?)(?![\w/.-])", command.split("AutomatedExperimentRunner", 1)[-1])
    def arms(m):
        out = []
        for a in m.group(1).split(","):
            new = {rename_arms.new_name(s, a) for s in scenarios} - {None}
            if len(new) > 1:
                sys.exit(f"arm {a} has different new names in the scenarios {scenarios}: {sorted(new)}")
            if new:
                print(f"   arm {a} -> {next(iter(new))} (old name, scenarios {' '.join(scenarios)})", flush=True)
            out.append(next(iter(new)) if new else a)
        return "-Dalgo.only=" + ",".join(out)
    return re.sub(r"-Dalgo\.only=(\S+)", arms, command)


def self_test():
    """The two records that name old arms, through rewrite(), and three cases that must be left or refused."""
    ok = True
    def check(name, got, want):
        nonlocal ok
        good = got == want
        ok &= good
        print(f"  {name}: {'ok' if good else 'WRONG'}\n    got  {got}\n    want {want}")
    for r, want in (("husps-mixed", "-Dalgo.only=Pre-HUSPM-Joint-fixed-threshold,Remine-from-scratch,Remine-HUSP-ULL,"
                     "Remine-HUSP-SP,Pre-HUSPM-Joint,Remine-own-UUT,Joint-rule+plain-floor,Joint-rule+min-floor"),
                    ("husps-sc2", "-Dalgo.only=Pre-HUSPM-Joint-fixed-threshold,Remine-HUSP-ULL,Remine-HUSP-SP,"
                     "Remine-own-UUT,Pre-HUSPM-Joint,Joint-miner+SWUmax,Joint-miner+TSU,Joint-rule+PreHUSPM-tracking,"
                     "Joint-miner+SWUmax+PreHUSPM-tracking,Joint-rule+plain-floor,Joint-rule+min-floor")):
        got = re.search(r"-Dalgo\.only=\S+", rewrite(meta(r)["command"], records(), "t", "b")[0]).group(0)
        check(r, got, want)
    keep = "java -cp b -Dalgo.only=Pre-HUSPM-Joint-w5,Remine-own-UUT AutomatedExperimentRunner SC2"
    check("new names left as they are", rename_algo_only(keep), keep)
    check("static scenario", rename_algo_only("java -Dalgo.only=Adaptive-Full AutomatedExperimentRunner SC1"),
          "java -Dalgo.only=Pre-HUSPM-Joint AutomatedExperimentRunner SC1")
    try:
        rename_algo_only("java -Dalgo.only=Adaptive-Full AutomatedExperimentRunner SC1 SC2")
        check("two meanings refused", "accepted", "refused")
    except SystemExit:
        check("two meanings refused", "refused", "refused")
    # no record left with an old arm name after the rewrite
    left = [r for r in records() if re.search(r"Adaptive-(Full|FloorSelect)|proposed_",
                                               rewrite(meta(r)["command"], records(), "t", "b")[0])]
    check(f"records with an old name after the rewrite (of {len(records())})", left, [])
    print("self-test:", "pass" if ok else "FAIL")
    return ok


FAILED_OP = re.compile(r"\] (?:EXC:|FAILED after)")
COMPARISONS = re.compile(r"\b(\d+) comparisons\b")


def console_counts(d):
    """(failed operations, comparisons) in d/console.txt, or None when there is no console.txt."""
    f = d / "console.txt"
    if not f.exists():
        return None
    text = f.read_text(encoding="utf-8", errors="replace")
    return len(FAILED_OP.findall(text)), sum(int(x) for x in COMPARISONS.findall(text))


def audit(old, new):
    """Problems of the new record against the old one, as sentences; empty when none."""
    o, n = console_counts(old), console_counts(new)
    if n is None:
        return [f"{new}/console.txt is missing"]
    if o is None:
        return [f"{old}/console.txt is missing: nothing to audit against"]
    out = []
    if n[0] > o[0]:
        out.append(f"{n[0]} failed operations (EXC: or FAILED after) against {o[0]} in the old record")
    if n[1] < o[1]:
        out.append(f"{n[1]} comparisons against {o[1]} in the old record")
    return out


def write_audit(out, problems):
    f = out / "AUDIT_FAILED.txt"
    if problems:
        f.write_text("\n".join(problems) + "\n", encoding="utf-8", newline="\n")
    elif f.exists():
        f.unlink()


def bash():
    if os.name == "nt":
        core = pathlib.Path(subprocess.check_output(["git", "--exec-path"], text=True).strip())
        for b in (core.parents[2] / "bin" / "bash.exe", core.parents[1] / "bin" / "bash.exe"):
            if b.exists():
                return str(b)
        sys.exit(f"no bash of Git for Windows next to {core}")
    b = shutil.which("bash")
    if not b:
        sys.exit("bash not found")
    return b


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree")
    ap.add_argument("--self-test", action="store_true", help="check the rewrite of old arm names, run nothing")
    ap.add_argument("--max-hours", type=float)
    ap.add_argument("--min-hours", type=float)
    ap.add_argument("--only", help="comma-separated record names")
    ap.add_argument("--build", default=None, help="build directory (default: build-rerun)")
    ap.add_argument("--list", action="store_true", help="print the selection and the commands, run nothing")
    ap.add_argument("--exclude-checks", action="store_true", help="leave out the check-* records")
    ap.add_argument("--names", action="store_true", help="print the names of the selection in run order, one per line")
    ap.add_argument("--audit", action="store_true", help="audit every record of the tree against the old one, run nothing")
    a = ap.parse_args()
    sys.path.insert(0, str(ROOT / "analysis"))
    if a.self_test:
        sys.exit(0 if self_test() else 1)
    if not a.tree:
        ap.error("--tree is required")
    tree = a.tree.rstrip("/")
    recs = records()
    sys.path.insert(0, str(ROOT / "analysis"))
    import record_run
    # a record written before the digest became system-independent carries the legacy value, which
    # this machine reproduces for the records it wrote itself
    digests = {record_run.source_digest()[0], record_run.legacy_source_digest()}
    build = a.build or "build-rerun"

    chosen = []
    for r in recs:
        m = meta(r)
        h = hours(m)
        if a.only and r not in a.only.split(","):
            continue
        if a.exclude_checks and os.path.basename(r).startswith("check-"):
            continue
        if a.max_hours is not None and h > a.max_hours:
            continue
        if a.min_hours is not None and h <= a.min_hours:
            continue
        chosen.append((r, h, m["command"]))
    # check-* records read other records: run them last, and only when what they read is in the tree
    # and the others shortest first, by the duration of the old record, so that a failure shows early
    chosen.sort(key=lambda x: (os.path.basename(x[0]).startswith("check-"), x[1]))

    if a.names:
        for r, _, _ in chosen:
            print(r)
        return
    if a.audit:
        audited = bad = absent = 0
        for r, _, _ in chosen:
            out = ROOT / tree / r
            if not (out / "run_meta.json").exists():
                absent += 1
                continue
            audited += 1
            problems = audit(ROOT / VERIFY / r, out)
            if problems:
                bad += 1
                print(f"AUDIT {r}: " + "; ".join(problems))
        print(f"audited {audited} records of the tree ({absent} of the selection not in it yet); {bad} with a problem")
        sys.exit(1 if bad else 0)
    done = failed = skipped = 0
    for r, h, command in chosen:
        new, argv = rewrite(command, recs, tree, build)
        out = ROOT / tree / r
        reads = [x for x in recs if x != r and re.search(re.escape(f"{tree}/{x}") + r"(?=[/\s]|$)", new)]
        print(f"== {r}  (old record {h:.2f} h)\n   {new}", flush=True)
        if a.list:
            continue
        mf = out / "run_meta.json"
        if mf.exists():
            mm = json.loads(mf.read_text(encoding="utf-8"))
            if mm.get("exit_code") == 0 and mm.get("source_sha256") in digests and not (out / "AUDIT_FAILED.txt").exists():
                print("   already recorded on this src/ with exit 0: skipped", flush=True)
                skipped += 1
                continue
        missing = [x for x in reads if not (ROOT / tree / x / "run_meta.json").exists()]
        if missing:
            print(f"   reads {missing}, not in the tree yet: skipped", flush=True)
            skipped += 1
            continue
        p = subprocess.run([sys.executable, "analysis/record_run.py", "--out", f"{tree}/{r}", "--build", build,
                            "--", *argv], cwd=ROOT)
        problems = audit(ROOT / VERIFY / r, out)
        write_audit(out, problems)
        if p.returncode == 0 and not problems:
            done += 1
        else:
            failed += 1
            print(f"   exit {p.returncode}" + "".join(f"\n   AUDIT {x}" for x in problems), flush=True)
    print(f"selected {len(chosen)} of {len(recs)} records; ran {done} with exit 0 and a clean audit, {failed} failed, "
          f"{skipped} skipped")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
