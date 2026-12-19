"""MCP endpoint, read-only tools and the bounded investigator."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from nexus import mcp_tools, public
from nexus.__main__ import main as cli
from nexus.api import create_app
from nexus.db import AuditEvent, Case, Customer, Screening


@pytest.fixture
def pub(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_PUBLIC", "1")
    monkeypatch.setenv("NEXUS_PUBLIC_SOURCES", "SYN-UN,SYN-EU")
    monkeypatch.setenv("NEXUS_DATABASE_URL", f"sqlite:///{tmp_path}/pub.db")
    cli(["playground-reset"])
    app = create_app(f"sqlite:///{tmp_path}/pub.db")
    return TestClient(app), app


def rpc(c, method, params=None, rid=1, headers=None):
    r = c.post("/mcp", json={"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}, headers=headers or {})
    return r


def call(c, name, args=None, headers=None):
    j = rpc(c, "tools/call", {"name": name, "arguments": args or {}}, headers=headers).json()
    res = j["result"]
    import json as _j
    return res["isError"], (_j.loads(res["content"][0]["text"]) if not res["isError"] else res["content"][0]["text"])


def counts(app):
    with app.state.Session() as s:
        return tuple(s.scalar(select(func.count()).select_from(m)) for m in (Customer, Screening, Case))


def test_handshake_and_tool_list_is_read_only(pub):
    c, _ = pub
    init = rpc(c, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}).json()["result"]
    assert init["protocolVersion"] == "2025-06-18" and init["serverInfo"]["name"] == "aml-nexus"
    assert c.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202
    tools = rpc(c, "tools/list").json()["result"]["tools"]
    names = {t["name"] for t in tools}
    assert names == set(mcp_tools.TOOLS) and len(names) == 7
    assert all(t["annotations"]["readOnlyHint"] for t in tools)
    assert not any(w in n for n in names for w in ("decide", "approve", "submit", "file", "close", "create", "delete", "update"))
    assert mcp_tools.WRITE_TOOLS == set()


def test_screen_name_stores_nothing_but_the_call_is_audited_without_the_name(pub):
    c, app = pub
    before = counts(app)
    err, out = call(c, "screen_name", {"name": "Samir Example", "dob": "1979-05-12"})
    assert not err and out["stored"] is False and out["candidates"][0]["entity_ref"] == "SYN:samir-example"
    assert all(s["cites"] for s in out["candidates"][0]["assist"]["sentences"])
    assert counts(app) == before
    with app.state.Session() as s:
        ev = s.scalars(select(AuditEvent).where(AuditEvent.event == "tool_call").order_by(AuditEvent.id.desc())).first()
        assert ev.data["tool"] == "screen_name" and "Samir" not in str(ev.data) and ev.actor.startswith("mcp-http:")
    assert call(c, "screen_name", {"name": ""})[0] is True          # empty: refused, not a crash


def test_cases_evidence_policy_audit_and_investigator(pub):
    c, app = pub
    err, listing = call(c, "list_open_cases")
    strong = next(i for cs in listing["cases"] for i in cs["items"] if i["state"] == "STRONG_MATCH_PENDING_REVIEW")
    cid = next(cs["case_id"] for cs in listing["cases"] if any(i is strong for i in cs["items"]))
    err, case = call(c, "get_case", {"case_id": cid})
    assert not err and case["items"][0]["assist"]["decision"] is None
    err, ev = call(c, "get_evidence", {"case_id": cid, "entity_ref": strong["entity_ref"]})
    assert not err and ev["evidence"][0]["id"] == "E1"
    assert call(c, "get_case", {"case_id": "nope"})[0] is True
    err, p = call(c, "ask_policy", {"question": "Who has to agree before a strong match can be closed?"})
    assert p["answered"] and "different" in p["passages"][0]["text"]
    assert call(c, "ask_policy", {"question": "What is the capital of Sweden?"})[1]["answered"] is False
    assert call(c, "verify_audit_chain")[1]["chain_intact"] is True
    before = counts(app)
    err, inv = call(c, "investigate_case", {"case_id": cid})
    assert not err and inv["completed"] and inv["proposal"]["decision"] is None and inv["steps"] == len(inv["trace"]) <= inv["step_cap"]
    assert set(inv["tools_used"]) <= {"get_case", "get_evidence", "ask_policy"} and inv["proposal"]["items"]
    capped = call(c, "investigate_case", {"case_id": cid, "max_steps": 1})[1]
    assert capped["stopped_because"] == "step_cap" and capped["steps"] == 1 and not capped["completed"]
    assert counts(app) == before                                      # the agent changed no case, customer or screening
    with app.state.Session() as s:                                    # and no decision was recorded
        assert not s.scalars(select(AuditEvent).where(AuditEvent.event == "case_decision")).first()


def test_agent_refuses_tools_off_its_allow_list(pub):
    from nexus import agent
    c, app = pub
    assert "decide" not in agent.ALLOWED and set(agent.ALLOWED) <= set(mcp_tools.TOOLS)
    with app.state.Session.begin() as s:
        ctx = mcp_tools.Ctx(public.PLAYGROUND, "t", "auditor")
        with pytest.raises(mcp_tools.ToolError):
            mcp_tools.run_tool(s, ctx, "decide_case", {"case_id": "x"})


def test_protocol_edges_and_access_rules(pub, monkeypatch):
    c, app = pub
    assert rpc(c, "resources/list").json()["error"]["code"] == -32601
    assert rpc(c, "tools/call", {"name": "no_such_tool"}).json()["error"]["code"] == -32602
    assert c.get("/mcp").status_code == 405
    assert c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert rpc(c, "ping", headers={"X-API-Key": "wrong"}).status_code == 401
    keyed = {"X-API-Key": public.PLAYGROUND_KEYS["analyst"]}
    assert call(c, "verify_audit_chain", headers=keyed)[0] is True       # an analyst cannot read the audit trail through MCP either
    assert call(c, "list_open_cases", headers=keyed)[0] is False
    assert c.post("/mcp", content=b"not json").status_code == 400


def test_endpoint_is_off_unless_public_or_enabled(api):
    assert api.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 404


def test_official_sdk_client_can_use_the_online_endpoint(pub, tmp_path):
    """Compatibility check against the real SDK client (developer machines only; skipped where `mcp` is not installed)."""
    pytest.importorskip("mcp")
    import asyncio, socket, threading, time
    import uvicorn
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    _, app = pub
    sock = socket.socket(); sock.bind(("127.0.0.1", 0)); port = sock.getsockname()[1]; sock.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(50):
        if server.started:
            break
        time.sleep(0.1)

    async def go():
        async with streamable_http_client(f"http://127.0.0.1:{port}/mcp") as (r, w, *_):
            async with ClientSession(r, w) as sess:
                await sess.initialize()
                tools = await sess.list_tools()
                res = await sess.call_tool("ask_policy", {"question": "Who has to agree before a strong match can be closed?"})
                return [t.name for t in tools.tools], res.content[0].text

    try:
        names, text = asyncio.run(go())
    finally:
        server.should_exit = True
    assert "screen_name" in names and "passages" in text
