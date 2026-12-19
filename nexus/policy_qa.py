"""Policy Q&A: retrieval-augmented answers from Nexus's own governance documents (no model, no network).

A small RAG pipeline you can read in one sitting:

    chunk the documents -> index (BM25) -> retrieve top passages -> check relevance -> quote them with sources
                                                                     \-> refuse when nothing relevant was found

Why extractive (quote, do not rewrite): the answer can only contain words that are in the source, so it
cannot invent a rule. A language model could be put behind the same retrieval step later; it would have to
pass the same grounding check as Assist (docs/decisions/0005-assist.md).

Why keyword (BM25) first: the questions are about exact terms (a match code, a role, a control name). Embeddings
help with paraphrase; adding them is a measured next step (eval/policy_qa_eval.py shows where keyword search misses).

The knowledge base is Nexus's own governance and design notes, not legal text. Questions about the law are refused.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
FILES = ["GOVERNANCE.md", "MATCH_CODES.md", "PUBLIC_USE.md", "DESIGN.md", "FRAUD_HUNTER.md", "POLICY_FAQ.md"]
FILES_GLOB = "decisions/*.md"
MAX_CHUNK = 900
MIN_SCORE = 3.0          # BM25 score the best passage must reach
MIN_COVERAGE = 0.5       # share of the question's content words the best passage must contain
STOP = set("a an and are as at be by can do does for from how i in is it its of on or that the there this to was what when where which who why will with you your should would could may not no if then than so any all about into over under between".split())


def _stem(w: str) -> str:
    """Very light stemming so 'stores/stored/storing' meet 'store'. Codes such as DOB_MISMATCH are left alone."""
    if "_" in w or len(w) <= 4:
        return w
    for suf in ("ing", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[: -len(suf)]
    return w


def tokens(text: str) -> list[str]:
    return [_stem(t) for t in re.findall(r"[a-z0-9_]+", text.lower()) if t not in STOP and len(t) > 1]


def _chunks_of(path: Path) -> list[dict]:
    rel = path.relative_to(DOCS).as_posix()
    out, heading, buf = [], path.stem, []

    def flush():
        text = "\n".join(buf).strip()
        buf.clear()
        if len(text) < 40:
            return
        parts, cur = [], ""
        for para in re.split(r"\n\s*\n", text):
            if cur and len(cur) + len(para) > MAX_CHUNK:
                parts.append(cur)
                cur = ""
            cur = (cur + "\n\n" + para).strip()
        if cur:
            parts.append(cur)
        for p in parts:
            out.append({"source": "docs/" + rel, "heading": heading, "text": p})

    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(#{1,3})\s+(.*)", line)
        if m:
            flush()
            heading = m.group(2).strip()
        else:
            buf.append(line)
    flush()
    return out


class Index:
    def __init__(self, chunks: list[dict]):
        self.chunks = chunks
        self.tf = [Counter(tokens(c["heading"] + " " + c["heading"] + " " + c["text"])) for c in chunks]   # heading counts double
        self.len = [sum(t.values()) for t in self.tf]
        self.avg = (sum(self.len) / len(self.len)) if self.len else 1.0
        df = Counter(w for t in self.tf for w in t)
        n = len(chunks)
        self.idf = {w: math.log(1 + (n - d + 0.5) / (d + 0.5)) for w, d in df.items()}

    def search(self, query: str, k: int = 3) -> list[tuple[float, float, dict]]:
        q = tokens(query)
        qset = set(q)
        if not qset:
            return []
        scored = []
        for i, tf in enumerate(self.tf):
            score = 0.0
            for w in qset:
                f = tf.get(w, 0)
                if f:
                    score += self.idf.get(w, 0.0) * (f * 2.5) / (f + 1.5 * (0.25 + 0.75 * self.len[i] / self.avg))
            if score > 0:
                cover = sum(1 for w in qset if w in tf) / len(qset)
                if any("_" in w and w in tf for w in qset):
                    cover = max(cover, 0.5)      # an exact code in the question and in the passage is strong evidence
                scored.append((score, cover, self.chunks[i]))
        scored.sort(key=lambda x: -(x[0] * (0.5 + x[1])))      # relevance, weighted by how much of the question the passage covers
        return scored[:k]


@lru_cache(maxsize=1)
def index() -> Index:
    paths = [DOCS / f for f in FILES] + sorted(DOCS.glob(FILES_GLOB))
    chunks = []
    for p in paths:
        if p.exists():
            chunks += _chunks_of(p)
    return Index(chunks)


def ask(question: str, k: int = 2) -> dict:
    """Return quoted passages with their sources, or a refusal. Never generates text of its own."""
    question = (question or "").strip()[:500]
    idx = index()
    hits = [h for h in idx.search(question, k=50) if h[1] >= MIN_COVERAGE][:max(k, 1)]   # only passages that cover enough of the question compete
    base = {"question": question, "mode": "extractive: passages quoted from the documents, nothing generated",
            "knowledge_base": sorted({c["source"] for c in idx.chunks})}
    if not question or not hits or hits[0][0] < MIN_SCORE or hits[0][1] < MIN_COVERAGE:
        return {**base, "answered": False, "passages": [],
                "reason": "No passage in the Nexus governance and design notes answers this well enough. "
                          "It may be outside them (for example, a question about the law), so nothing is guessed."}
    best = max(h[0] for h in hits)
    passages = [{"source": c["source"], "heading": c["heading"], "text": c["text"], "score": round(sc, 2)}
                for sc, cov, c in hits if sc >= 0.5 * best and cov >= MIN_COVERAGE][:k]
    return {**base, "answered": True, "passages": passages}
