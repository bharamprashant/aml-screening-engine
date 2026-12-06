"""Synthetic applications for the Fraud Hunter demo, tests and evaluation. Everything is fictional:
phone numbers use reserved-looking ranges, emails use example.* domains, IBANs are generated with
valid checksums but belong to nobody, names are random syllables.

Population: benign people (some with innocent overlaps such as families sharing an address, a shared
household phone, a shared family tablet, companies at a registered-agent address) and fraud rings of four
shapes: mule ring (shared IBAN), device farm (shared device), synthetic identities (shared phone and
address), and chain ring (A-B share phone, B-C share email, C-D share IBAN).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

_SYL = "ka lo mi ra to ne su vi an er ol ma di fe go hu in jo le".split()
_STREETS = "Björkgatan Ekvägen Lindallén Storgatan Kyrkvägen Parkgatan Skolgränd Hamnplan Ängsvägen Tallstigen".split()
_CITIES = [("41105", "Göteborg"), ("11122", "Stockholm"), ("21120", "Malmö"), ("75320", "Uppsala"), ("58222", "Linköping")]
_MAIL = ["example.org", "example.net", "mail.example", "post.example"]
_COUNTRIES = ["SE"] * 18 + ["NO", "FI", "DK", "RU", "VN", "LB", "KE"]


def make_iban(n: int) -> str:
    """Valid-checksum Swedish-format IBAN for a fictional account number."""
    bban = f"{(n * 7919) % 10**20:020d}"
    check = 98 - int("".join(str(int(c, 36)) for c in bban + "SE00")) % 97
    return f"SE{check:02d}{bban}"


@dataclass
class SynthApp:
    ref: str
    inp: dict
    label: str                 # benign | fraud
    group: str = ""            # ring id or household id
    index_in_group: int = 0
    tags: list[str] = field(default_factory=list)


class Gen:
    def __init__(self, seed: int = 7):
        self.r = random.Random(seed)
        self.n = 0

    def _w(self, k=2):
        return "".join(self.r.choice(_SYL) for _ in range(k)).title()

    def person(self, surname=None):
        self.n += 1
        zip_, city = self.r.choice(_CITIES)
        return {
            "name": f"{self._w()} {surname or self._w(3)}",
            "phone": f"+4670{self.r.randint(1000000, 9999999)}",
            "email": f"{self._w().lower()}{self.n}@{self.r.choice(_MAIL)}",
            "address": f"{self.r.choice(_STREETS)} {self.r.randint(1, 120)}, {zip_} {city}",
            "iban": make_iban(self.n * 31 + self.r.randint(0, 9)),
            "device_id": f"dev-{self.r.getrandbits(48):012x}",
            "ip": f"198.51.{self.r.randint(0, 255)}.{self.r.randint(1, 254)}",
            "country": self.r.choice(_COUNTRIES), "entity_type": "person",
        }

    def build(self, n_benign=500, n_rings=14):
        out: list[SynthApp] = []
        # benign singles
        for i in range(n_benign):
            out.append(SynthApp(f"B{i:04d}", self.person(), "benign"))
        # innocent overlaps
        for h in range(int(n_benign * 0.08)):                       # families: same surname + address, sometimes phone
            base = self.person()
            fam = [base]
            for _ in range(self.r.randint(1, 3)):
                m = self.person(surname=base["name"].split()[-1])
                m["address"] = base["address"]
                if self.r.random() < 0.25:
                    m["phone"] = base["phone"]
                fam.append(m)
            for j, m in enumerate(fam):
                out.append(SynthApp(f"H{h:03d}-{j}", m, "benign", f"fam{h}", j, ["family"]))
        for k in range(int(n_benign * 0.02)):                       # shared family tablet
            a, b = self.person(), self.person()
            b["device_id"] = a["device_id"]
            out += [SynthApp(f"T{k:03d}-0", a, "benign", f"tab{k}", 0, ["shared_device"]),
                    SynthApp(f"T{k:03d}-1", b, "benign", f"tab{k}", 1, ["shared_device"])]
        agent = f"Box 1234, 41105 Göteborg"                       # registered-agent address, many companies
        for c in range(40):
            co = self.person()
            co.update({"entity_type": "organisation", "address": agent, "company_no": f"5590{self.r.randint(100000, 999999)}",
                       "company_age_days": self.r.randint(200, 4000), "directors": [{"name": self.person()["name"], "birth_year": self.r.randint(1950, 1995)}]})
            out.append(SynthApp(f"C{c:03d}", co, "benign", "agent", c, ["registered_agent"]))
        # fraud rings
        shapes = ["mule", "farm", "synthetic", "chain"]
        for g in range(n_rings):
            shape = shapes[g % 4]
            size = self.r.randint(3, 8)
            members = [self.person() for _ in range(size)]
            if shape == "mule":
                for m in members:
                    m["iban"] = members[0]["iban"]
            elif shape == "farm":
                for m in members:
                    m["device_id"] = members[0]["device_id"]
            elif shape == "synthetic":
                for m in members:
                    m["phone"], m["address"] = members[0]["phone"], members[0]["address"]
            else:
                for i in range(1, size):
                    key = ("phone", "email", "iban")[(i - 1) % 3]
                    members[i][key] = members[i - 1][key]
            for i, m in enumerate(members):
                out.append(SynthApp(f"F{g:02d}-{i}", m, "fraud", f"ring{g}", i, [shape]))
        self.r.shuffle(out)
        # keep ring and household members in their natural order relative to each other
        buckets: dict[str, list[SynthApp]] = {}
        for a in out:
            if a.group:
                buckets.setdefault(a.group, []).append(a)
        for g in buckets.values():
            g.sort(key=lambda a: a.index_in_group)
        pos = {id(a): i for i, a in enumerate(out)}
        slots = {g: sorted(pos[id(a)] for a in v) for g, v in buckets.items()}
        res = list(out)
        for g, v in buckets.items():
            for slot, a in zip(slots[g], v):
                res[slot] = a
        return res
