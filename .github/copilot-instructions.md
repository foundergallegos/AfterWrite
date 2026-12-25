Project: read-only MCP server (Python, FastMCP, stdio) that lets coding
agents verify their own DB writes against real Postgres. MIT, open source.
Work only inside mcp/. Do not break the existing SDK/backend.

Hard rules:
- Strictly read-only (conn.read_only = True).
- Connection comes only from DATABASE_URL env, never from tool arguments.
- No free-form SQL. Table/column validated against an allowlist in
  synathic.toml. Values parametrized (%s), identifiers via sql.Identifier.
- Fail hard: if verification is impossible, return ERROR. Always return
  {"status": "PASS"|"FAIL"|"ERROR", "detail": str}.
- The agent never supplies timestamps.
- After each task, explain in Spanish, line by line, what you did and why.
- Stop after each task and wait for my confirmation.