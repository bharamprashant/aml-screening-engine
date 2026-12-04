"""UI strings in English and Swedish.

Swedish strings are a MACHINE DRAFT and need review by a native speaker before any
customer use (master prompt v2, change #13).
"""

STRINGS = {
    "app": ("AML Nexus", "AML Nexus"),
    "prototype": ("Prototype: synthetic customers, official public lists where loaded. Not certified, not production-ready.",
                  "Prototyp: syntetiska kunder, officiella offentliga listor där de laddats. Inte certifierad, inte produktionsklar."),
    "dashboard": ("Dashboard", "Översikt"),
    "screen": ("Screen a customer", "Screena en kund"),
    "audit": ("Audit trail", "Granskningslogg"),
    "logout": ("Log out", "Logga ut"),
    "sources": ("Source health", "Källstatus"),
    "cases": ("Review queue", "Granskningskö"),
    "recent": ("Recent screenings", "Senaste screeningar"),
    "customer_ref": ("Customer reference", "Kundreferens"),
    "name": ("Name", "Namn"),
    "type": ("Type", "Typ"),
    "person": ("Person", "Person"),
    "organisation": ("Organisation", "Organisation"),
    "dob": ("Date of birth (YYYY or YYYY-MM-DD)", "Födelsedatum (ÅÅÅÅ eller ÅÅÅÅ-MM-DD)"),
    "dob_verified": ("Date of birth verified against an ID document or eID", "Födelsedatum verifierat mot ID-handling eller e-legitimation"),
    "nationality": ("Nationality (ISO code, e.g. SE)", "Medborgarskap (ISO-kod, t.ex. SE)"),
    "identifier": ("Identifier (optional)", "Identitetsuppgift (valfritt)"),
    "id_verified": ("Identifier verified by an authorised source", "Uppgiften verifierad av en behörig källa"),
    "run": ("Run screening", "Kör screening"),
    "outcome": ("Outcome", "Resultat"),
    "job_health": ("Coverage", "Täckning"),
    "candidates": ("Candidates", "Kandidater"),
    "evidence": ("Evidence", "Underlag"),
    "designations": ("Designations by authority", "Listningar per myndighet"),
    "decide": ("Record decision", "Registrera beslut"),
    "reason": ("Reason (which evidence and document you relied on)", "Motivering (vilket underlag och dokument du använt)"),
    "assist": ("Assist: draft summary (does not decide)", "Assist: utkast till sammanfattning (fattar inga beslut)"),
    "abstained": ("Assist abstained", "Assist avstod"),
    "next_step": ("Suggested next step", "Föreslaget nästa steg"),
    "no_match_note": ("No candidate within the completed scope. This is not a statement that the customer carries no financial-crime risk.",
                      "Ingen kandidat inom den genomförda omfattningen. Det betyder inte att kunden saknar risk för ekonomisk brottslighet."),
    "incomplete_note": ("At least one required source was unavailable or stale. This screening is NOT a clear result; retry when sources recover.",
                        "Minst en obligatorisk källa var otillgänglig eller inaktuell. Screeningen är INTE ett klart resultat; försök igen när källorna fungerar."),
    "login": ("Sign in with your API key", "Logga in med din API-nyckel"),
    "similarity_note": ("Name similarity is not identity. Read the evidence.", "Namnlikhet är inte identitet. Läs underlaget."),
}


def t(key: str, lang: str = "en") -> str:
    en, sv = STRINGS.get(key, (key, key))
    return sv if lang == "sv" else en
