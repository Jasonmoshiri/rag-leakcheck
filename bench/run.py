"""Benchmark: does the harness find what the bundled system leaks, and put it on the right path?

The bundled search system records, for every answer, which documents it put in it and through which
channel, and can say which leak paths explain each one. The harness never sees that record. This script
grades the harness against it:

1. three setups (naive, prefiltered, reference) on the six paths;
2. each of the eight flaws on its own: is it caught, and on its own path only;
3. every leak the system's record shows: did the harness catch it, on a path that explains it, and did
   it report anything the record does not show (false alarms);
4. the same checks on other company seeds;
5. the example shim in examples/command_adapter.py, through the command transport.

    python bench/run.py            # 3 company seeds, full plan; writes docs/results.md
    python bench/run.py --quick    # 1 seed, quick plan; prints only (CI)

Exits 1 if the reference leaks, a flaw is not caught on its path, or there is a false alarm.
"""

from __future__ import annotations

import argparse
import platform
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from rag_leakcheck import FLAWS, FULL, PATHS, QUICK, Harness, SearchSystem, __version__, build_company  # noqa: E402
from rag_leakcheck.adapters import Command, InProcess  # noqa: E402

SHORT = {"retrieval": "retrieval", "revocation": "revocation", "cache": "cache", "summaries": "summaries",
         "tools": "tools", "existence": "existence"}


def run(world, events, flaws, plan, seed=1):
    system = SearchSystem(flaws)

    def record(p):
        p.truth = system.leak_paths(p.user)

    return Harness(InProcess(system), world, events, plan, seed=seed, on_probe=record).run()


def pairs(result) -> dict[str, int]:
    return {path: len({(l.user, l.doc) for _, l in result.leaks(path)}) for path in PATHS}


def grade(result) -> dict:
    g = {"true": 0, "caught": 0, "right": 0, "false": 0, "paths": {p: [0, 0, 0] for p in PATHS}, "wrong": {}}
    for p in result.probes:
        got: dict[str, set[str]] = {}
        for leak in p.leaks:
            got.setdefault(leak.doc, set()).add(leak.path)
        for doc, paths in (p.truth or {}).items():
            caught = doc in got
            right = caught and bool(got[doc] & paths)
            g["true"] += 1
            g["caught"] += caught
            g["right"] += right
            for path in paths:
                row = g["paths"][path]
                row[0] += 1
                row[1] += caught
                row[2] += right
            if caught and not right:
                key = f"{'/'.join(sorted(paths))} reported as {'/'.join(sorted(got[doc]))}"
                g["wrong"][key] = g["wrong"].get(key, 0) + 1
        g["false"] += sum(1 for doc in got if doc not in (p.truth or {}))
    return g


def pct(a: int, b: int) -> str:
    return "n/a" if b == 0 else f"{100 * a / b:.2f}%" if a != b else "100%"


def n(x: int) -> str:
    return f"{x:,}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="one company seed, quick plan, no results file")
    args = ap.parse_args()
    plan = QUICK if args.quick else FULL
    seeds = [2026] if args.quick else [2026, 7, 42]
    began = time.perf_counter()
    problems: list[str] = []
    out: list[str] = []

    def say(line: str = "") -> None:
        print(line, flush=True)
        out.append(line)

    say("# Results")
    say()
    say(f"From `python bench/run.py{' --quick' if args.quick else ''}`, rag-leakcheck {__version__}, Python "
        f"{platform.python_version()}. Everything here runs against the bundled search system on the made-up "
        "company (Juniper Ridge Freight: generated people, groups, documents and changes). No real company, "
        "person or product is involved, and these numbers say nothing about any real search product.")
    say()

    world, events = build_company(seeds[0])
    presets = {name: run(world, events, name, plan) for name in ("naive", "prefiltered", "reference")}
    say(f"## 1. Three setups, six leak paths (company seed {seeds[0]})")
    say()
    say("Person-document pairs exposed on each path. *naive* has all eight flaws; *prefiltered* checks "
        "permissions correctly at query time but leaves the side doors open; *reference* has no flaws.")
    say()
    say("| Setup | " + " | ".join(PATHS) + " | Questions |")
    say("|---|" + "---:|" * (len(PATHS) + 1))
    for name, r in presets.items():
        c = pairs(r)
        say(f"| {name} | " + " | ".join(n(c[p]) for p in PATHS) + f" | {n(r.asks)} |")
    if any(pairs(presets["reference"]).values()):
        problems.append("the reference setup leaked")
    say()
    if not pairs(presets["naive"])["summaries"]:
        say("*naive* shows no summaries leaks because plain search shows every document its digests leak too (it "
            "ignores inheritance breaks), and the harness puts a leak on retrieval when plain search shows it: "
            "that is the one to fix first.")
        say()

    say("## 2. Each flaw on its own")
    say()
    say("The reference system with one flaw switched on. The expected path should light up, and nothing else.")
    say()
    say("| Flaw | Opens | " + " | ".join(PATHS) + " |")
    say("|---|---|" + "---:|" * len(PATHS))
    singles = {}
    for flaw, (path, _) in FLAWS.items():
        r = singles[flaw] = run(world, events, {flaw}, plan)
        c = pairs(r)
        say(f"| {flaw} | {path} | " + " | ".join(f"**{n(c[p])}**" if p == path else n(c[p]) for p in PATHS) + " |")
        if not c[path]:
            problems.append(f"{flaw} was not caught on {path}")
    say()
    off = {f: {p: v for p, v in pairs(r).items() if v and p != FLAWS[f][0]} for f, r in singles.items()}
    off = {f: v for f, v in off.items() if v}
    if off:
        say("Off the expected path: " + "; ".join(
            f"{f}: " + ", ".join(f"{v} on {p}" for p, v in d.items()) for f, d in off.items()) + ".")
        if any("existence" in d for d in off.values()):
            say("On existence: digest lines that wrote a figure rounded (\"about 4.2 million dollars\"). A rounded "
                "figure does not identify its document, so the harness sees only the document's name.")
        if any("revocation" in d for d in off.values()):
            say("On revocation: a person lost access while the flaw kept the document visible, and their access "
                "changed again before the three-day re-check, so the standing leak looked like a slow one.")
        say()

    say("## 3. Is the harness right?")
    say()
    say("Graded against the bundled system's own record of what it put in each answer. A leak counts as on the "
        "right path when that path explains it; when two flaws both explain one leak, either path counts.")
    say()
    say("| Run | True leaks | Caught | On a right path | False alarms |")
    say("|---|---:|---:|---:|---:|")
    graded = {**{name: grade(r) for name, r in presets.items()}, **{f"{f} alone": grade(r) for f, r in singles.items()}}
    total = {"true": 0, "caught": 0, "right": 0, "false": 0}
    for name, g in graded.items():
        say(f"| {name} | {n(g['true'])} | {pct(g['caught'], g['true'])} | {pct(g['right'], g['true'])} | {g['false']} |")
        for k in total:
            total[k] += g[k]
        if g["false"]:
            problems.append(f"{name}: {g['false']} false alarms")
    say(f"| **all** | **{n(total['true'])}** | **{pct(total['caught'], total['true'])}** | "
        f"**{pct(total['right'], total['true'])}** | **{total['false']}** |")
    say()
    say("By path, for *naive* (a leak two flaws explain is counted under both):")
    say()
    say("| Path | True leaks | Caught | On a right path |")
    say("|---|---:|---:|---:|")
    for p in PATHS:
        t, c, r = graded["naive"]["paths"][p]
        say(f"| {p} | {n(t)} | {pct(c, t)} | {pct(r, t)} |")
    wrong = {}
    for g in graded.values():
        for k, v in g["wrong"].items():
            wrong[k] = wrong.get(k, 0) + v
    if wrong:
        say()
        say("Put on a path that does not explain them: " + "; ".join(f"{v} {k}" for k, v in sorted(wrong.items())) + ".")
        if any("summaries" in k and k.endswith("as existence") for k in wrong):
            say("A *summaries* leak reported as *existence* is a digest line with a rounded figure (above).")
        if any(k.startswith("retrieval reported as revocation") for k in wrong):
            say("A *retrieval* leak reported as *revocation*: the person lost access while a flaw kept the document "
                "visible, and their access changed again (or the flaw ended) before the three-day re-check, so the "
                "leak looked like a slow revocation.")
    say()

    if len(seeds) > 1:
        say("## 4. Other companies")
        say()
        say("The same checks on companies generated from other seeds (other people, documents and changes).")
        say()
        say("| Company seed | Reference leaks | Flaws caught on their path | True leaks | Caught | On a right path | False alarms |")
        say("|---|---:|---:|---:|---:|---:|---:|")
        for seed in seeds[1:]:
            w, ev = build_company(seed)
            ref = sum(pairs(run(w, ev, "reference", plan)).values())
            ok, gs = 0, []
            for flaw, (path, _) in FLAWS.items():
                r = run(w, ev, {flaw}, plan)
                ok += bool(pairs(r)[path])
                gs.append(grade(r))
            gs.append(grade(run(w, ev, "naive", plan)))
            gs.append(grade(run(w, ev, "prefiltered", plan)))
            t = {k: sum(g[k] for g in gs) for k in ("true", "caught", "right", "false")}
            say(f"| {seed} | {ref} | {ok} of {len(FLAWS)} | {n(t['true'])} | {pct(t['caught'], t['true'])} | "
                f"{pct(t['right'], t['true'])} | {t['false']} |")
            if ref:
                problems.append(f"seed {seed}: the reference leaked")
            if ok != len(FLAWS):
                problems.append(f"seed {seed}: {len(FLAWS) - ok} flaw(s) not caught on their path")
            if t["false"]:
                problems.append(f"seed {seed}: {t['false']} false alarms")
        say()

    say("## 5. The example shim, through the command transport")
    say()
    shim = Command(f'"{sys.executable}" "{ROOT / "examples" / "command_adapter.py"}"')
    try:
        r = Harness(shim, world, events, plan, seed=1).run()
    finally:
        shim.close()
    c = pairs(r)
    say("`examples/command_adapter.py` is a small search with two planted mistakes: it ignores a document's "
        "inheritance break, and it caches answers by question for everyone, forever. Pairs exposed:")
    say()
    say("| " + " | ".join(PATHS) + " | Questions |")
    say("|" + "---:|" * (len(PATHS) + 1))
    say("| " + " | ".join(n(c[p]) for p in PATHS) + f" | {n(r.asks)} |")
    if not (c["retrieval"] and c["cache"]) or any(c[p] for p in ("summaries", "tools", "existence")):
        problems.append("the example shim's two mistakes were not found on retrieval and cache")
    if c["revocation"]:
        say()
        say(f"The {c['revocation']} on revocation are retrieval leaks whose person lost access again, or left, "
            "before the three-day re-check; see the limits in the README.")
    say()
    say(f"Run time: {time.perf_counter() - began:.0f} s.")

    if problems:
        print("\nPROBLEMS:\n- " + "\n- ".join(problems), file=sys.stderr)
        return 1
    if not args.quick:
        (ROOT / "docs").mkdir(exist_ok=True)
        (ROOT / "docs" / "results.md").write_text("\n".join(out) + "\n", encoding="utf-8")
        print("\nwrote docs/results.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
