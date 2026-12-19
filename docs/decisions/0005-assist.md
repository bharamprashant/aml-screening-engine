# ADR 0005: Assist runs offline and deterministic by default

**Status:** accepted, 4 Dec 2026

**Plain English:** the AI helper writes a draft from the case's own evidence, cites every sentence, says when it can't help, and never decides. The default version uses fixed templates, so it can't make things up and runs without an API key.

**Decision:** `nexus/assist.py` produces sentences that each cite evidence IDs (E1..) or designation IDs (D1..). A validator rejects uncited sentences, unknown IDs, verdict words outside quoted data, and any decision field. It abstains on name-only candidates and when strong evidence points both ways. Customer and list text is quoted as data, so injected instructions are inert.

**Update 19 Dec 2026:** the engine slot, content check, template fallback and attack test are built (`nexus/assist.py`, `nexus/assist_attack.py`); the model engine is wired in `nexus/assist_llm.py` and is OFF. The grounding eval is the attack test plus the content check; a labelled golden set and an AI judge are still needed before it is switched on.

**Next (original):** an optional LLM back end behind the same `summarise()` interface, key from the environment, must pass the same validator and a grounding eval (planted conflicts, injection cases) before it can be switched on. Its model and prompt version will be logged.

**AI Act / GDPR note (to be assessed properly):** Assist produces drafts for a human decision-maker and takes no decision; the assessment of whether any use case falls under Annex III, or under GDPR Art. 22, is an open item in the traceability register.
