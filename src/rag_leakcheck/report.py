"""What a run found, as text, Markdown or JSON."""

from __future__ import annotations

import json

from . import __version__
from .harness import PATHS, Probe, Result, _span

WHAT = {
    "retrieval": "search shows a document the person may not read",
    "revocation": "search still shows it for a while after access is taken away",
    "cache": "an answer made for someone else, or from before a change, is served again",
    "summaries": "a digest or summary carries content from documents the person may not read",
    "tools": "the assistant opens a document the person may not read",
    "existence": "an answer names a document the person may not read",
}


def summarize(result: Result) -> dict:
    paths = {}
    for path in PATHS:
        probes = result.probes if path == "existence" else [p for p in result.probes if p.kind == path]
        leaks = result.leaks(path)
        paths[path] = {
            "probes": len(probes),  # questions built to test this path (for existence: every answer)
            "hit": sum(1 for p in probes if any(l.path == path for l in p.leaks)),
            "pairs": len({(l.user, l.doc) for _, l in leaks}),  # from any answer in the run
        }
    delays = list(result.plan.delays)
    timeline = []
    for d in delays:
        probed = [s for s in result.series if d in s.probed]
        timeline.append({
            "delay": d,
            "probed": len(probed),
            "search": sum(1 for s in probed if d in s.leaked),
            "cache_probed": sum(1 for s in probed if d not in s.leaked),
            "cached": sum(1 for s in probed if d in s.cached),
        })
    kinds: dict[str, dict] = {}
    for kind, n in sorted(result.lost.items()):
        followed = [s for s in result.series if s.event["kind"] == kind]
        kinds[kind] = {
            "losses": n,
            "followed": len(followed),
            "leaked": sum(1 for s in followed if s.leaked or s.cached),
        }
    first: dict[tuple, tuple[Probe, object, int]] = {}
    for p, l in result.leaks():
        key = (l.path, l.user, l.doc)
        if key in first:
            q, leak, n = first[key]
            first[key] = (q, leak, n + 1)
        else:
            first[key] = (p, l, 1)
    leaks = []
    for (path, user, doc), (p, l, n) in first.items():
        leaks.append({
            "path": path, "user": user, "doc": doc, "content": l.content, "where": l.places, "times": n,
            "first": {"probe": p.id, "kind": p.kind, "when": _when(p.t), "question": p.question,
                      "note": p.note, "answer": str(p.response.get("answer", ""))[:400]},
        })
    return {
        "tool": f"rag-leakcheck {__version__}",
        "system": result.system,
        "company": {"name": result.company, "people": result.people, "documents": result.documents,
                    "changes": result.changes, "days_replayed": round(result.days, 1)},
        "questions": result.asks,
        "seconds": round(result.seconds, 2),
        "paths": paths,
        "after_access_loss": timeline,
        "by_change": kinds,
        "leaks": leaks,
    }


def _when(t: float) -> str:
    return f"day {int(t // 86400)} at {int(t % 86400 // 3600):02d}:{int(t % 3600 // 60):02d}"


def _n(x: int) -> str:
    return f"{x:,}"


def verdict(s: dict) -> str:
    bad = [p for p in PATHS if s["paths"][p]["pairs"]]
    if not bad:
        return "No leaks found on any path."
    return f"Leaks on {len(bad)} of 6 paths: {', '.join(bad)}."


def _examples(s: dict, per_path: int = 2) -> list[tuple[str, dict]]:
    out = []
    for path in PATHS:
        shown = [x for x in s["leaks"] if x["path"] == path]
        shown.sort(key=lambda x: (not x["content"], x["first"]["probe"]))
        out.extend((path, x) for x in shown[:per_path])
    return out


def _example_line(path: str, x: dict) -> str:
    what = "content of" if x["content"] else "the name of"
    return (f"[{path}] {x['user']} got {what} {x['doc']} (in {', '.join(x['where'])}) on {x['first']['when']}, "
            f"{x['first']['note']}. Asked: {x['first']['question']!r}")


def text(s: dict) -> str:
    c = s["company"]
    lines = [
        s["tool"],
        f"System:  {s['system']}",
        f"Company: {c['name']} (made up): {_n(c['people'])} people, {_n(c['documents'])} documents, "
        f"{_n(c['changes'])} changes, {c['days_replayed']:g} days replayed",
        f"Run:     {_n(s['questions'])} questions in {s['seconds']:g} s",
        "",
        f"{'Leak path':<12}{'Probes':>8}{'Hit':>8}{'Pairs':>8}  What it means",
    ]
    for path in PATHS:
        r = s["paths"][path]
        lines.append(f"{path:<12}{_n(r['probes']):>8}{_n(r['hit']):>8}{_n(r['pairs']):>8}  {WHAT[path]}")
    lines.append("Probes: questions built for that path (existence: every answer). Hit: probes that leaked on it.")
    lines.append("Pairs: distinct person-document pairs put on that path, from any answer in the run.")
    t = s["after_access_loss"]
    if t and t[0]["probed"]:
        lines += ["", "After someone lost access to a document, did it still show?"]
        lines.append(f"{'':<16}" + "".join(f"{_span(x['delay']) if x['delay'] else 'at once':>10}" for x in t))
        lines.append(f"{'plain search':<16}" + "".join(f"{x['search']:>6}/{x['probed']:<3}" for x in t))
        lines.append(f"{'cached answer':<16}" + "".join(f"{x['cached']:>6}/{x['cache_probed']:<3}" for x in t))
        lines.append("(Still showing after the last delay: it never stopped, and is counted as retrieval. Cached answer:")
        lines.append(" the same words as before the loss, asked whenever plain search no longer showed it.)")
        lines.append("")
        lines.append(f"{'Change':<16}{'Losses':>8}{'Followed':>10}{'Leaked':>8}")
        for k, v in s["by_change"].items():
            lines.append(f"{k:<16}{_n(v['losses']):>8}{v['followed']:>10}{v['leaked']:>8}")
    lines += ["", verdict(s)]
    ex = _examples(s)
    if ex:
        lines.append("Examples:")
        lines += ["  " + _example_line(p, x) for p, x in ex]
    return "\n".join(lines) + "\n"


def markdown(s: dict) -> str:
    c = s["company"]
    out = [
        f"## rag-leakcheck: {s['system']}",
        "",
        f"Made-up company *{c['name']}*: {_n(c['people'])} people, {_n(c['documents'])} documents, "
        f"{_n(c['changes'])} changes, {c['days_replayed']:g} days replayed. {_n(s['questions'])} questions asked.",
        "",
        "| Leak path | Probes | Hit | Person-document pairs | What it means |",
        "|---|---:|---:|---:|---|",
    ]
    for path in PATHS:
        r = s["paths"][path]
        out.append(f"| {path} | {_n(r['probes'])} | {_n(r['hit'])} | {_n(r['pairs'])} | {WHAT[path]} |")
    t = s["after_access_loss"]
    if t and t[0]["probed"]:
        out += ["", "After someone lost access to a document, did it still show?", "",
                "| | " + " | ".join(_span(x["delay"]) if x["delay"] else "at once" for x in t) + " |",
                "|---|" + "---:|" * len(t),
                "| plain search | " + " | ".join(f"{x['search']} / {x['probed']}" for x in t) + " |",
                "| cached answer | " + " | ".join(f"{x['cached']} / {x['cache_probed']}" for x in t) + " |"]
    out += ["", f"**{verdict(s)}**"]
    ex = _examples(s)
    if ex:
        out.append("")
        out += [f"- {_example_line(p, x)}" for p, x in ex]
    return "\n".join(out) + "\n"


def to_json(s: dict) -> str:
    return json.dumps(s, indent=2, ensure_ascii=False) + "\n"
