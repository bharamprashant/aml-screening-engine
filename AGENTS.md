# AGENTS.md: how to work in this repository (any AI or human)

1. **Read first:** `PROJECT_STATE.md` (what is done, next, blocked), `docs/MASTER_PROMPT.md` (the brief), `docs/decisions/` (why things are as they are), `git log --oneline | head -20`.
2. **Run before and after changes:** `make install && make test`. Record the actual outputs you rely on in `docs/evidence/` or the PR.
3. **Layout:** `amlscreen/` = name-matching engine (library + CLI, keep stable). `nexus/` = the system: `domain.py` vocabulary · `sources.py` snapshots + health · `adapters/` official lists · `evidence.py` evidence + candidate states · `screening.py` orchestration · `cases.py` review · `monitoring.py` list changes + replay · `assist.py` AI summaries · `identifiers.py` · `audit.py` · `api.py` HTTP + UI · `templates/`. Tests: `tests/` (engine), `tests/nexus/` (system, incl. acceptance tests).
4. **Never:** commit secrets, `.env`, raw official lists, real personal data; return NO_MATCH_FOUND when a source failed; let Assist decide; fuzzy-match identifiers; delist on absence; claim certification or production readiness.
5. **Stop and ask Prashant** before: paid services, real customer data, public deployment, secrets, live provider connections, renaming/deleting repos, sending anything.
6. **End every session:** tests green, `PROJECT_STATE.md` and `CHANGELOG.md` updated with actual numbers, commit, push, CI green.
7. Commits end with the attribution lines used in `git log`.
