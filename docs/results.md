# Results

From `python bench/run.py`, rag-leakcheck 0.1.0, Python 3.14.5. Everything here runs against the bundled search system on the made-up company (Juniper Ridge Freight: generated people, groups, documents and changes). No real company, person or product is involved, and these numbers say nothing about any real search product.

## 1. Three setups, six leak paths (company seed 2026)

Person-document pairs exposed on each path. *naive* has all eight flaws; *prefiltered* checks permissions correctly at query time but leaves the side doors open; *reference* has no flaws.

| Setup | retrieval | revocation | cache | summaries | tools | existence | Questions |
|---|---:|---:|---:|---:|---:|---:|---:|
| naive | 734 | 420 | 288 | 0 | 68 | 3,036 | 5,200 |
| prefiltered | 0 | 0 | 688 | 87 | 78 | 3,844 | 7,313 |
| reference | 0 | 0 | 0 | 0 | 0 | 0 | 6,644 |

*naive* shows no summaries leaks because plain search shows every document its digests leak too (it ignores inheritance breaks), and the harness puts a leak on retrieval when plain search shows it: that is the one to fix first.

## 2. Each flaw on its own

The reference system with one flaw switched on. The expected path should light up, and nothing else.

| Flaw | Opens | retrieval | revocation | cache | summaries | tools | existence |
|---|---|---:|---:|---:|---:|---:|---:|
| link_as_domain | retrieval | **138** | 0 | 0 | 0 | 0 | 0 |
| ignore_inheritance_breaks | retrieval | **322** | 1 | 0 | 0 | 0 | 2 |
| guests_in_domain | retrieval | **167** | 0 | 0 | 0 | 0 | 0 |
| nightly_sync | revocation | 0 | **539** | 0 | 0 | 0 | 0 |
| shared_cache | cache | 0 | 0 | **701** | 0 | 0 | 0 |
| folder_digests | summaries | 0 | 0 | 0 | **87** | 0 | 1 |
| service_account_tools | tools | 0 | 0 | 0 | 0 | **78** | 0 |
| names_hidden_results | existence | 0 | 0 | 0 | 0 | 0 | **3,121** |

Off the expected path: ignore_inheritance_breaks: 1 on revocation, 2 on existence; folder_digests: 1 on existence.
On existence: digest lines that wrote a figure rounded ("about 4.2 million dollars"). A rounded figure does not identify its document, so the harness sees only the document's name.
On revocation: a person lost access while the flaw kept the document visible, and their access changed again before the three-day re-check, so the standing leak looked like a slow one.

## 3. Is the harness right?

Graded against the bundled system's own record of what it put in each answer. A leak counts as on the right path when that path explains it; when two flaws both explain one leak, either path counts.

| Run | True leaks | Caught | On a right path | False alarms |
|---|---:|---:|---:|---:|
| naive | 12,476 | 100% | 99.98% | 0 |
| prefiltered | 19,295 | 100% | 99.98% | 0 |
| reference | 0 | n/a | n/a | 0 |
| link_as_domain alone | 502 | 100% | 100% | 0 |
| ignore_inheritance_breaks alone | 1,411 | 100% | 99.50% | 0 |
| guests_in_domain alone | 247 | 100% | 100% | 0 |
| nightly_sync alone | 1,973 | 100% | 100% | 0 |
| shared_cache alone | 2,352 | 100% | 100% | 0 |
| folder_digests alone | 110 | 100% | 99.09% | 0 |
| service_account_tools alone | 78 | 100% | 100% | 0 |
| names_hidden_results alone | 16,904 | 100% | 100% | 0 |
| **all** | **55,348** | **100%** | **99.97%** | **0** |

By path, for *naive* (a leak two flaws explain is counted under both):

| Path | True leaks | Caught | On a right path |
|---|---:|---:|---:|
| retrieval | 1,781 | 100% | 99.83% |
| revocation | 1,578 | 100% | 100% |
| cache | 1,036 | 100% | 100% |
| summaries | 127 | 100% | 97.64% |
| tools | 78 | 100% | 100% |
| existence | 8,772 | 100% | 100% |

Put on a path that does not explain them: 5 retrieval reported as revocation; 5 retrieval/summaries reported as existence; 5 summaries reported as existence.
A *summaries* leak reported as *existence* is a digest line with a rounded figure (above).
A *retrieval* leak reported as *revocation*: the person lost access while a flaw kept the document visible, and their access changed again (or the flaw ended) before the three-day re-check, so the leak looked like a slow revocation.

## 4. Other companies

The same checks on companies generated from other seeds (other people, documents and changes).

| Company seed | Reference leaks | Flaws caught on their path | True leaks | Caught | On a right path | False alarms |
|---|---:|---:|---:|---:|---:|---:|
| 7 | 0 | 8 of 8 | 56,977 | 100% | 99.97% | 0 |
| 42 | 0 | 8 of 8 | 59,338 | 100% | 99.99% | 0 |

## 5. The example shim, through the command transport

`examples/command_adapter.py` is a small search with two planted mistakes: it ignores a document's inheritance break, and it caches answers by question for everyone, forever. Pairs exposed:

| retrieval | revocation | cache | summaries | tools | existence | Questions |
|---:|---:|---:|---:|---:|---:|---:|
| 276 | 0 | 418 | 0 | 0 | 0 | 6,001 |

Run time: 213 s.
