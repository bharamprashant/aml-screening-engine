# Deployment on free services

**Plain English:** the app runs on Render, the database on Neon, and the daily list updates on GitHub Actions. All three are free tiers in or near the EU. Secrets live only in those services' secret stores, never in the repository. Only synthetic customers go in; real customer data is a stop-gate until there is a legal and privacy review.

```
 GitHub repo ──(auto-deploy)──▶ Render web service (Frankfurt, HTTPS) ──TLS──▶ Neon Postgres (EU, Frankfurt)
      │                                    ▲                                          ▲
      └── GitHub Actions: lists-update (daily) ── downloads UN / EU / OFAC ── stores only changes ─┘
          real-lists (daily, no storage) · CI (tests, pip-audit) · CodeQL · Dependabot
```

## What goes where

| Item | Lives in | Notes |
|---|---|---|
| Code | GitHub (public) | No secrets, no raw lists, no real personal data (`.gitignore`, secret scanning) |
| Database | Neon Free, region AWS Europe (Frankfurt) | 1 GB, no expiry, encrypted connections (TLS), scales to zero when idle |
| App | Render Free, region Frankfurt | HTTPS, sleeps after 15 min idle (first request takes about a minute) |
| `NEXUS_DATABASE_URL` | Render env var + GitHub Actions secret | Neon connection string, `sslmode=require` |
| `NEXUS_MASTER_KEY` | Render env var + GitHub Actions secret (same value in both) | Protects customer identifiers (keyed hash). Losing it means re-entering identifiers; leaking it weakens the protection; rotate if exposed |
| API keys for users | Your password manager | Shown once when created; stored only as hashes |
| List versions | Neon (`snapshots` + `record_versions`) | Each record version stored once; an unchanged day adds nothing |

Free-tier limits were checked on 4 Dec 2026 (Neon: 1 GB storage and 100 CU-hours per project per month, no card; Render: free web service sleeps after 15 min idle, free Render Postgres expires after 30 days, which is why the database is on Neon). Check them again before relying on them.

## Steps (about 20 minutes)

**1. Neon (database)**
1. Sign up at https://neon.com with your GitHub account. Create a project named `aml-nexus`, Postgres 16 or newer, region **AWS Europe Central (Frankfurt)**.
2. Copy the connection string. Change the start from `postgresql://` to `postgresql+psycopg://` and keep `?sslmode=require` at the end.

**2. Master key** (on your own computer, never in chat or email):
```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

**3. GitHub secrets:** repo → Settings → Secrets and variables → Actions → New repository secret:
`NEXUS_DATABASE_URL` (step 1) and `NEXUS_MASTER_KEY` (step 2).

**4. Render (app):** sign up at https://render.com with GitHub → New → Blueprint → pick this repo. It reads `render.yaml`. Paste the same two values when asked. Deploy.

**5. Create the tenant and keys** (on your computer or in a GitHub Codespace; the keys print only in your terminal):
```bash
export NEXUS_DATABASE_URL='postgresql+psycopg://...'   # from step 1
export NEXUS_MASTER_KEY='...'                           # from step 2
export NEXUS_DEMO=0
python -m nexus seed-demo          # fictional tenants + synthetic sources, random keys printed ONCE
# or a tenant on the real lists only:
python -m nexus tenant --id demo-se --name "Demo bank (fictional)" --sources UN,EU,OFAC
python -m nexus key --tenant demo-se --user prashant --role admin
```

**6. Load the real lists and the playground:** GitHub → Actions → `lists-update` → Run workflow. It loads UN, EU and OFAC, then resets the public playground. After that it runs every night.

**Public access** (`NEXUS_PUBLIC=1` in `render.yaml`): the landing page offers a no-key "Try it" screening that stores nothing, and a playground with published analyst/reviewer/auditor keys that is wiped nightly. Details and risks: [PUBLIC_USE.md](PUBLIC_USE.md).

**7. Check:** open the Render URL, sign in with your key, run a screening; check Actions logs show only counts.

## Security checklist

- [ ] `NEXUS_DEMO=0` on Render (no guessable keys; login page shows no keys)
- [ ] Both secrets set in Render and GitHub, nowhere else
- [ ] GitHub: secret scanning and push protection on; Dependabot alerts on; branch protection on `main` (require CI)
- [ ] Neon: separate role for the app; never share the owner password; enable 2FA on Neon, Render and GitHub
- [ ] Only synthetic customers. Do not type real people's data into the hosted demo
- [ ] Share user keys only with the person they are for; revoke by deleting the row in `api_keys` (admin CLI for revocation is on the backlog)

## Known limits of this setup
- Free tiers have no SLA; Render sleeps when idle; Neon free keeps 6 hours of restore history.
- Rate limiting is per process in memory; fine for one instance.
- No OIDC/SSO, no database row-level security, no retention jobs yet (M2).
- GitHub Actions runners are in the US; they download public lists and write to the EU database. No customer data passes through them, but the list-update job does re-screen monitored customers, so it reads customer rows. For real customer data, move the scheduled job to an EU runner or into the app.
