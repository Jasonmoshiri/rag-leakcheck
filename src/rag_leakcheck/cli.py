"""rag-leakcheck: the command line.

    rag-leakcheck run --system naive            test the bundled system with every flaw on
    rag-leakcheck run --command "python shim.py" test your system through a JSON-lines program
    rag-leakcheck run --url http://127.0.0.1:8765 test your system through HTTP
    rag-leakcheck company --out company/        write the made-up company and its changes to files
    rag-leakcheck serve --system reference      run the bundled system as an HTTP service
    rag-leakcheck flaws                         list the bundled system's flaws

Exit codes for run: 0 no leaks, 1 leaks found, 2 the run could not be done.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .adapters import AdapterError, Command, Http, InProcess, flaw_list, make_server
from .company import build_company
from .harness import FULL, QUICK, Harness
from .report import markdown, summarize, text, to_json, verdict
from .systems import FLAWS, PRESETS, SearchSystem


def _company_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--seed", type=int, default=2026, help="company seed (default 2026)")
    p.add_argument("--docs", type=int, default=2000, help="documents on day 0, 50 to 2000 (default 2000)")
    p.add_argument("--days", type=int, default=90, help="days of changes (default 90)")


def _system_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--system", choices=sorted(PRESETS), help="the bundled system: naive (all flaws), prefiltered "
                   "(permissions checked at query time, side doors open) or reference (no flaws)")
    p.add_argument("--flaws", metavar="A,B", help="the bundled system with just these flaws (see: rag-leakcheck flaws)")


def _bundled(args: argparse.Namespace) -> SearchSystem | None:
    if args.system and args.flaws is not None:
        raise ValueError("give --system or --flaws, not both")
    if args.flaws is not None:
        return SearchSystem(flaw_list(args.flaws))
    if args.system:
        return SearchSystem(args.system)
    return None


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="rag-leakcheck", description="Test whether a company AI search shows people "
                                 "documents they may not read, on six leak paths.")
    ap.add_argument("--version", action="version", version=f"rag-leakcheck {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    run = sub.add_parser("run", help="run the test against a system")
    _system_args(run)
    run.add_argument("--command", help="a program that speaks the JSON-lines protocol on stdin/stdout")
    run.add_argument("--url", help="a service with POST /load, /apply, /advance, /ask")
    run.add_argument("--timeout", type=float, default=120.0, help="seconds to wait for each reply (default 120)")
    _company_args(run)
    run.add_argument("--probe-seed", type=int, default=1, help="seed for picking probes (default 1)")
    run.add_argument("--quick", action="store_true", help="fewer probes and delays: about a quarter of the questions")
    run.add_argument("--json", metavar="PATH", help="also write the full result as JSON")
    run.add_argument("--markdown", metavar="PATH", help="also write the report as Markdown")
    run.add_argument("--quiet", action="store_true", help="print only the verdict line")

    company = sub.add_parser("company", help="write the made-up company and its changes to files")
    _company_args(company)
    company.add_argument("--out", required=True, help="folder to write snapshot.json and events.jsonl to")

    serve = sub.add_parser("serve", help="run the bundled system as an HTTP service on this machine")
    _system_args(serve)
    serve.add_argument("--port", type=int, default=8765)

    sub.add_parser("flaws", help="list the bundled system's flaws and the leak path each one opens")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.cmd == "flaws":
            width = max(map(len, FLAWS))
            for name, (path, what) in FLAWS.items():
                print(f"{name:<{width}}  {path:<10}  {what}")
            print("\npresets: " + "; ".join(f"{k}: {', '.join(sorted(v)) or 'none'}" for k, v in PRESETS.items()))
            return 0
        if args.cmd == "company":
            world, events = build_company(args.seed, args.docs, args.days)
            out = Path(args.out)
            out.mkdir(parents=True, exist_ok=True)
            (out / "snapshot.json").write_text(json.dumps(world.snapshot(), indent=1, ensure_ascii=False) + "\n",
                                               encoding="utf-8")
            (out / "events.jsonl").write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events),
                                              encoding="utf-8")
            print(f"wrote {out / 'snapshot.json'} ({len(world.people)} people, {len(world.docs)} documents) "
                  f"and {out / 'events.jsonl'} ({len(events)} changes)")
            return 0
        if args.cmd == "serve":
            system = _bundled(args) or SearchSystem("reference")
            server = make_server(system, "127.0.0.1", args.port)
            flaws = ", ".join(sorted(system.flaws)) or "none"
            print(f"bundled system (flaws: {flaws}) on http://127.0.0.1:{server.server_address[1]}; Ctrl+C stops it",
                  flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
            return 0
        return _run(args)
    except (ValueError, AdapterError, OSError) as e:
        print(f"rag-leakcheck: {e}", file=sys.stderr)
        return 2


def _run(args: argparse.Namespace) -> int:
    bundled = _bundled(args)
    targets = sum(x is not None for x in (bundled, args.command, args.url))
    if targets != 1:
        raise ValueError("say what to test, once: --system NAME, --flaws A,B, --command PROGRAM or --url URL")
    world, events = build_company(args.seed, args.docs, args.days)
    if bundled is not None:
        adapter = InProcess(bundled)
    elif args.command:
        adapter = Command(args.command, args.timeout)
    else:
        adapter = Http(args.url, args.timeout)
    try:
        result = Harness(adapter, world, events, QUICK if args.quick else FULL, seed=args.probe_seed,
                         name=adapter.name).run()
    finally:
        adapter.close()
    s = summarize(result)
    print(verdict(s) if args.quiet else text(s), end="\n" if args.quiet else "")
    if args.json:
        Path(args.json).write_text(to_json(s), encoding="utf-8")
    if args.markdown:
        Path(args.markdown).write_text(markdown(s), encoding="utf-8")
    return 1 if any(r["pairs"] for r in s["paths"].values()) else 0


if __name__ == "__main__":
    sys.exit(main())
