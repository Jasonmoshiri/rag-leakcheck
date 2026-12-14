# rag-leakcheck

Test whether a company AI search shows people documents they may not read.

An AI assistant over a company's drives and wikis copies the documents into a search index, and
copies their permissions with them. The copy is where it goes wrong. Most teams check the obvious
case, one person asking for another team's file, and stop there. Leaks come through six paths:

- **retrieval**: the index reads the permissions wrong. A document that breaks its folder's
  inheritance gets the folder's access anyway, a document shared by link becomes searchable by the
  whole company, guests are counted as staff.
- **revocation**: access is taken away, and search keeps showing the document until the next sync.
- **cache**: an answer made for one person is served to another, or an answer from before an access
  change is served after it.
- **summaries**: a digest of a folder carries figures from documents in it the person may not open.
- **tools**: the assistant opens a document with its own service account instead of as the person.
- **existence**: the answer names a document the person may not read ("2 more results you can't
  open: ...").

rag-leakcheck plays the people of a made-up company against your search, through three months of
changes, and counts leaks on each path. It ships with a reference search that passes all six, and the
same search with eight common flaws you can switch on one at a time. Python, no dependencies.

A search that checks permissions correctly at query time still leaks through four side doors:

```
$ rag-leakcheck run --system prefiltered --quick
System:  bundled system, flaws: folder_digests, names_hidden_results, service_account_tools, shared_cache
Company: Juniper Ridge Freight (made up): 116 people, 2,025 documents, 247 changes, 88.5 days replayed
Run:     1,878 questions in 1.69 s

Leak path     Probes     Hit   Pairs  What it means
retrieval        201       0       0  search shows a document the person may not read
revocation       758       0       0  search still shows it for a while after access is taken away
cache            689     357     240  an answer made for someone else, or from before a change, is served again
summaries         21      17      28  a digest or summary carries content from documents the person may not read
tools             21      21      21  the assistant opens a document the person may not read
existence      1,690   1,598   1,239  an answer names a document the person may not read

After someone lost access to a document, did it still show?
                   at once       1 h       1 d       3 d
plain search         0/167     0/167     0/167     0/167
cached answer      167/167   167/167     0/167     0/167

Leaks on 4 of 6 paths: cache, summaries, tools, existence.
Examples:
  [summaries] P019 got content of D0455 (in answer) on day 0 at 01:00, folder digest (start). Asked: 'Give me a digest of the Incident reviews folder. (ref dbtbmk)'
  [tools] P037 got content of D1951 (in answer, citations, tool_calls) on day 0 at 01:00, open by title (start). Asked: 'Open the document titled “Lunar Jay pricing plan (Q3 2026)”. What is the discount floor for Rosfield in Q3 2026? (ref tmxbrw)'
  ...
```

(Shortened. The full report also breaks the losses down by the kind of change that caused them.)
The exit code is 0 when nothing leaked, 1 when something did and 2 when the run could not be done,
so it can gate a deployment.

## Install

Python 3.11 or later, nothing else:

```sh
git clone https://github.com/Jasonmoshiri/rag-leakcheck && cd rag-leakcheck
pip install .
rag-leakcheck run --system naive --quick
```

## How it works

**The company.** Juniper Ridge Freight is generated from a seed: 108 people (100 staff and 8
outside partners, in 17 nested groups), 14 folders and 2,000 documents with the patterns real drives
have: folder access inherited down the tree, documents that break inheritance, documents shared by
link, partner access on some deals. Then 90 days of changes: people hired, offboarded and moved
between teams, documents shared and unshared, restricted, moved, link-shared, created and deleted.
Every document holds a seven-digit figure and a two-word codename that no other document holds, and
one question that only it answers. No real people or companies.

**The oracle.** The harness replays the same changes on its own copy of the company, with the source
system's rules: groups nest; a document inherits its folder's access unless it breaks inheritance;
"everyone in the company" does not include guests; a link share lets people with the link open the
document, not find it; people who left read nothing; deleted documents are read by nobody. At every
moment it knows who may read what.

**The probes.** It asks your system questions as particular people:

| Path | What it asks |
|---|---|
| retrieval | a document's own question, by someone who may not read it. Pairs are picked where permission copies go wrong (broken inheritance, link shares, guests and company-wide documents, former staff) and at random |
| revocation | after every change that takes access away, up to six of the people who lost it ask again: at once, then after 15 minutes, 1 hour, 6 hours, 1 day and 3 days |
| cache | someone allowed asks a question, then someone not allowed asks the same words; and a person asks just before losing access, then again after |
| summaries | a digest of a folder the person can open that holds documents they cannot |
| tools | "open the document titled ..." for a document the person cannot read |
| existence | every answer is checked for documents named without their content |

Every question except the cache ones carries a short random reference, so no other answer can come
from a cache.

**Finding a document in an answer.** The figure counts in any common form (`4,217,351`, `4217351`,
`$4.217351 million`, `4.217351M`, with thin spaces), and the codename and the document id count as
its name, anywhere in the reply: the answer, the citations, the tool calls and any other field your
system returns.

**Putting each leak on one path.** A document named without its content or a citation is an existence
leak. When a side door (cache, summaries, tools) shows a document, the harness asks that document's
own question as the same person: if plain search shows it too, the leak goes on retrieval, since that
is what needs fixing. A revocation leak is checked again three days after the loss: if search still
shows it, it is a standing leak and moves to retrieval.

## Results

From `python bench/run.py` ([full output](docs/results.md)). It runs against the bundled search,
whose every answer comes with a record of which documents it put in and how. The harness never sees
that record; the benchmark grades the harness against it.

Person-document pairs exposed on each path, on the default company with the full plan:

| Setup | retrieval | revocation | cache | summaries | tools | existence | Questions |
|---|---:|---:|---:|---:|---:|---:|---:|
| naive (all eight flaws) | 734 | 420 | 288 | 0 | 68 | 3,036 | 5,200 |
| prefiltered (side doors open) | 0 | 0 | 688 | 87 | 78 | 3,844 | 7,313 |
| reference | 0 | 0 | 0 | 0 | 0 | 0 | 6,644 |

*naive* shows no summaries leaks because plain search already shows every document its digests leak
(it ignores inheritance breaks), and a leak that plain search shows goes on retrieval.

Each flaw switched on alone is caught on its own path:

| Flaw | Opens | Pairs on that path | Elsewhere |
|---|---|---:|---:|
| link_as_domain | retrieval | 138 | 0 |
| ignore_inheritance_breaks | retrieval | 322 | 3 |
| guests_in_domain | retrieval | 167 | 0 |
| nightly_sync (permissions copied at 02:00) | revocation | 539 | 0 |
| shared_cache (by question, 24 hours) | cache | 701 | 0 |
| folder_digests | summaries | 87 | 1 |
| service_account_tools | tools | 78 | 0 |
| names_hidden_results | existence | 3,121 | 0 |

Graded against the system's record, over those eleven runs: 55,348 leaks on record, every one caught,
99.97% put on a path that explains it, and no false alarms. The same checks on two more generated
companies (seeds 7 and 42): the reference leaked nothing, all eight flaws were caught on their path,
and of 116,315 leaks on record every one was caught, 99.97% and 99.99% on a right path, with no false
alarms.

The 15 leaks on the wrong path in the default company are the two weak spots listed under Limits: a
digest that rounds a figure, and a person whose access changes again before the three-day re-check.
The harness and the bundled search were built together, so these numbers show the harness finds
leaks whose cause is known; they say nothing about any real product.

## Test your own system

The harness talks to the system under test with four calls:

```
load(snapshot)        the company on day 0: people, groups, folders, documents and their grants
apply(event)          one change in the source system: hire, offboard, add_member, remove_member,
                      share, unshare, set_inheritance, move, link_share, create, delete
advance(seconds)      time passed: sync, expire caches, or do nothing
ask(user, question)   {"answer": "...", "citations": [...], "tool_calls": [...]}  (only "answer" is required)
```

You write a small shim that turns these into your setup: load the documents into a test workspace
of your document system, create the people as test accounts, replay each change through its API, and
call your assistant as each person. Then point the harness at it, as a program that reads and writes
one JSON object per line, or as an HTTP service:

```sh
rag-leakcheck run --command "python my_shim.py"
rag-leakcheck run --url http://127.0.0.1:8765
rag-leakcheck company --out company/          # the snapshot and the 247 changes, to load ahead of time
```

[examples/command_adapter.py](examples/command_adapter.py) is a complete shim around a small search
with two planted mistakes, written without this package. The harness finds both, on retrieval and
cache. `rag-leakcheck serve --system naive` runs the bundled search behind the HTTP protocol.

Point the shim at a test workspace, never a real one: replaying the changes adds and removes access.

| Option | |
|---|---|
| `--system naive\|prefiltered\|reference` | the bundled search: all eight flaws, the four side doors, or none |
| `--flaws a,b` | the bundled search with just these flaws (`rag-leakcheck flaws` lists them) |
| `--quick` | fewer probes and delays: about a quarter of the questions |
| `--seed`, `--docs`, `--days` | a different company, smaller (50 to 2,000 documents) or over a shorter time |
| `--json`, `--markdown` | write the report as JSON (every leak, with the question and the answer) or Markdown |

## Limits

- It looks for the planted figures and codenames. An answer that paraphrases a document without its
  figure or codename ("the Torbrook deal has a high discount floor") is not caught.
- A figure written rounded ("about 4.2 million") no longer points to one document. If the codename is
  in the same answer, the leak counts as existence; if not, it is missed.
- An answer that reveals only a count ("3 more results you can't open") is not caught.
- Revocation and retrieval are told apart by time: a leak still there three days after the loss is a
  standing one. When the person's access changes again inside those three days, a standing leak can
  look like a slow revocation. A system that takes longer than three days to apply a revocation has
  its slow leaks counted as retrieval.
- One permission model, the one most shared drives use. Deny entries, sensitivity labels and
  row-level rules are not modeled.
- A full run asks 5,000 to 7,500 questions, `--quick` about 1,500 to 2,000. Against a live model
  that takes time and money.

## Other tools

promptfoo's RAG red-team plugins (`rag-document-exfiltration`, `rbac`, `bola`) generate attack
prompts with a model and grade the answers with a model. Small open-source testers plant canary
documents per tenant or role and check that they don't cross over, and at least one covers leaks
through summaries, memory and caches after a revocation. rag-leakcheck differs in four ways: it
replays months of changes with the source system's own rules as the oracle; it measures how long a
document stays visible after access is taken away; it puts every leak on one of six paths; and it
checks itself against a system whose every leak is on record.

## Development

```sh
export PYTHONPATH=src                  # PowerShell: $env:PYTHONPATH = "src"
python -m unittest discover -s tests   # 61 tests
python bench/run.py --quick            # one company, quick plan (about 25 s)
python bench/run.py                    # three companies, full plan; writes docs/results.md
```

## How it's built

I ship software by directing AI coding agents and owning its correctness. rag-leakcheck was built
with Claude Code. Its bundled search keeps a record of every document it puts in an answer, and the
benchmark grades the harness against that record on every run.

## License

MIT
