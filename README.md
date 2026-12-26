# AfterWrite

**Agents say "done". AfterWrite checks the database.**

AfterWrite is a read-only [MCP](https://modelcontextprotocol.io) server that lets AI coding agents (Cursor, VS Code, or any MCP client) verify that the database writes they claim to have made actually landed in a real PostgreSQL database.

MIT licensed. Early stage (v0.1): feedback and issues are very welcome.

> **Heads up:** this project started as a Python SDK + backend called Synathic and pivoted to an MCP server. The old code lives at the git tag `legacy-sdk-backend`. The `synathic` package on PyPI is that old SDK, not this project.

## The problem

Coding agents report success easily. A swallowed exception, a missing commit, a mocked database in the tests, or the wrong database can all leave a row unwritten while every check looks green. AfterWrite gives the agent (and you) an independent check against the real database.

## How it works

1. The agent calls `begin_run` at the **start** of a task, before any write. The server records the **database's own clock** (`clock_timestamp()`). The agent never supplies a timestamp.
2. The agent does its work and writes to the database.
3. The agent calls a `verify_*` tool. The server runs a typed, parameterized, read-only query over its own connection and returns a strict result.

Every result looks like this:

```json
{"status": "PASS", "detail": "..."}
```

- `PASS`: verified, the condition holds.
- `FAIL`: verified, the condition does not hold.
- `ERROR`: could not verify (database unreachable, table not allowed, `begin_run` not called). An error is never reported as an empty result.

## Tools

| Tool | What it checks |
| --- | --- |
| `begin_run` | Marks the start of a task using the database clock. Call it first. |
| `verify_row_exists(table, field, value)` | A row with `field = value` exists **and was created after `begin_run`**. |
| `verify_row_not_exists(table, field, value)` | No row with `field = value` exists. Not time-filtered. |
| `verify_field_equals(table, field, value, expected_field, expected_value)` | A row with `field = value`, created after `begin_run`, has `expected_value` in `expected_field`. |

`verify_row_exists` and `verify_field_equals` return `ERROR` if `begin_run` was not called, so a skipped step cannot pass silently.

## Quickstart

Requirements: Python 3.11+ and a PostgreSQL database. Node.js is only needed for the MCP Inspector.

### 1. Install

```bash
git clone https://github.com/foundergallegos/AfterWrite.git
cd AfterWrite
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r mcp_server/requirements.txt
```

The requirements pin `mcp<2`, because the 2.x SDK renamed `FastMCP`. If you want the MCP Inspector, also run `pip install "mcp[cli]<2"`.

### 2. Create a read-only database role

AfterWrite should never be able to write. Give it its own role:

```sql
CREATE ROLE verifier LOGIN PASSWORD 'choose-a-strong-password';
GRANT CONNECT ON DATABASE yourdb TO verifier;
GRANT USAGE ON SCHEMA public TO verifier;
GRANT SELECT ON customers TO verifier;  -- only the tables you allow below
```

Use a development database. Do not point it at production.

### 3. Allow the tables you want checked

Edit `mcp_server/afterwrite.toml`. Only tables and columns listed here can be queried:

```toml
[tables.customers]
columns = ["id", "name", "email", "created_at", "updated_at"]
created_at = "created_at"
```

`created_at` must be a `timestamptz` column filled by the database (`DEFAULT now()`), so it is comparable with the run-start clock.

### 4. Register the server

Cursor (`.cursor/mcp.json`). Use absolute paths and the Python from your virtual environment:

```json
{
  "mcpServers": {
    "afterwrite": {
      "command": "C:/path/to/AfterWrite/.venv/Scripts/python.exe",
      "args": ["C:/path/to/AfterWrite/mcp_server/server.py"],
      "env": {
        "DATABASE_URL": "postgresql://verifier:password@localhost:5432/yourdb"
      }
    }
  }
}
```

To try the tools by hand first:

```bash
mcp dev mcp_server/server.py
```

### 5. Tell your agent to use it

An MCP tool only helps if the agent calls it. Add a rule to your project instructions (for example `.cursor/rules` or `.github/copilot-instructions.md`):

```text
Before any database write in a task, call afterwrite.begin_run.
After the write, call the matching afterwrite.verify_* tool.
Do not say the task is done unless the result is PASS. If it is FAIL or
ERROR, fix the problem or report it. Paste the tool result in your answer.
```

## Security model

- **Read-only twice:** the connection is opened in read-only mode, and you give it a database role that can only `SELECT`.
- **No free-form SQL.** Checks are typed. Table and column names are validated against the allowlist and built with `psycopg.sql.Identifier`. Values are always passed as query parameters.
- **The agent does not control the connection or the clock.** `DATABASE_URL` comes from the server's environment, and the run-start timestamp comes from the database.
- Fails closed: anything that prevents a check returns `ERROR`.

## Limitations

Please read these before relying on it:

- **The agent has to call the tools.** A rule helps but does not guarantee it. A hook that runs the check automatically is planned.
- **It is not a defense against a malicious agent.** It catches silent failures and overconfident "done" messages.
- **New rows only for time-filtered checks.** `verify_field_equals` uses `created_at`, so it does not yet work for updates to rows that existed before the run. Support for `updated_at` is planned.
- Values arrive as the agent sends them (often strings). Comparing against numeric or other typed columns has not been tested thoroughly.
- Unit tests use mocks. Five integration tests run against a real
  PostgreSQL (see Development); more cases are planned.
- PostgreSQL only. It reads the database you point it at, so replicas with lag can show stale data. Point it at the primary.
- Included credentials in `mcp_server/dev` are for local demos only.

## Roadmap

Planned, not built yet:

- A single `verify_write` check driven by the config (key, expected columns), so the agent cannot choose an easier check than the one that matters.
- Row-count checks to catch silent upserts and unexpected no-ops.
- `updated_at` support for updated rows.
- An append-only local log of verification results.
- A hook for Cursor and other clients that runs the check automatically after writes.

## Development

```bash
python -m pytest mcp_server -q
```

`mcp_server/dev/init.sql` creates a demo `customers` table and a read-only `verifier` role. A `docker-compose.yml` is included but still experimental.

The server speaks MCP over stdio, so never print to stdout from server code. Use stderr for logs.

Integration tests need a local database. Start one with
`mcp_server/dev/local_pg.ps1 start` (Windows, uses your installed
PostgreSQL), then set `DATABASE_URL` (verifier URL) and
`AFTERWRITE_TEST_WRITER_URL` (app URL) before running pytest. Without
them the integration tests are skipped.

## Contributing

Issues and pull requests are welcome. If AfterWrite missed a failure that happened to you, or flagged one that was fine, an issue with the details helps most.

## License

MIT
