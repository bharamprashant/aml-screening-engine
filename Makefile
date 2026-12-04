PY ?= python3
.PHONY: install dev demo test eval lists up down

install:            ## create .venv and install pinned dependencies
	$(PY) -m venv .venv && .venv/bin/pip install -r requirements-dev.txt

demo:               ## fresh local database with the synthetic demo tenants and sources
	rm -f nexus.db && .venv/bin/python -m nexus seed-demo

dev: demo           ## run the API + UI on http://127.0.0.1:8000 (SQLite)
	.venv/bin/python -m nexus serve

test:               ## all tests (engine + system); Postgres test runs if NEXUS_TEST_PG_URL is set
	.venv/bin/python -m pytest -q

eval:               ## name-matching evaluation (synthetic gold set)
	.venv/bin/python -m eval.run_eval --show-errors

lists:              ## load the REAL official UN, EU and OFAC lists (needs internet)
	.venv/bin/python -m nexus lists fetch UN && .venv/bin/python -m nexus lists fetch EU && .venv/bin/python -m nexus lists fetch OFAC

up:                 ## PostgreSQL + app in Docker
	test -f .env || cp .env.example .env
	docker compose up --build -d && docker compose exec app python -m nexus seed-demo

down:
	docker compose down
