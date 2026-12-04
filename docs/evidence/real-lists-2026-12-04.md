# Real official lists: measured 4 Dec 2026

Source: GitHub Actions `real-lists` runs on `main`. Raw lists were downloaded by the runner and not stored.

**Self-retrieval** = screen a sampled listed person's primary name with nothing else, and count how often that exact record is among the candidates. It checks parsing, indexing and matching on real data. It does **not** measure recall on misspelled real names, false-positive rates on a real customer book, or matching of Arabic-script queries.

| Run (commit) | Change | UN | EU | OFAC |
|---|---|---|---|---|
| 027875f | first run | 200/200, 111/504 ms | **145/200 (72.5%)**, 175/701 ms | 200/200, 341/1,039 ms |
| e82470e | non-Latin names transliterated (anyascii) | 200/200, 153/727 ms | **200/200**, 524/1,400 ms | 200/200, 420/1,280 ms |
| 51a02e1 | incremental storage (bug: record cache keyed by row ID) | 200/200 | **0/200** | **0/200** |
| 6b7e813 | cache key fixed + regression test | 200/200, 88/425 ms | 200/200, 255/768 ms | 200/200, 138/631 ms |

Times are median / p95 per screening on a GitHub-hosted runner with SQLite.

Parsed (list versions of 4 Dec 2026): UN 1,008 records (733 persons, 275 organisations), EU 6,303 (4,505 / 1,798; 13,996 non-Latin name forms), OFAC 17,718 (7,574 / 10,144; vessels and aircraft skipped).

What this run taught us: the first EU result exposed missing transliteration, and the third exposed a caching bug. Both were caught by measuring on real data before anything was hosted.
