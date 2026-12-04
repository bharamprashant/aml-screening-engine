"""Drive the AML Nexus demo in a headless browser: screenshots per step + a screen recording."""
import json
import re
import time
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

BASE = "http://localhost:8800"
OUT = Path("/home/claude/demo_out")
OUT.mkdir(exist_ok=True)
for f in OUT.glob("*"):
    f.unlink()
shots = []


def caption(pg, step, text):
    pg.evaluate("""([s, t]) => {
      let el = document.getElementById('demo-cap');
      if (!el) { el = document.createElement('div'); el.id = 'demo-cap';
        el.style.cssText = 'position:fixed;left:0;right:0;bottom:0;z-index:9999;background:#13233a;color:#fff;' +
          'font:16px/1.4 system-ui;padding:12px 20px;border-top:4px solid #ffbf47;box-shadow:0 -2px 8px rgba(0,0,0,.3)';
        document.body.appendChild(el); document.body.style.paddingBottom = '420px'; }
      el.innerHTML = '<strong style="color:#ffbf47">Step ' + s + '</strong> &nbsp; ' + t; }""", [step, text])


def shot(pg, step, text, scroll_to=None, pause=2.2):
    if scroll_to:
        caption(pg, step, text)
        pg.locator(scroll_to).first.evaluate("e => { e.scrollIntoView({block: 'start'}); window.scrollBy(0, -70); }")
    else:
        caption(pg, step, text)
    if False:
        pass
    time.sleep(pause)
    p = OUT / f"{len(shots) + 1:02d}.png"
    pg.screenshot(path=str(p))
    shots.append((str(p), f"Step {step}: {re.sub('<[^>]+>', '', text)}"))


def login(pg, key):
    pg.goto(f"{BASE}/ui/logout")
    pg.fill("#key", key)
    pg.click("button[type=submit]")


def screen(pg, ref, name, dob="", nat="", dob_ver=False, pid=None):
    pg.goto(f"{BASE}/ui/screen")
    pg.fill("#customer_ref", ref)
    pg.fill("#name", name)
    if dob:
        pg.fill("#dob", dob)
    if nat:
        pg.fill("#nationality", nat)
    if dob_ver:
        pg.check("input[name=dob_verified]")
    if pid:
        pg.select_option("#id_type", "passport")
        pg.fill("#id_issuer", pid[0])
        pg.fill("#id_value", pid[1])
        pg.check("input[name=id_verified]")
    with pg.expect_navigation():
        pg.locator("form[action='/ui/screen']").evaluate("f => f.requestSubmit()")
    return pg.url


def case_id(pg):
    m = re.search(r"/ui/cases/([A-Z]+-\d+)", pg.content())
    return m.group(1) if m else None


def decide(pg, action, reason):
    pg.select_option("#action-1", action)
    pg.fill("#reason-1", reason)
    pg.evaluate("document.getElementById('demo-cap') && document.getElementById('demo-cap').remove()")
    with pg.expect_navigation():
        pg.locator("form[action$='/decide']").first.evaluate("f => f.requestSubmit()")


api = httpx.Client(base_url=BASE)
with sync_playwright() as p:
    b = p.chromium.launch(executable_path=__import__("os").environ.get("NEXUS_CHROME") or None)
    ctx = b.new_context(viewport={"width": 1280, "height": 800})
    pg = ctx.new_page()

    pg.goto(f"{BASE}/ui/login")
    shot(pg, 1, "Sign-in. Each user has an API key with a role (analyst, reviewer, MLRO, auditor, admin). Demo keys exist only in local demo mode.")
    login(pg, "demo-nordbank-anna")
    shot(pg, 1, "Dashboard for <em>Nordbank</em> (fictional Swedish bank). Its policy requires UN, EU and a live PEP provider; all three are healthy.")

    url_c1 = screen(pg, "C1", "Samir Example", "1979-05-12", "SY", pid=("SY", "N0012345"))
    shot(pg, 2, "Customer 1: <em>Samir Example</em>, DOB, nationality and passport all agree with the listing → <strong>STRONG_MATCH_PENDING_REVIEW</strong>. Designated by UN, EU and a PEP role.")
    shot(pg, 2, "Every attribute is evidence on its own line (E1–E4), and designations are listed per authority (D1–D3). The passport is compared via a keyed hash and shown masked: the raw number is never stored.", scroll_to="text=Designations by authority")
    c1_case = case_id(pg)

    screen(pg, "C2", "Samir Example", "1994-02-03", "SE", dob_ver=True)
    shot(pg, 3, "Customer 2: the <em>same name</em> (similarity 100), but a verified DOB 15 years apart (E2, −4) → <strong>LIKELY_DIFFERENT_PERSON</strong>. Similarity is not identity. This bank still routes it to a person.", scroll_to="text=Evidence")
    c2_case = case_id(pg)

    screen(pg, "C3", "Sameer Exampel")
    shot(pg, 4, "Customer 3: misspelled <em>Sameer Exampel</em>, nothing else known → still retrieved, state <strong>INSUFFICIENT_INFORMATION</strong>. No auto-clear, no auto-confirm.")
    c3_case = case_id(pg)
    pg.goto(f"{BASE}/ui/cases/{c3_case}")
    shot(pg, 4, "Assist <strong>abstains</strong> here: only the name could be compared, so it asks for more data instead of guessing.", scroll_to="text=Assist")

    pg.goto(f"{BASE}/ui/cases/{c1_case}")
    shot(pg, 5, "Case for customer 1. Assist drafts a summary where <strong>every sentence cites evidence</strong> (E…) or a designation (D…). It suggests a next step and has no decision button.", scroll_to="text=Assist")
    decide(pg, "CONFIRMED_MATCH", "Passport, DOB and nationality match the UN and EU records")
    shot(pg, 5, "Anna (analyst) confirms → <strong>PENDING_SECOND_REVIEW</strong>. Strong matches need two different people (maker-checker).", scroll_to="text=Record decision")
    decide(pg, "CONFIRMED_MATCH", "Trying to approve my own decision a second time")
    shot(pg, 5, "Anna tries to approve again → <strong>refused</strong>: no self-approval.", scroll_to=".err")
    login(pg, "demo-nordbank-bilal")
    pg.goto(f"{BASE}/ui/cases/{c1_case}")
    decide(pg, "CONFIRMED_MATCH", "Agree: passport and DOB match the listing; onboarding refused")
    shot(pg, 5, "Bilal (reviewer) agrees → case <strong>CLOSED</strong>, both decisions and reasons on record.", scroll_to="text=Record decision")

    login(pg, "demo-nordbank-anna")
    pg.goto(f"{BASE}/ui/cases/{c2_case}")
    decide(pg, "FALSE_POSITIVE", "Verified DOB 1994-02-03 and Swedish nationality; listed person born 1979")
    screen(pg, "C2", "Samir Example", "1994-02-03", "SE", dob_ver=True)
    shot(pg, 6, "Customer 2 marked a false positive, then screened again → <strong>NO_MATCH_FOUND</strong>, with the suppression shown (scoped to this customer and listing, expires, lapses if either changes).", scroll_to="text=Suppressed")

    from nexus.fixtures import eu_v2_delisting, eu_v2_truncated
    r = api.post("/v1/admin/snapshots", headers={"X-API-Key": "demo-nordbank-admin"}, json=json.loads(eu_v2_delisting().model_dump_json())).json()
    screen(pg, "C1", "Samir Example", "1979-05-12", "SY", pid=("SY", "N0012345"))
    shot(pg, 7, "The EU publishes a <strong>delisting</strong>. Screening customer 1 again: EU now DELISTED, but the <strong>UN designation stays ACTIVE and visible</strong>. No new alert: it links to the confirmed case.", scroll_to="text=Designations by authority")
    pg.goto(f"{BASE}/ui")
    shot(pg, 7, "Because customer 1 was a <em>confirmed</em> match, a <strong>LIST_CHANGE</strong> review task opened automatically (customer 3's open case got a note instead). Nothing is released or closed by the system.", scroll_to="text=Review queue")
    screen(pg, "C2", "Samir Example", "1994-02-03", "SE", dob_ver=True)
    shot(pg, 7, "Customer 2 (cleared as a different person) is unaffected: a delisting doesn't change who someone is, so the suppression still holds.", scroll_to="text=Suppressed")
    t = api.post("/v1/admin/snapshots", headers={"X-API-Key": "demo-nordbank-admin"}, json=json.loads(eu_v2_truncated().model_dump_json())).json()

    api.post("/v1/admin/sources/MOCK-PEP/availability", headers={"X-API-Key": "demo-nordbank-admin"}, json={"available": False, "note": "demo outage"})
    screen(pg, "C5", "Anna Andersson", "1990-01-01", "SE")
    shot(pg, 8, "The live PEP provider goes down. An ordinary customer → <strong>SCREENING_INCOMPLETE</strong>, never 'no match'. Retry when the source recovers.")
    api.post("/v1/admin/sources/MOCK-PEP/availability", headers={"X-API-Key": "demo-nordbank-admin"}, json={"available": True})

    login(pg, "demo-nordbank-olof")
    pg.goto(f"{BASE}/ui/audit")
    shot(pg, 9, "Auditor view: every screening, decision, delisting and outage is in a <strong>hash-chained audit log</strong>; editing any past entry breaks the chain.")
    ctx.close()
    b.close()

video = None
print(json.dumps({"shots": shots, "truncated_status": t.get("status"), "delisting": r.get("delisted")}))
