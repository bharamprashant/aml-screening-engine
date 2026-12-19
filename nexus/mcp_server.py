"""Local MCP server (stdio) built on the official SDK: connect your own AI assistant to Nexus on your own machine.

    pip install mcp                                    # developer machine only; not needed on the host
    NEXUS_MCP_KEY=<an API key> DATABASE_URL=sqlite:///nexus.db python -m nexus.mcp_server

Claude Desktop config (docs/MCP.md has the full steps):
    {"mcpServers": {"aml-nexus": {"command": "python", "args": ["-m", "nexus.mcp_server"],
                                  "env": {"NEXUS_MCP_KEY": "...", "DATABASE_URL": "sqlite:///nexus.db"}}}}

Same read-only tools as the online endpoint (nexus/mcp_tools.py); every call is written to the audit trail.
"""

from __future__ import annotations

import hashlib
import os

from mcp.server.mcpserver import MCPServer

from . import mcp_tools
from .db import ApiKey, make_engine, make_sessionmaker
from .mcp_http import INSTRUCTIONS
from .mcp_tools import Ctx, ToolError

Session = make_sessionmaker(make_engine(os.environ.get("DATABASE_URL")))


def _ctx() -> Ctx:
    key = os.environ.get("NEXUS_MCP_KEY", "")
    with Session.begin() as s:
        row = s.get(ApiKey, hashlib.sha256(key.encode()).hexdigest()) if key else None
        if row is None:
            raise ToolError("set NEXUS_MCP_KEY to a valid API key")
        return Ctx(row.tenant_id, row.user, row.role)


def _run(name: str, args: dict) -> dict:
    with Session.begin() as s:
        return mcp_tools.run_tool(s, _ctx(), name, {k: v for k, v in args.items() if v is not None}, via="mcp-stdio")


server = MCPServer("aml-nexus", instructions=INSTRUCTIONS)


@server.tool(description=mcp_tools.TOOLS["screen_name"]["description"])
def screen_name(name: str, entity_type: str = "person", dob: str | None = None, nationality: str | None = None) -> dict:
    return _run("screen_name", {"name": name, "entity_type": entity_type, "dob": dob, "nationality": nationality})


@server.tool(description=mcp_tools.TOOLS["list_open_cases"]["description"])
def list_open_cases(status: str | None = None) -> dict:
    return _run("list_open_cases", {"status": status})


@server.tool(description=mcp_tools.TOOLS["get_case"]["description"])
def get_case(case_id: str) -> dict:
    return _run("get_case", {"case_id": case_id})


@server.tool(description=mcp_tools.TOOLS["get_evidence"]["description"])
def get_evidence(case_id: str, entity_ref: str) -> dict:
    return _run("get_evidence", {"case_id": case_id, "entity_ref": entity_ref})


@server.tool(description=mcp_tools.TOOLS["verify_audit_chain"]["description"])
def verify_audit_chain() -> dict:
    return _run("verify_audit_chain", {})


@server.tool(description=mcp_tools.TOOLS["ask_policy"]["description"])
def ask_policy(question: str) -> dict:
    return _run("ask_policy", {"question": question})


@server.tool(description=mcp_tools.TOOLS["investigate_case"]["description"])
def investigate_case(case_id: str, max_steps: int = 6) -> dict:
    return _run("investigate_case", {"case_id": case_id, "max_steps": max_steps})


if __name__ == "__main__":
    server.run()
