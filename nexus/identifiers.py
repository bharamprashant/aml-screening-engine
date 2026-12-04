"""Identifier handling: validate format, never store raw values, compare by blind index.

* A checksum proves format, not ownership. Validity is reported, never treated as identity.
* Customer identifiers are stored only as (a) a keyed HMAC blind index, separated per
  tenant, and (b) a masked display form. The raw value is never persisted or logged.
* Comparison with reference data happens by computing the same HMAC over the reference
  identifier (public list data) with the tenant's key.
* Identifiers are never fuzzy-matched.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from datetime import date


def tenant_key(tenant) -> bytes:
    """Key for a tenant's identifier blind index.

    Production: derived from NEXUS_MASTER_KEY (a server secret, never in the database), so a
    stolen database alone cannot be used to test guessed identifiers. Local/demo: a per-tenant
    random key stored with the tenant. Key rotation is an M2 item (re-index on rotation).
    """
    master = os.environ.get("NEXUS_MASTER_KEY")
    if master:
        return hmac.new(master.encode(), b"nexus-bidx-v1:" + tenant.id.encode(), hashlib.sha256).digest()
    if not tenant.hmac_key_hex:
        raise RuntimeError("NEXUS_MASTER_KEY is not set and this tenant has no local key")
    return bytes.fromhex(tenant.hmac_key_hex)


def normalise(id_type: str, issuer: str, value: str) -> str:
    return f"{id_type.lower()}|{issuer.upper()}|{re.sub(r'[^0-9A-Za-z]', '', value).upper()}"


def blind_index(tenant_key: bytes, id_type: str, issuer: str, value: str) -> str:
    return hmac.new(tenant_key, normalise(id_type, issuer, value).encode(), hashlib.sha256).hexdigest()


def mask(value: str) -> str:
    v = re.sub(r"\s", "", value)
    return "•" * max(len(v) - 4, 0) + v[-4:] if len(v) > 4 else "••••"


# ---------- Swedish personnummer / samordningsnummer (format + checksum only) ----------

def _luhn_ok(digits10: str) -> bool:
    total = 0
    for i, ch in enumerate(digits10):
        n = int(ch) * (2 if i % 2 == 0 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def validate_se_personal_number(value: str) -> tuple[bool, str]:
    """Return (valid, kind). Accepts YYYYMMDD-NNNN, YYMMDD-NNNN, with or without separator.

    kind is 'personnummer' or 'samordningsnummer' (day + 60). Validity says nothing
    about whether the number belongs to the person presenting it.
    """
    v = re.sub(r"[\s\-+]", "", value)
    if not re.fullmatch(r"\d{10}|\d{12}", v):
        return False, "invalid-format"
    ten = v[-10:]
    if not _luhn_ok(ten):
        return False, "invalid-checksum"
    yy, mm, dd = int(ten[0:2]), int(ten[2:4]), int(ten[4:6])
    kind = "personnummer"
    if dd > 60:
        dd -= 60
        kind = "samordningsnummer"
    year = int(v[0:4]) if len(v) == 12 else 2000 + yy
    try:
        date(year, mm, dd)
    except ValueError:
        if len(v) == 10:
            try:
                date(1900 + yy, mm, dd)
            except ValueError:
                return False, "invalid-date"
        else:
            return False, "invalid-date"
    return True, kind


def validate(id_type: str, issuer: str, value: str) -> tuple[bool, str]:
    if id_type == "national_id" and issuer.upper() == "SE":
        return validate_se_personal_number(value)
    if id_type == "lei":
        v = value.upper().replace(" ", "")
        if not re.fullmatch(r"[A-Z0-9]{18}\d{2}", v):
            return False, "invalid-format"
        num = "".join(str(int(c, 36)) for c in v)
        return (int(num) % 97 == 1), "lei" if int(num) % 97 == 1 else "invalid-checksum"
    if id_type == "passport":
        return (bool(re.fullmatch(r"[A-Z0-9]{5,12}", value.upper().replace(" ", ""))), "format-only")
    return True, "unchecked"
