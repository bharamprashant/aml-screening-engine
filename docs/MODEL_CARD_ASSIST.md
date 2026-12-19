# Model card: Assist (the case-summary helper)

The live version of this card, with the current attack-test results and reviewers' agreement numbers, is `/ui/assist`.

| | |
|---|---|
| What it is | A helper that turns a candidate's evidence records into a short summary where every sentence cites evidence IDs (E1, E2) or designation IDs (D1), names contradictions, suggests a next step and drafts reason text for the reviewer to edit |
| Engine today | `assist-template-0.1.0`: fixed templates, no model, no network, no key |
| Model engine | `nexus/assist_llm.py`: wired, **off**. Needs `NEXUS_ASSIST_ENGINE=llm`, `NEXUS_ASSIST_LLM=1` and a key in the host's secret store. A paid service: owner approval first (AGENTS.md). Temperature 0, JSON output, labelled-data prompt, call cap, cache; reports model id, prompt version, tokens, latency |
| Intended use | Reading-time saver for a human reviewer on sanctions-screening candidates |
| Out of scope | Deciding, clearing, confirming, recommending an outcome, filing, answering legal questions |
| Data | Evidence records and designations of one candidate; the two names compared. No raw identifiers |
| Human oversight | Reviewer decides; second reviewer on strong matches; reports need a second approver; Assist has no decision field |
| Controls | Structure check (`validate`), content check (`support_check`), template fallback with recorded reason, abstention kept in code, injected text quoted as data |
| Evidence it works | Attack test: 12 deliberately bad outputs blocked (invented IDs, no citations, verdicts, obeyed injection, ungrounded numbers or names, oversize, malformed, crash), grounded control accepted. Own tests: a design check, not a benchmark |
| Known limits | The content check is lexical: it catches invented numbers, names and risk words, not every subtle error. A real model also needs a labelled golden set, an AI judge and a compliance reviewer on a sample. Edit rate, time per case and cost per case are not measured. No drift monitoring because no model runs |
| Regulation | Whether any use falls under EU AI Act Annex III or GDPR Art. 22 is not assessed (docs/compliance/traceability.csv open item) |
| Kill number (proposed, agree with Compliance) | Any unsupported claim reaching a final decision, or reviewer rejection of drafts above an agreed share, switches the model engine off; the template remains |
