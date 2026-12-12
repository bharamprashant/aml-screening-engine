"""HTTP routes for Nexus Monitor (/v1/tm/...) and the public synthetic demo. Wired in by api.create_app."""
from __future__ import annotations

from functools import lru_cache

from fastapi import Header, HTTPException
from pydantic import BaseModel, Field

from . import tm, tm_store, tm_synth
from .tm_store import TmError, TxnIn

WRITERS = ("analyst", "reviewer", "mlro", "admin")


class BatchIn(BaseModel):
    events: list[dict] = Field(min_length=1, max_length=tm_store.MAX_BATCH)


class CorrectionIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)
    transaction: dict


class ReversalIn(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


class TransitionIn(BaseModel):
    to: str = Field(pattern="^(SHADOW|ACTIVE|RETIRED)$")
    reason: str = Field(default="", max_length=1000)


class TmDecisionIn(BaseModel):
    action: str = Field(pattern="^(NO_SUSPICION|ESCALATE)$")
    reason: str = Field(min_length=15, max_length=2000)


class BacktestIn(BaseModel):
    rule: dict
    source: str = Field(default="synthetic", pattern="^(synthetic|tenant)$")
    sweep: dict | None = None
    seed: int = 7


class DemoIn(BaseModel):
    customer_ref: str | None = Field(default=None, max_length=10)
    preset: str | None = Field(default=None, max_length=30)


def _err(e: TmError):
    raise HTTPException(e.status, str(e))


@lru_cache(maxsize=1)
def demo_book() -> dict:
    data = tm_synth.generate(7, 300)
    rules = [{**r, "_version": 1, "_mode": "ACTIVE"} for r in tm.STARTER_RULES]
    bt = tm_synth.backtest(data, rules)
    first: dict[str, str] = {}
    for ref, lab in data["labels"].items():
        k = lab["typology"] or lab["lookalike"]
        if k and k not in first:
            first[k] = ref
    benign = next(r for r, l in data["labels"].items() if not l["typology"] and not l["lookalike"])
    first["normal_customer"] = benign
    summary = {k: bt[k] for k in ("customers", "labelled_suspicious", "overall", "per_rule", "by_typology", "lookalikes", "redundant", "note")}
    sweep_rule = next(r for r in tm.STARTER_RULES if r["key"] == "mule_fan_in")
    summary["operating_points"] = {"rule": "mule_fan_in", "param": "threshold",
                                   "rows": tm_synth.sweep(data, sweep_rule, "threshold", [3, 4, 5, 6, 8, 10, 12])}
    return {"data": data, "rules": rules, "summary": summary, "presets": first}


def demo_evaluate(ref: str | None, preset: str | None) -> dict:
    book = demo_book()
    if preset and not ref:
        ref = book["presets"].get(preset)
    if not ref or ref not in book["data"]["customers"]:
        raise TmError("unknown customer or preset", 404)
    tx = book["data"]["customers"][ref]
    res = tm.evaluate(tx, book["rules"])
    return {"customer_ref": ref, **res, "narrative": tm.narrate(res, tx), "transactions_total": len(tx),
            "label_for_demo": book["data"]["labels"][ref], "synthetic": True}


def install_tm(app, tx, auth, need):
    def ctx_for(s, key, *roles):
        ctx = auth(s, key)
        if roles:
            need(ctx, *roles)
        return ctx

    @app.post("/v1/tm/transactions", status_code=201)
    def tm_ingest_one(body: TxnIn, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = ctx_for(s, x_api_key, *WRITERS)
            try:
                rep = tm_store.ingest(s, ctx.tenant, ctx.user, [body.model_dump()], kind="single")
            except TmError as e:
                _err(e)
            return {**rep["items"][0], "ingestion_id": rep["ingestion_id"]}

    @app.post("/v1/tm/transactions/batch")
    def tm_ingest_batch(body: BatchIn, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = ctx_for(s, x_api_key, *WRITERS)
            try:
                return tm_store.ingest(s, ctx.tenant, ctx.user, body.events, kind="batch")
            except TmError as e:
                _err(e)

    @app.post("/v1/tm/transactions/{event_id}/corrections")
    def tm_correct(event_id: str, body: CorrectionIn, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = ctx_for(s, x_api_key, *WRITERS)
            try:
                return tm_store.revise(s, ctx.tenant, ctx.user, event_id, body.reason, body.transaction)
            except TmError as e:
                _err(e)

    @app.post("/v1/tm/transactions/{event_id}/reversal")
    def tm_reverse(event_id: str, body: ReversalIn, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = ctx_for(s, x_api_key, *WRITERS)
            try:
                return tm_store.revise(s, ctx.tenant, ctx.user, event_id, body.reason, None)
            except TmError as e:
                _err(e)

    @app.get("/v1/tm/ingestions")
    def tm_ingestions(x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = ctx_for(s, x_api_key)
            return tm_store.ingestion_report(s, ctx.tenant.id)

    @app.get("/v1/tm/rules")
    def tm_rules(x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = ctx_for(s, x_api_key)
            return tm_store.list_rules(s, ctx.tenant.id)

    @app.post("/v1/tm/rules", status_code=201)
    def tm_rule_create(body: dict, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = ctx_for(s, x_api_key, *WRITERS)
            try:
                return tm_store.create_rule(s, ctx.tenant, ctx.user, body)
            except TmError as e:
                _err(e)

    @app.post("/v1/tm/rules/backtest")
    def tm_backtest(body: BacktestIn, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = ctx_for(s, x_api_key, *WRITERS)
            try:
                return tm_store.backtest(s, ctx.tenant, body.model_dump())
            except TmError as e:
                _err(e)

    @app.post("/v1/tm/rules/{key}/versions/{version}/transition")
    def tm_rule_transition(key: str, version: int, body: TransitionIn, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = ctx_for(s, x_api_key, *WRITERS)
            try:
                return tm_store.transition(s, ctx.tenant, ctx.user, ctx.role, key, version, body.to, body.reason)
            except TmError as e:
                _err(e)

    @app.post("/v1/tm/evaluate")
    def tm_eval_all(x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = ctx_for(s, x_api_key, *WRITERS)
            return tm_store.evaluate_all(s, ctx.tenant, ctx.user)

    @app.post("/v1/tm/customers/{ref}/evaluate")
    def tm_eval_one(ref: str, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = ctx_for(s, x_api_key, *WRITERS)
            try:
                return tm_store.evaluate_customer(s, ctx.tenant, ctx.user, ref)
            except TmError as e:
                _err(e)

    @app.get("/v1/tm/runs/{run_id}")
    def tm_run(run_id: str, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = ctx_for(s, x_api_key)
            try:
                return tm_store.run_view(tm_store.get_run(s, ctx.tenant.id, run_id))
            except TmError as e:
                _err(e)

    @app.post("/v1/tm/runs/{run_id}/replay")
    def tm_replay(run_id: str, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = ctx_for(s, x_api_key)
            try:
                return tm_store.replay(s, ctx.tenant, ctx.user, run_id)
            except TmError as e:
                _err(e)

    @app.get("/v1/tm/cases")
    def tm_cases(status: str | None = None, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = ctx_for(s, x_api_key)
            return tm_store.list_cases(s, ctx.tenant.id, status)

    @app.get("/v1/tm/cases/{case_id}")
    def tm_case(case_id: str, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = ctx_for(s, x_api_key)
            try:
                return tm_store.get_case(s, ctx.tenant.id, case_id)
            except TmError as e:
                _err(e)

    @app.post("/v1/tm/cases/{case_id}/decisions")
    def tm_decide(case_id: str, body: TmDecisionIn, x_api_key: str | None = Header(None)):
        with tx() as s:
            ctx = ctx_for(s, x_api_key)
            try:
                return tm_store.decide(s, ctx.tenant, case_id, ctx.user, ctx.role, body.action, body.reason)
            except TmError as e:
                _err(e)

    @app.post("/v1/sandbox/monitor")
    def tm_sandbox(body: DemoIn):
        try:
            return demo_evaluate(body.customer_ref, body.preset)
        except TmError as e:
            _err(e)

    @app.get("/v1/sandbox/monitor/summary")
    def tm_sandbox_summary():
        b = demo_book()
        return {**b["summary"], "presets": b["presets"], "rules": [{"key": r["key"], "title": r["title"], "family": r["family"], "type": r["type"],
                                                                      "score": r["score"]} for r in b["rules"]]}
