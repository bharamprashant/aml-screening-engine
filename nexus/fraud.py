"""Fraud Hunter: link analysis, shared fraud markers and risk signals for onboarding applications.

Inspired by how fraud consortia work (Experian Hunter, Cifas, ThreatMetrix), built from public ideas
only and tested on synthetic data. Principles:

* Identifiers (phone, email, address, IBAN, device, IP, company number, directors) are normalised, then
  stored ONLY as keyed HMAC blind indexes. No raw value and no name is persisted. Two applications are
  linked when their blind indexes are equal (exact match after normalisation, never fuzzy).
* Everything is explainable: a score is the sum of coded reasons with weights, never a black box.
* The output is a referral for human review. It never declines anyone. A first-seen fraudster with a
  clean footprint cannot be found by links; that is what shared markers and device intelligence are for.
* Shared markers (consortium style) live in a closed group with their own key; members see a hit and its
  reason, not who contributed it or the raw identifier. Markers expire and can be disputed.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from amlscreen.normalize import fold
from .reference import EU_HIGH_RISK_AS_OF, is_eu_high_risk

KINDS = ("phone", "email", "address", "iban", "device", "ip", "company", "director")

# Weight of one shared identifier of this kind. Strong identifiers are hard to share by accident.
WEIGHT = {"iban": 45, "device": 35, "phone": 25, "email": 25, "director": 15, "address": 12, "company": 10, "ip": 5}
# An identifier seen on more distinct applications than this is "common" (registered-agent address,
# office or carrier-grade NAT IP, shared service number) and is heavily damped.
COMMON_AT = {"iban": 3, "device": 4, "phone": 4, "email": 2, "director": 6, "address": 12, "company": 3, "ip": 6}
STRONG = ("iban", "device", "phone", "email", "director", "company")   # edges used to walk the ring graph
MAX_REFS = 5
MAX_BFS = 500

DISPOSABLE = {"mailinator.com", "guerrillamail.com", "10minutemail.com", "tempmail.com", "yopmail.com",
              "sharklasers.com", "trashmail.com", "getnada.com"}

BANDS = ((70, "HIGH"), (40, "MEDIUM"), (15, "LOW"), (0, "CLEAR"))
ENGINE_VERSION = "fraud-0.1"


# ---------------------------------------------------------------- normalisation

def norm_phone(v: str) -> str | None:
    d = re.sub(r"\D", "", v or "")
    if d.startswith("00"):
        d = d[2:]
    d = d.lstrip("0")
    if len(d) < 7:
        return None
    return d[-9:]      # country-code insensitive: +46 70 123 45 67 equals 070-123 45 67


def norm_email(v: str) -> tuple[str | None, bool]:
    v = (v or "").strip().lower()
    if v.count("@") != 1:
        return None, False
    local, domain = v.split("@")
    local = local.split("+")[0]
    if domain in ("gmail.com", "googlemail.com"):
        local, domain = local.replace(".", ""), "gmail.com"
    if not local or "." not in domain:
        return None, False
    return f"{local}@{domain}", domain in DISPOSABLE


_UNIT = {"lgh", "apt", "apartment", "flat", "unit", "floor", "vån", "van", "co", "c", "o"}


def norm_address(v: str) -> str | None:
    toks = fold(v or "").split()
    out, skip = [], False
    for t in toks:
        if skip:
            skip = False
            continue
        if t in _UNIT:
            skip = t in ("lgh", "apt", "apartment", "flat", "unit")
            continue
        out.append(t)
    s = " ".join(out)
    s = re.sub(r"\b(\d{3}) (\d{2})\b", r"\1\2", s)       # 411 05 -> 41105
    return s if len(s) >= 6 else None


def iban_ok(v: str) -> bool:
    s = re.sub(r"\s", "", v or "").upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", s):
        return False
    r = s[4:] + s[:4]
    return int("".join(str(int(c, 36)) for c in r)) % 97 == 1


def norm_iban(v: str) -> str | None:
    s = re.sub(r"\s", "", v or "").upper()
    return s if iban_ok(s) else None


def norm_director(name: str, birth_year: int | None) -> str | None:
    toks = sorted(fold(name or "").split())
    if len(toks) < 2:
        return None
    return " ".join(toks) + (f"|{birth_year}" if birth_year else "")


def normalise(inp: dict) -> dict:
    """Raw application fields -> {kind: [normalised values]} plus flags. Invalid values are dropped and listed."""
    ids: dict[str, list[str]] = defaultdict(list)
    notes: list[str] = []
    flags = {"disposable_email": False}
    if inp.get("phone"):
        p = norm_phone(inp["phone"])
        ids["phone"].append(p) if p else notes.append("phone not usable")
    if inp.get("email"):
        e, disp = norm_email(inp["email"])
        if e:
            ids["email"].append(e)
            flags["disposable_email"] = disp
        else:
            notes.append("email not usable")
    if inp.get("address"):
        a = norm_address(inp["address"])
        ids["address"].append(a) if a else notes.append("address too short to compare")
    if inp.get("iban"):
        i = norm_iban(inp["iban"])
        ids["iban"].append(i) if i else notes.append("IBAN failed format/checksum")
    if inp.get("device_id"):
        ids["device"].append(str(inp["device_id"]).strip().lower())
    if inp.get("ip"):
        ids["ip"].append(str(inp["ip"]).strip())
    if inp.get("company_no"):
        c = re.sub(r"\D", "", str(inp["company_no"]))
        ids["company"].append(c) if len(c) >= 6 else notes.append("company number not usable")
    if inp.get("name"):
        last = fold(inp["name"]).split()
        if len(last) >= 2:
            ids["surname"].append(last[-1])     # used only to soften household overlaps, never to link
    for d in inp.get("directors") or []:
        n = norm_director(d.get("name", ""), d.get("birth_year"))
        if n:
            ids["director"].append(n)
    return {"ids": {k: sorted(set(v)) for k, v in ids.items()}, "flags": flags, "notes": notes}


# ---------------------------------------------------------------- keys and hashing

def _master() -> bytes | None:
    m = os.environ.get("NEXUS_MASTER_KEY")
    return m.encode() if m else None


def group_key(group_id: str) -> bytes:
    """Key shared by the members of one closed fraud group. Local/test fallback is not secret."""
    return hmac.new(_master() or b"nexus-dev-only-not-secret", b"nexus-fraudgrp-v1:" + group_id.encode(),
                    hashlib.sha256).digest()


def hid(key: bytes, kind: str, value: str) -> str:
    return hmac.new(key, f"{kind}|{value}".encode(), hashlib.sha256).hexdigest()


def hash_ids(key: bytes, norm_ids: dict[str, list[str]]) -> dict[str, list[str]]:
    return {k: [hid(key, k, v) for v in vals] for k, vals in norm_ids.items()}


# ---------------------------------------------------------------- the book (who applied before)

@dataclass
class App:
    ref: str
    ts: datetime
    ids: dict[str, list[str]]                 # kind -> blind indexes
    status: str = "OPEN"                      # OPEN | CONFIRMED_FRAUD | CLEARED
    country: str | None = None
    company_age_days: int | None = None
    entity_type: str = "person"


class Book:
    def __init__(self):
        self.apps: dict[str, App] = {}
        self.inv: dict[tuple[str, str], set[str]] = defaultdict(set)

    def add(self, a: App) -> None:
        if a.ref in self.apps:
            self.remove(a.ref)
        self.apps[a.ref] = a
        for k, vals in a.ids.items():
            for h in vals:
                self.inv[(k, h)].add(a.ref)

    def remove(self, ref: str) -> None:
        a = self.apps.pop(ref, None)
        if a:
            for k, vals in a.ids.items():
                for h in vals:
                    self.inv[(k, h)].discard(ref)

    def set_status(self, ref: str, status: str) -> None:
        if ref in self.apps:
            self.apps[ref].status = status


def band_for(score: int) -> str:
    return next(name for floor, name in BANDS if score >= floor)


# ---------------------------------------------------------------- assessment

def _unique_edges(edges):
    """Each connection once: A-B and B-A through the same identifier are the same link."""
    seen, out = set(), []
    for a, b, k in edges:
        key = (frozenset((a, b)), k)
        if key not in seen:
            seen.add(key)
            out.append((a, b, k))
    return out


def assess(book: Book, app: App, *, flags: dict | None = None, marker_hits: list[dict] | None = None,
           sanctions_outcome: str | None = None, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    flags = flags or {}
    reasons: list[dict] = []
    total = 0

    def add(code: str, weight: float, detail: str, refs: list[str] | None = None):
        nonlocal total
        w = int(round(weight))
        total += w
        reasons.append({"code": code, "weight": w, "detail": detail, "refs": (refs or [])[:MAX_REFS]})

    # 1. direct links through shared identifiers
    commons: list[str] = []
    my_surname = set(app.ids.get("surname", []))
    shared_kinds: dict[str, set[str]] = defaultdict(set)      # other application -> kinds shared with it
    for kind in KINDS:
        for h in app.ids.get(kind, []):
            others = book.inv.get((kind, h), set()) - {app.ref}
            if not others:
                continue
            n = len(others) + 1
            if n > COMMON_AT[kind] and not any(book.apps[r].status == "CONFIRMED_FRAUD" for r in others):
                commons.append(kind)
                add("COMMON_IDENTIFIER", WEIGHT[kind] * 0.15,
                    f"{kind} is shared by {n} applications, which is common for a service or office address, so it counts little",
                    sorted(others))
                continue
            for o in others:
                shared_kinds[o].add(kind)
            cleared = sum(1 for r in others if book.apps[r].status == "CLEARED")
            household = kind in ("address", "phone", "device") and my_surname and all(
                my_surname & set(book.apps[r].ids.get("surname", [])) for r in others)
            w = WEIGHT[kind] * min(1 + 0.25 * (len(others) - 1), 2.0)
            note = ""
            if cleared == len(others):
                w *= 0.4
                note = ", all previously cleared by a reviewer"
            elif household:
                w *= 0.5
                note = ", same surname, so a household pattern is likely"
            add(f"SHARED_{kind.upper()}", w, f"{kind} also appears on {len(others)} other application(s){note}", sorted(others))
    combo = [o for o, ks in shared_kinds.items() if len(ks - {"ip"}) >= 2
             and not (my_surname & set(book.apps[o].ids.get("surname", [])) and ks <= {"address", "phone", "device"})]
    if combo:
        add("MULTIPLE_SHARED_IDENTIFIERS", 15, f"shares two or more different identifiers with the same application(s)", sorted(combo))

    # 2. ring graph over strong identifiers (breadth first, depth 2)
    seen = {app.ref: 0}
    edges: list[tuple[str, str, str]] = []
    q = deque([app.ref])
    visited = 0

    def holders(kind: str, h: str) -> set[str]:
        return book.inv.get((kind, h), set()) | ({app.ref} if h in app.ids.get(kind, []) else set())

    while q and visited < MAX_BFS:
        r = q.popleft()
        visited += 1
        depth = seen[r]
        if depth >= 2:
            continue
        ids = app.ids if r == app.ref else book.apps[r].ids
        for kind in STRONG:
            for h in ids.get(kind, []):
                grp = holders(kind, h)
                if len(grp) > COMMON_AT[kind] and not any(
                        book.apps[x].status == "CONFIRMED_FRAUD" for x in grp if x != app.ref):
                    continue
                for o in grp:
                    if o == r:
                        continue
                    edges.append((r, o, kind))
                    if o not in seen:
                        seen[o] = depth + 1
                        q.append(o)
    members = [r for r in seen if r != app.ref]
    confirmed_direct = [r for r in members if seen[r] == 1 and book.apps[r].status == "CONFIRMED_FRAUD"]
    confirmed_indirect = [r for r in members if seen[r] == 2 and book.apps[r].status == "CONFIRMED_FRAUD"]
    if confirmed_direct:
        add("CONNECTED_TO_CONFIRMED_FRAUD", 40, f"shares a strong identifier with {len(confirmed_direct)} application(s) confirmed as fraud", confirmed_direct)
    elif confirmed_indirect:
        add("LINKED_VIA_CONFIRMED_FRAUD", 20, f"linked through another application to {len(confirmed_indirect)} confirmed fraud application(s)", confirmed_indirect)
    size = len(members) + 1
    if size >= 3:
        add("RING_MEMBER", min(8 * (size - 2), 24), f"part of a connected group of {size} applications", members)
    if size >= 5:
        add("FRAUD_RING_SUSPECTED", 10, f"{size} applications are connected through shared strong identifiers", members)

    # 3. velocity: several applications from the same device or IP in 24 hours
    window = now - timedelta(hours=24)
    recent: set[str] = set()
    for kind in ("device", "ip"):
        for h in app.ids.get(kind, []):
            if len(book.inv.get((kind, h), set())) + 1 > COMMON_AT[kind] * 3:
                continue
            recent |= {r for r in book.inv.get((kind, h), set()) - {app.ref} if book.apps[r].ts >= window}
    if len(recent) >= 2:
        add("VELOCITY", 15, f"{len(recent) + 1} applications from the same device or IP within 24 hours", sorted(recent))

    # 4. shared markers (consortium style)
    if marker_hits:
        first = 55 + 10 * (min(len(marker_hits), 3) - 1)
        kinds = sorted({m["kind"] for m in marker_hits})
        add("MARKER_HIT", first, f"{len(marker_hits)} identifier(s) ({', '.join(kinds)}) are on a shared fraud marker list; "
            f"reasons: {', '.join(sorted({m['reason'] for m in marker_hits}))}")

    # 5. risk signals
    if flags.get("disposable_email"):
        add("DISPOSABLE_EMAIL", 10, "email domain is a disposable-mailbox service")
    if is_eu_high_risk(app.country):
        add("HIGH_RISK_COUNTRY", 8, f"country {app.country} is on the EU high-risk third-country list (as of {EU_HIGH_RISK_AS_OF}); an EDD indicator, not a fraud finding")
    if app.entity_type == "organisation" and app.company_age_days is not None and app.company_age_days < 180:
        add("YOUNG_COMPANY", 10, f"company registered {app.company_age_days} days ago")
    if sanctions_outcome == "STRONG_MATCH_PENDING_REVIEW":
        add("SANCTIONS_STRONG_MATCH", 40, "name screening produced a strong match pending review")
    elif sanctions_outcome == "POTENTIAL_MATCH":
        add("SANCTIONS_POTENTIAL_MATCH", 15, "name screening produced a potential match")

    score = min(100, total)
    band = band_for(score)
    reasons.sort(key=lambda r: -r["weight"])
    return {
        "engine_version": ENGINE_VERSION, "score": score, "band": band,
        "action": "REFER_FOR_REVIEW" if band in ("MEDIUM", "HIGH") else ("NOTE_ONLY" if band == "LOW" else "NONE"),
        "reasons": reasons,
        "ring": {"size": size, "members": members[:20], "edges": [{"from": a, "to": b, "via": k} for a, b, k in _unique_edges(edges)[:60]]},
        "common_identifiers": sorted(set(commons)),
        "limits": "Links only show connections to applications already seen. A first-time fraudster with a clean footprint "
                  "is not found by this check. The result is a referral for a person to decide, never an automatic decline.",
    }
