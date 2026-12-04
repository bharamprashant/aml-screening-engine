# ADR 0001: Grow AML Nexus from the existing engine, in the same repository

**Status:** accepted, 4 Dec 2026

**Plain English:** we already had a working, tested name-matching engine. We build the system around it instead of starting again.

**Context:** v1 of the master prompt asked for a new repository from scratch. `aml-screening-engine` already had matching with match codes, per-client thresholds, four-eyes review, delta re-screening, a hash-chained audit log, an evaluation, 59 tests and green CI.

**Decision:** keep one repository. The engine (`amlscreen/`) stays as a library and CLI, and its matcher is the name-similarity layer of the system (`nexus/`). Renaming the repository to `aml-nexus` is left to Prashant (a stop-gate: renames change URLs).

**Alternatives:** new repo `aml-screening-platform` (loses history and splits the evidence); vendoring the engine (duplication).

**Consequences:** one place to show; history shows how the system grew. The engine's eval remains a regression gate.
