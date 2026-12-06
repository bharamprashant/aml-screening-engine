"""Small public reference tables.

EU high-risk third countries (AML/CFT strategic deficiencies): Delegated Regulation (EU) 2016/1675 as
amended, latest amendments found: (EU) 2026/46 and 2026/83, in force 29 January 2026, 26 jurisdictions.
Taken from a law-firm summary (Bird & Bird) of the Regulations, not from EUR-Lex directly. The list
changes several times a year: re-check https://finance.ec.europa.eu before relying on it.
A listed country is an EDD indicator, never a fraud finding.
"""

from __future__ import annotations

EU_HIGH_RISK_AS_OF = "2026-01-29"
EU_HIGH_RISK_SOURCE = "Delegated Regulation (EU) 2016/1675 as amended by 2026/46 and 2026/83"

EU_HIGH_RISK = {
    "AF": "Afghanistan", "DZ": "Algeria", "AO": "Angola", "BO": "Bolivia", "VG": "British Virgin Islands",
    "CM": "Cameroon", "CI": "Côte d'Ivoire", "KP": "Democratic People's Republic of Korea",
    "CD": "Democratic Republic of the Congo", "HT": "Haiti", "IR": "Iran", "KE": "Kenya", "LA": "Laos",
    "LB": "Lebanon", "MC": "Monaco", "MM": "Myanmar", "NA": "Namibia", "NP": "Nepal",
    "RU": "Russian Federation", "SS": "South Sudan", "SY": "Syria", "TT": "Trinidad and Tobago",
    "VU": "Vanuatu", "VE": "Venezuela", "VN": "Vietnam", "YE": "Yemen",
}


def is_eu_high_risk(country: str | None) -> bool:
    return bool(country) and country.upper() in EU_HIGH_RISK
