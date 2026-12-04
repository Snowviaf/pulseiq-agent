# pulseiq-agents

The AI framework service for Dhruv and NovaDhruv: one FastAPI process that looks like one more Nova service (port 20). Every AI feature is brought into it in planned phases. M1-S0 builds the shared blocks and proves them with the `diagnostics` reference agent.

| What | Where |
|---|---|
| Sprint card | `expert/pulseiq-platform/docs/delivery/M1-S0.md` |
| Contract (OpenAPI 3.1) | `contract/openapi-pulseiq-agents.yaml` |
| Install guide (DevOps) | `docs/install-guide.md` |
| How to add an agent | `docs/how-to-add-an-agent.md` |
| MSSQL handover (DBA) | `db/mssql/README.md` |
| Patches for the novadhruv repository | `handover/novadhruv/` |

## Layout

```
src/pulseiq_agents/
  platform/   configuration, secrets (Nova cipher), logging, tracing, sign-in, database, model gateway, purge
  agents/     one package per agent (diagnostics); imports only platform
  api/        FastAPI: routes, Problem Details, CORS, correlation id; imports agents and platform
  cli/        the pulseiq-agents command; imports agents and platform
```

## Develop

```
uv sync                                    # Python 3.14 and the locked packages
uv run ruff format --check src tests tools
uv run ruff check src tests tools
uv run mypy                                # strict
uv run pytest                              # the unit run: no network, no model, no database
uv run python tools/check_contract.py      # Spectral (Nova rules), relapse test, generated-vs-contract
uv run python tools/check_naming_registry.py
```

**Two runs. A skip never counts as a pass in either.**
- **Unit run**, `uv run pytest`: proves the code's behaviour with nothing from outside (no network, model or database). It is never evidence for a database or for the cipher.
- **Evidence run**, `uv run pytest evidence` (or `--items postgres,mariadb,mssql,cipher`): proves the database scripts and queries on each dialect and parity with nova-cipher. Nothing skips: a missing setting or sample fails and names what is missing. For sign-off, MSSQL passes on STUK staging (run by DevOps, install guide section 6), Postgres and MariaDB on the team's test tenants, and the cipher anywhere once the sample arrives.

Local Postgres 17.12 and MariaDB 11.4.14 (Windows, Git Bash): `tools/local_db.sh setup`, then `pulseiq-agents migrate` for each and `tools/local_db.sh grants`; `eval "$(tools/local_db.sh env)"` then `uv run pytest evidence --items postgres,mariadb`.
`tools/local_db.sh stop` stops both servers; `tools/local_db.sh remove` also deletes `.local-db/`. The header of the script says what it downloads and where.
