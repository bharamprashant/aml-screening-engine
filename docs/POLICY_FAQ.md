# Policy FAQ: the rules in plain questions

Short answers to the questions a reviewer, auditor or integrator asks most. Each answer states what the code does, and where it stops. The longer documents are GOVERNANCE.md, MATCH_CODES.md and DESIGN.md.

## What happens when a list source is down or stale?

The screening returns `SCREENING_INCOMPLETE`, never `NO_MATCH_FOUND`. A required source (UN, EU, OFAC and so on) counts as healthy only when its status is OK or OK_LAST_KNOWN_GOOD. If any required source is unavailable or older than the allowed age, the job health is `SCREENING_INCOMPLETE` and the outcome follows it. Treat the result as "try again later", not as "clear".

## What does NO_MATCH_FOUND mean?

No candidate was found within the lists that were completely checked. It is not a statement that the customer carries no financial-crime risk, and it is only given when every required list was available.

## What does the audit chain prove?

Every screening, case and review writes an audit event. Each event stores a hash computed from the previous event's hash plus its own time, actor, event name and data. Verifying the chain recomputes every hash in order and reports the first event whose link or content does not match. So it proves that no recorded event was edited, removed or reordered without being noticed. It does not make edits impossible: someone with write access could rewrite the whole chain, so production systems should store the latest hash somewhere separate.

## Who can verify the audit chain?

The auditor, MLRO and admin roles can verify the audit chain; the analyst and reviewer roles cannot.

## Who must approve a strong match?

Two different people. The first decision moves the case to `PENDING_SECOND_REVIEW`. The same person cannot decide again. The second must hold the reviewer or MLRO role. If the two disagree, the case is escalated. Every decision needs a reason of at least 15 characters that names the evidence relied on.

## Can the AI summary (Assist) decide a case?

No. Assist only drafts a summary from the evidence records. Every sentence must cite an evidence or designation record, it may not contain a verdict, and it must stay inside the numbers, names and risk words found in the cited evidence. If the draft fails a check, the plain template draft is shown instead. When there is nothing to summarise, Assist abstains, and that abstention is never handed to a model.

## Does an EXACT name match mean it is the same person?

No. Similarity is not identity. Date of birth, nationality and identifiers are compared separately, and a verified identifier that agrees is what raises a name match to a strong match.

## Does the public sandbox store what I type?

No. The public screening endpoints report `stored: false` and are rate limited per client. Do not enter real people's personal data in the playground.

## What can the MCP tools do?

The MCP tools are read-only. They can screen a name as a dry run, list open cases, read a case and its evidence, verify the audit chain (for permitted roles), ask a policy question and run the bounded investigator. There is no tool that decides, closes or edits a case, and each call is written to the audit log.

## What is the investigator agent allowed to do?

It may only read a case, read its evidence and ask a policy question, within a fixed step limit. It returns a trace and a proposal whose decision is always empty. A person decides.
