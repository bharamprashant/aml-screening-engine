"""AML Nexus command line.

  python -m nexus init                         create tables (DB from NEXUS_DATABASE_URL, default sqlite:///./nexus.db)
  python -m nexus seed-demo                    synthetic sources + two fictional tenants + demo keys
  python -m nexus tenant --id ID --name NAME --sources UN,EU,OFAC [--auto-discount]
  python -m nexus key --tenant ID --user NAME --role analyst|reviewer|mlro|auditor|admin
  python -m nexus lists fetch UN|EU|OFAC       download the official list, parse, ingest, rescreen
  python -m nexus lists import UN|EU|OFAC FILE parse a downloaded file, ingest, rescreen
  python -m nexus lists approve SNAPSHOT_ID --reason "..."   publish a quarantined snapshot after checking
  python -m nexus serve [--port 8000]          run the API and UI
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import http.cookiejar
import urllib.request

from . import monitoring, sources
from .adapters import MAX_BYTES, eu, ofac, un
from .db import make_engine, make_sessionmaker
from .fixtures import create_key, create_tenant, seed_demo
from .policy import SourceRequirement, TenantPolicy

ADAPTERS = {"UN": un, "EU": eu, "OFAC": ofac}
def _eu_url() -> str:
    """The EU FSF file is served to registered users with a personal token in the address. The shared public token
    used by default can be blocked at any time; set NEXUS_EU_FSF_TOKEN (a repository secret) to use your own."""
    import os
    token = os.environ.get("NEXUS_EU_FSF_TOKEN", "").strip() or "dG9rZW4tMjAxNw"
    return f"https://webgate.ec.europa.eu/fsd/fsf/public/files/xmlFullSanctionsList_1_1/content?token={token}"


OFFICIAL_URLS = {
    "UN": "https://scsanctions.un.org/resources/xml/en/consolidated.xml",
    "EU": _eu_url(),
    "OFAC": "https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/SDN.XML",
}


class SourceUnavailable(Exception):
    """The official site answered, but not with the list (a web page, an error, a block)."""


def looks_like_web_page(data: bytes) -> bool:
    head = data[:400].lstrip(b"\xef\xbb\xbf \r\n\t").lower()
    return head.startswith((b"<!doctype html", b"<html", b"<head", b"<body"))


def download(url: str, attempts: int = 3, wait: float = 20.0) -> bytes:
    """Fetch an official list. Retries a few times, and refuses a web page in place of the list, so a bot
    challenge or maintenance page can never be mistaken for data (nothing is ingested, nobody is delisted)."""
    last = "unknown"
    for n in range(attempts):
        if n:
            time.sleep(wait * n)
        req = urllib.request.Request(url, headers={"User-Agent": "aml-nexus/0.1 (+https://github.com/bharamprashant/aml-screening-engine)",
                                                   "Accept": "application/xml, text/xml;q=0.9, */*;q=0.1"})
        try:
            # A cookie jar lets a site that sets a cookie on its first redirect (and loops without it) answer
            # the second request. Cookies live for this one download only.
            opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            with opener.open(req, timeout=120) as r:   # nosec: fixed official URLs only
                data = r.read(MAX_BYTES + 1)
        except Exception as e:
            last = f"{type(e).__name__}: {e}"[:200]
            continue
        if len(data) > MAX_BYTES:
            raise ValueError("download exceeds size cap")
        if looks_like_web_page(data):
            last = "the site returned a web page instead of the list (maintenance, bot check or a changed address)"
            continue
        return data
    raise SourceUnavailable(last)


def _ingest(S, authority: str, data: bytes) -> int:
    snap = ADAPTERS[authority].parse(data)
    with S.begin() as s:
        res = sources.ingest(s, snap, actor="cli")
        res["monitoring"] = monitoring.on_list_change(s, res, authority)
    print(json.dumps({k: (v if not isinstance(v, list) else len(v)) for k, v in res.items() if k != "monitoring"}))
    print("monitoring:", json.dumps({k: (v if isinstance(v, int) else len(v)) for k, v in res["monitoring"].items()}))
    if res["status"] == "QUARANTINED":
        print(f"QUARANTINED: {res.get('note') or 'see the snapshot note'}\nCheck the authority's official removal notices, then run:\n"
              f"  python -m nexus lists approve {res['snapshot_id']} --reason \"<what you checked>\"")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="nexus")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("seed-demo")
    sub.add_parser("public-setup")
    sub.add_parser("playground-reset")
    t = sub.add_parser("tenant")
    t.add_argument("--id", required=True); t.add_argument("--name", required=True)
    t.add_argument("--sources", default="UN,EU"); t.add_argument("--auto-discount", action="store_true")
    t.add_argument("--max-age-hours", type=int, default=48)
    k = sub.add_parser("key")
    k.add_argument("--tenant", required=True); k.add_argument("--user", required=True)
    k.add_argument("--role", required=True, choices=["analyst", "reviewer", "mlro", "auditor", "admin"])
    li = sub.add_parser("lists")
    lsub = li.add_subparsers(dest="lcmd", required=True)
    f = lsub.add_parser("fetch"); f.add_argument("authority", choices=list(ADAPTERS))
    i = lsub.add_parser("import"); i.add_argument("authority", choices=list(ADAPTERS)); i.add_argument("file")
    a = lsub.add_parser("approve"); a.add_argument("snapshot_id", type=int); a.add_argument("--reason", required=True)
    import os
    sv = sub.add_parser("serve"); sv.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")))
    sv.add_argument("--host", default=os.environ.get("NEXUS_HOST", "127.0.0.1"))
    args = ap.parse_args(argv)

    S = make_sessionmaker(make_engine())
    if args.cmd == "init":
        print("database ready")
    elif args.cmd == "seed-demo":
        with S.begin() as s:
            keys = seed_demo(s)
        from .fixtures import demo_mode
        print("Demo data loaded (fictional tenants)." + (" Predictable LOCAL DEMO keys:" if demo_mode() else
              " Random keys, shown ONCE. Store them in a password manager; they cannot be recovered:"))
        for who, key in keys.items():
            print(f"  {who:28} {key}")
    elif args.cmd in ("public-setup", "playground-reset"):
        from . import public
        with S.begin() as s:
            from .fixtures import un_v1, eu_v1, pep_v1
            for snap, kind in ((un_v1(), "snapshot"), (eu_v1(), "snapshot"), (pep_v1(), "live")):
                sources.register_source(s, snap.authority, kind)
                res = sources.ingest(s, snap, actor="public-setup", kind=kind)
                if res["status"] == "UNCHANGED" or res.get("duplicate"):
                    sources.mark_checked(s, snap.authority)   # synthetic sources stay "fresh"
            public.ensure_public_tenants(s)
            out = public.reset_playground(s) if args.cmd == "playground-reset" else {"public tenants": "ready"}
        print(json.dumps(out))
    elif args.cmd == "tenant":
        pol = TenantPolicy(tenant_id=args.id, description=args.name,
                           required_sources=[SourceRequirement(authority=a.strip().upper(), max_age_hours=args.max_age_hours)
                                             for a in args.sources.split(",")],
                           auto_discount_on_contradiction=args.auto_discount, categories=["sanctions"])
        with S.begin() as s:
            for a in pol.authorities():
                sources.register_source(s, a, "snapshot")
            create_tenant(s, pol, args.name)
        print(f"tenant {args.id} ready, policy {pol.version()}")
    elif args.cmd == "key":
        with S.begin() as s:
            raw = create_key(s, args.tenant, args.user, args.role)
        print(f"API key for {args.user} ({args.role}) on {args.tenant} — shown once, store it securely:\n{raw}")
    elif args.cmd == "lists":
        if args.lcmd == "fetch":
            try:
                blob = download(OFFICIAL_URLS[args.authority])
            except SourceUnavailable as e:
                print(f"SOURCE_UNAVAILABLE {args.authority}: {e}. The previous snapshot stays current and nothing was changed or delisted; "
                      "mark the source unavailable in the admin API if screenings must report SCREENING_INCOMPLETE.")
                return 2
            return _ingest(S, args.authority, blob)
        if args.lcmd == "import":
            with open(args.file, "rb") as fh:
                return _ingest(S, args.authority, fh.read(MAX_BYTES + 1))
        if args.lcmd == "approve":
            with S.begin() as s:
                res = sources.approve_quarantined(s, args.snapshot_id, "cli", args.reason)
                from .db import SnapshotRow
                res["monitoring"] = monitoring.on_list_change(s, res, s.get(SnapshotRow, args.snapshot_id).authority)
            print(json.dumps({k: (v if not isinstance(v, (list, dict)) else len(v)) for k, v in res.items()}))
    elif args.cmd == "serve":
        import uvicorn
        uvicorn.run("nexus.api:create_app", factory=True, host=args.host, port=args.port,
                    proxy_headers=True, forwarded_allow_ips=os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
