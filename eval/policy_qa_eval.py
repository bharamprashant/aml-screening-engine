"""Eval for the policy Q&A (own data, written by the author: a design check, not a benchmark).

Answerable questions must return the passage that contains the expected phrase within the top results;
out-of-scope questions must be refused. Run: PYTHONPATH=. .venv/bin/python -m eval.policy_qa_eval
"""
from nexus import policy_qa

ANSWERABLE = [  # (question, phrase that must appear in a returned passage)
    ("What does the match code TOKEN_REORDER mean?", "Same name parts in a different order"),
    ("What is DOB_MISMATCH worth in points?", "-25"),
    ("Who has to agree before a strong match can be closed?", "two **different** reviewers"),
    ("How long must a reviewer's written reason be?", "at least 15 characters"),
    ("When does a cleared false positive stop being cleared?", "customer data **and** the list entry are unchanged"),
    ("What happens when a closed case is changed?", "A closed case cannot be changed"),
    ("Does Nexus store what a visitor types into Try it?", "nothing** about the input"),
    ("Which roles do the public playground keys have?", "analyst, reviewer and auditor keys only"),
    ("What score cap applies when only one name part lines up?", "capped at 60"),
    ("Does the audit hash chain make tampering impossible?", "edits evident, not impossible"),
    ("Why is an absent list entry not treated as delisting?", "absence"),
    ("Does Assist run on a language model by default?", "deterministic"),
    ("What are the three result axes?", "three"),
    ("How does a transliteration variant score?", "transliteration variant 0.90"),
    ("What does HELD_FOR_REVIEW mean?", "does not let DOB/nationality evidence alone clear"),
    ("Who anchors the audit log head hash in production?", "WORM"),
    ("How is evidence turned into points instead of a probability?", "points"),
    ("What is the risk if someone types a real person into the playground?", "deleted within about 24 hours"),
    ("What happens when a list source is down?", "never `NO_MATCH_FOUND`"),
    ("What does the audit chain prove?", "reports the first event whose link or content does not match"),
    ("Who must approve a strong match?", "Two different people"),
    ("Who can verify the audit chain?", "auditor, MLRO and admin"),
    ("Can an MCP tool close a case?", "no tool that decides"),
    ("What is the investigator agent allowed to do?", "fixed step limit"),
    ("What does NO_MATCH_FOUND mean?", "not a statement that the customer carries no financial-crime risk"),
]
OUT_OF_SCOPE = [
    "What does Article 17 of the AMLR say about beneficial ownership?",
    "What is the capital of Sweden?",
    "How do I bake sourdough bread?",
    "Which companies compete with Verified?",
    "What is the maximum fine under the EU AI Act?",
    "Who won the football match yesterday?",
    "Explain how transformers work in machine learning",
    "How much does a Render instance cost per month?",
]


def run(verbose: bool = False) -> dict:
    hit1 = hit3 = 0
    misses = []
    for q, phrase in ANSWERABLE:
        res = policy_qa.ask(q, k=3)
        texts = [p["heading"] + " " + p["text"] for p in res["passages"]]
        ok1 = bool(texts) and phrase.lower() in texts[0].lower()
        ok3 = any(phrase.lower() in t.lower() for t in texts)
        hit1 += ok1
        hit3 += ok3
        if not ok3:
            misses.append((q, res["answered"]))
    refused = 0
    wrong = []
    for q in OUT_OF_SCOPE:
        res = policy_qa.ask(q)
        if not res["answered"]:
            refused += 1
        else:
            wrong.append((q, res["passages"][0]["heading"]))
    out = {"answerable": len(ANSWERABLE), "top1": hit1, "top3": hit3, "out_of_scope": len(OUT_OF_SCOPE),
           "correctly_refused": refused, "missed": misses, "wrongly_answered": wrong,
           "chunks": len(policy_qa.index().chunks)}
    return out


if __name__ == "__main__":
    r = run()
    print(f"chunks {r['chunks']}; answerable top-1 {r['top1']}/{r['answerable']}, top-3 {r['top3']}/{r['answerable']}; "
          f"out of scope refused {r['correctly_refused']}/{r['out_of_scope']}")
    for m in r["missed"]:
        print("MISS", m)
    for w in r["wrongly_answered"]:
        print("ANSWERED OUT-OF-SCOPE", w)
