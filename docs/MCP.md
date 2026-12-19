# MCP: let an AI assistant use Nexus, read-only

**Plain English:** MCP (Model Context Protocol) is an open standard "plug" between AI assistants and systems. One MCP server in front of Nexus means any compatible assistant (Claude, others) can ask Nexus questions through the same permissions, without a custom integration for each. Nexus offers **read-only** tools: an assistant can look and explain; it cannot decide, close, file or change anything. There is no write tool to misuse.

## The tools

| Tool | What it does | Stores anything? |
|---|---|---|
| `screen_name` | Dry-run screening of a name (optional date of birth, nationality) against the loaded lists; returns candidates, evidence and the cited Assist summary | No |
| `list_open_cases` | Up to 25 recent cases, optional status filter | No |
| `get_case` | One case: customer, source health, each candidate's state and decisions so far, Assist summary | No |
| `get_evidence` | Per-attribute evidence and designations for one candidate | No |
| `verify_audit_chain` | Checks the hash-chained audit trail (auditor, MLRO, admin) | No |
| `ask_policy` | Quoted passages from Nexus's governance notes, with sources, or a refusal | No |
| `investigate_case` | Bounded read-only investigator: reads, checks the notes, stops at a step cap, returns trace and a proposal (decision always null) | No |

Every call writes one line to the tenant's audit trail (tool, case ids, success, milliseconds; never the names typed in).

## Two ways to connect

**1. Online (public playground).** `POST https://aml-nexus.onrender.com/mcp`, no key. It serves only the fictional playground tenant with the auditor role. Add it in an assistant that supports remote MCP servers as a custom connector with that URL. Limits: 30 requests a minute per client; browsers are refused (Origin allow-list `NEXUS_MCP_ORIGINS`, default `https://claude.ai`). Switch off with `NEXUS_PUBLIC=0` (and do not set `NEXUS_MCP`).

**2. Local (your own data, on your machine).** For anything that is not the public playground, run the server locally so no key leaves your machine:

```bash
pip install mcp                         # developer machines only
NEXUS_MCP_KEY=<api key> DATABASE_URL=sqlite:///nexus.db python -m nexus.mcp_server
```
Claude Desktop: add to its config
```json
{"mcpServers": {"aml-nexus": {"command": "python", "args": ["-m", "nexus.mcp_server"],
  "env": {"NEXUS_MCP_KEY": "...", "DATABASE_URL": "sqlite:///nexus.db"}}}}
```

## Security design (what to say if asked)
- **Read-only by construction:** the tool registry has no write tool (`WRITE_TOOLS` is empty and a test checks the names); the investigator has its own three-tool allow-list.
- **Least privilege:** a call runs as one tenant and one role; the audit tool needs auditor, MLRO or admin.
- **Prompt injection:** tool results are data. Customer and list text is quoted, and the assistant's own platform is still responsible for not obeying text it reads.
- **Auth, honestly:** the online endpoint is authless for the playground only (its keys are already public). A key (`X-API-Key` or `Authorization: Bearer`) selects that key's tenant, but there is no OAuth, so do not give a real tenant's key to a third-party assistant; use the local server. OAuth is the next step for a real deployment.
- **Why a hand-written online endpoint:** the official SDK adds about 50 MB of memory and the free host has 512 MB with little headroom. The endpoint implements tools only (initialize, ping, tools/list, tools/call) and is tested with the official SDK client over HTTP (`tests/nexus/test_mcp.py`). The local server uses the SDK itself.
- **Not covered:** resources and prompts (tools only), sessions and streaming (stateless, plain JSON responses), OAuth.
