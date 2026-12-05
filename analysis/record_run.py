#!/usr/bin/env python3
"""Run one command and keep what is needed to trust its output later.

    python3 analysis/record_run.py --out results/verify-joint/random -- \
        java -Xmx16g -Xss64m -cp build verify.DirectPathVerifier ALL --out results/verify-joint/random

Refuses to run from a working tree with uncommitted changes to src/: the commit hash written
next to the output would then describe code that did not run. Compiles src/ into build/
first (or into --build), so the classes that run are the classes of that commit.

Writes into --out:
    console.txt     everything the command printed
    run_meta.json   command, commit, source digest, JVM, OS, machine, start, end, exit code
"""
import argparse
import datetime
import hashlib
import json
import pathlib
import platform
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def digest_of(files):
    """sha256 over {posix path relative to the repository: bytes}, the same on every system: the paths
    sort as posix strings, case counted, and CRLF counts as LF (git checks the sources out with CRLF
    on Windows). For a tree whose files hold no CR this is the digest the files give on macOS."""
    h = hashlib.sha256()
    for rel in sorted(files):
        h.update(rel.encode())
        h.update(b"\0")
        h.update(files[rel].replace(b"\r\n", b"\n"))
    return h.hexdigest()


def source_files(root=ROOT):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in (root / "src").rglob("*.java")}


def source_digest(root=ROOT):
    files = source_files(root)
    return digest_of(files), len(files)


def legacy_source_digest(root=ROOT):
    """The digest record_run wrote up to 2026-12-05, kept to recognise those records: raw bytes and
    the order of sorted() on the platform's paths, so on Windows (CRLF, paths sorted without case) it
    differs from the macOS value for the same commit. Computed on the machine that wrote the record,
    it equals that record's source_sha256."""
    h = hashlib.sha256()
    files = sorted(p for p in (root / "src").rglob("*.java"))
    for p in files:
        h.update(p.relative_to(root).as_posix().encode())
        h.update(b"\0")
        h.update(p.read_bytes())
    return h.hexdigest()


def self_test():
    """digest_of is the same for a tree checked out with LF and with CRLF, and whatever the order the
    files are listed in (on Windows sorted() puts src/a/B.java after src/a/a.java); it changes when one
    byte of code changes, and differs from the raw-byte digest of the CRLF checkout."""
    lf = {"src/a/B.java": b"class B {\n}\n", "src/a/a.java": b"class a {\n  int x;\n}\n", "src/Z.java": b"class Z {}\n"}
    crlf = {k: v.replace(b"\n", b"\r\n") for k, v in lf.items()}
    windows_order = dict(sorted(crlf.items(), key=lambda kv: kv[0].lower()))
    changed = {**lf, "src/a/a.java": b"class a {\n  int y;\n}\n"}
    raw = hashlib.sha256()
    for rel in sorted(crlf):
        raw.update(rel.encode() + b"\0" + crlf[rel])
    cases = [
        ("LF and CRLF checkouts give one digest", digest_of(lf) == digest_of(crlf)),
        ("the order the files are listed in does not matter", digest_of(lf) == digest_of(windows_order)),
        ("one changed byte changes the digest", digest_of(lf) != digest_of(changed)),
        ("the raw bytes of the CRLF checkout give another digest", raw.hexdigest() != digest_of(crlf)),
    ]
    import shutil
    import tempfile
    d = pathlib.Path(tempfile.mkdtemp(prefix="record_run_test_"))
    try:
        for rel, b in lf.items():
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / rel).write_bytes(b)
        cases.append(("source_digest reads the tree as digest_of hashes it", source_digest(d) == (digest_of(lf), 3)))
        cases.append(("the legacy digest of an LF tree sorted as spelled is the new one", legacy_source_digest(d) == digest_of(lf)
                      or platform.system() == "Windows"))
    finally:
        shutil.rmtree(d)
    for name, ok in cases:
        print(f"  {'ok ' if ok else 'BAD'} {name}")
    print(f"self-test: {sum(ok for _, ok in cases)} of {len(cases)} cases as expected")
    return all(ok for _, ok in cases)


def main():
    if sys.argv[1:] == ["--self-test"]:
        sys.exit(0 if self_test() else 1)
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--build", default="build",
                    help="directory to compile into; give each concurrent run its own")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd and a.cmd[0] == "--" else a.cmd
    if not cmd:
        sys.exit("no command given")

    dirty = git("status", "--porcelain", "--", "src")
    if dirty:
        sys.exit("refusing to run: src/ has uncommitted changes\n" + dirty)

    build = ROOT / a.build
    build.mkdir(exist_ok=True)
    sources = [str(p) for p in sorted((ROOT / "src").rglob("*.java"))]
    subprocess.check_call(["javac", "-encoding", "UTF-8", "-nowarn", "-d", str(build), *sources],
                          cwd=ROOT, stderr=subprocess.DEVNULL)

    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    digest, nfiles = source_digest()
    java = subprocess.run(["java", "-version"], capture_output=True, text=True).stderr.splitlines()
    # The record names no directory of this machine: a build directory outside the repository
    # becomes "<build>", the repository root ".", the home directory "~" (counted in
    # path_substitutions), in the command and in console.txt alike.
    aliases = [(str(build.resolve()), "<build>")] if not build.resolve().is_relative_to(ROOT.resolve()) else []
    if str(build) != str(build.resolve()) and aliases:
        aliases.append((str(build), "<build>"))
    aliases += [(str(ROOT), "."), (str(pathlib.Path.home()), "~")]

    def scrub(text):
        n = 0
        for real, alias in aliases:
            n += text.count(real)
            text = text.replace(real, alias)
        return text, n

    command, subs = scrub(" ".join(cmd))
    meta = {
        "command": command,
        "path_substitutions": subs,
        "build_dir": a.build if not aliases or aliases[0][1] != "<build>" else "<build>",
        "git_commit": git("rev-parse", "HEAD"),
        "tree": "clean" if not git("status", "--porcelain") else "src clean, other files modified",
        "source_sha256": digest,
        "source_sha256_rule": "posix paths sorted with case, CRLF read as LF (record_run.digest_of)",
        "source_files": nfiles,
        "java": java[0] if java else "",
        "os": f"{platform.system()} {platform.release()} ({platform.platform()})",
        "machine": platform.node(),
        "role": "correctness check: counters only, no timings",
        "start": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    with open(out / "console.txt", "w", encoding="utf-8", newline="\n") as f:
        p = subprocess.run(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT)
    console = out / "console.txt"
    text, n = scrub(console.read_text(encoding="utf-8", errors="replace"))
    console.write_text(text, encoding="utf-8", newline="\n")
    meta["path_substitutions"] += n
    meta["end"] = datetime.datetime.now().isoformat(timespec="seconds")
    meta["exit_code"] = p.returncode
    with open(out / "run_meta.json", "w", encoding="utf-8", newline="\n") as f:
        json.dump(meta, f, indent=2)
        f.write("\n")
    print(f"exit {p.returncode}; {out.relative_to(ROOT).as_posix()}/console.txt")
    sys.exit(p.returncode)


if __name__ == "__main__":
    main()
