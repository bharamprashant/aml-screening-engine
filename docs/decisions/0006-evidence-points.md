# ADR 0006: Transparent evidence points, not a probability

**Status:** accepted, 4 Dec 2026

**Plain English:** each attribute adds or subtracts a few points, and the reviewer sees them all. The total is a rule score to sort and explain. It is not "x% likely to be the same person".

| Evidence | Points |
|---|---|
| Name similarity ≥ 97 / ≥ strong threshold | +2 / +1 |
| Exact date of birth agrees / only the year can be compared and agrees | +3 / +1 |
| DOB same year, other day, or years one apart (possible data error) / clearly different | −2 / −4 |
| Nationality agrees / differs (weak: dual nationality) | +1 / −1 |
| Identifier of the same type and issuer equal: verified / unverified | +5 / +2 |
| Identifier differs: verified national ID / verified passport (may be renewed) / unverified | −5 / −3 / −1 |
| Missing on either side | 0 (unknown is not a disagreement) |

The candidate *state* comes from explicit rules (see `nexus/evidence.py`), not from a threshold on the total.

**To do:** calibrate against a labelled set before anyone reads the total as confidence.
