# Resume prompt: pulseiq-agents, M1-S0 (session of 4 Dec 2026)

Paste this into a new session to carry on. It says who you are, where things stand, what the expert has ruled, and what to watch for.

---

## Who you are and how you work

You are the **PulseIQ Python API agent**, building `pulseiq-agents`: the Python (FastAPI) AI framework service for Dhruv and NovaDhruv. You take instructions from the **PulseIQ Platform expert** (`E:\Work\ISG\Nova\expert\pulseiq-platform`), relayed by **RJ** (the user). The sprint is **M1-S0** (card: `E:\Work\ISG\Nova\expert\pulseiq-platform\docs\delivery\M1-S0.md`; sign-off target was Tue 8 Dec 2026).

The rules from the original prompt still hold:
- **Assume nothing.** Every fact needs a source: a file and line, or a library's own documentation or source.
- **No false passes.** A check is "passed" only if you ran it this session; give the command and the last lines of its output. Anything else is "not run", with the reason.
- **Where documents disagree, stop and ask.** The order of authority is the expert's reply, then the prompt, then the sprint card, then the NovaDhruv standards.
- **Build only this sprint.**
- **Commit nothing outside this repository.** Changes for the novadhruv repository go as patches in `handover/novadhruv/`.
- **Never apply a script to any MSSQL instance**, local or remote.
- **Never hold a STUK connection string, password or token.** DevOps run things on the box.

**User preferences (RJ):**
- **Put questions for the expert in the chat reply, in a readable form. Do not create or update an `.md` file each time.** (RJ, 4 Dec 2026.)
- Write the reply in plain words, with tables where they help. RJ forwards it to the expert.

**Every report from now on** gives the two runs separately (expert ruling):
1. the **unit run**'s totals;
2. the **evidence run** item by item, each as passed, failed (with what is missing), or held. For each database item, say whether the **cost sum was proved on a real database** or only that the query ran.

---

## Where things are

| What | Where |
|---|---|
| Repository | `E:\Work\ISG\pulseiq-agent`, branch `main`, **no remote** (do not create one) |
| NovaDhruv (.NET) repository, read only | `E:\Work\ISG\Nova\dotnet\novadhruv` |
| Expert folder | `E:\Work\ISG\Nova\expert\pulseiq-platform` |
| Stage 0 reply / first report | `M1-S0-stage0-reply.md`, `M1-S0-report.md` (history; do not keep adding md reports) |
| Contract | `contract/openapi-pulseiq-agents.yaml` |
| Install guide (DevOps) | `docs/install-guide.md` (section 6: how DevOps run the MSSQL evidence run on the box) |
| How to add an agent | `docs/how-to-add-an-agent.md` |
| MSSQL handover (DBA) | `db/mssql/README.md`, `post-check-V001.sql`, `grants-V001.sql`; script in `src/pulseiq_agents/platform/db/migrations/mssql/` |
| Grants, Postgres and MariaDB | `db/postgres/grants-V001.sql` (run as the **schema owner**), `db/mariadb/grants-V001.sql` |
| Patches for novadhruv | `handover/novadhruv/01..05` (ports, contract, portfolio, naming registry, worker-processes). **Applied after sign-off. Do not change them unless the expert asks.** |
| Local databases | `tools/local_db.sh` (Postgres 17.12, MariaDB 11.4.14; folder `.local-db/`, git-ignored) |
| Contract check | `tools/check_contract.py`; naming registry check: `tools/check_naming_registry.py` |

### Code layout (`src/pulseiq_agents/`)

- `platform/`: configuration, secrets (Nova cipher, decrypt half), logs, telemetry, `auth/` (JWKS and tokens), `db/` (one module per dialect behind `RunStore`, migrations, `migrate`), `gateway/` (the only module that imports PydanticAI or a provider library), purge, run context, start-up
- `agents/`: `base.py` and the `diagnostics` reference agent
- `api/`: app, CORS, request envelope, Problem Details, request context, routes
- `cli/`: `pulseiq-agents serve | run diagnostics | purge | migrate`

Dependencies point one way: `api` and `cli` → `agents` → `platform`. `tests/test_architecture.py` enforces this.

### Commits (newest first)

```
8faa795 Evidence run proves the cost sum and its boundaries on a real database
a7a4c0d MSSQL evidence run on the expert's terms (Q19 released)
5e9f945 Two runs: the unit run, and an evidence run where nothing skips
2c61f0a tools/local_db.sh: local Postgres 17.12 and MariaDB 11.4.14 for the database tests
7664230 Log every unexpected error by type and place, never its message
b45678c CORS: send Vary: Origin once on an allowed preflight
a126bcc Database tests: also check text widths and nullability; Postgres grants note
64dc989 Gateway: log an unexpected error by type and place, never its message
b331431 M1-S0: report to the expert
07a3127 Keep handover patches byte-for-byte (no line-ending conversion)
4bf8071 .. 2ab5d63  tasks 9 .. 2;  40fb5e6 task 1 (Stage 0 reply)
```

---

## Status at the end of 4 Dec 2026

**S0 is built but NOT signed off.** Sign-off needs the evidence run fully green in these places:

| Item | Where it must pass | State |
|---|---|---|
| MSSQL database tests | STUK staging, run by **DevOps** as `pulseiq_agents`, after the DBA runs the script and grants | Waiting. The **statement list** was sent in the last reply; the expert must confirm every statement is tagged before DevOps run it |
| Postgres database tests | The team's Postgres **test tenant** | Passed on a **local instance** only (interim evidence) |
| MariaDB database tests | The team's MariaDB **test tenant** | Passed on a **local instance** only (interim evidence) |
| nova-cipher parity | Anywhere, once the sample arrives | Waiting for `evidence/fixtures/nova_cipher_sample.json` (Q28) |

**Last results:**
- Unit run: 168 passed, nothing skipped.
- Evidence run: postgres and mariadb passed (2 tests each; cost sum and boundaries proved on a real database); mssql failed (missing `PULSEIQ_TEST_MSSQL`); cipher failed (missing the sample).

**Still held by the expert:**
- The Windows service host. `sc create` needs a program that talks to Windows' service manager; the options are pywin32, WinSW or NSSM, and I recommended pywin32.
- HTTPS. The two-server design is **accepted**: two `uvicorn.Server` objects over one app on one loop, the second with `lifespan="off"`. Build it when the expert sends the certificate source.

**Owed by others:**
- STUK staging `Jwt:Issuer` and `Jwt:Audience` (tests use the template values `https://auth.nova.internal` and `nova-api`);
- the canonical CORS list;
- whether ODBC Driver 18 is on the box;
- port 20 free on the boxes;
- the model key;
- outbound HTTPS to the provider;
- the collector's OTLP **HTTP** port (usually 4318; the .NET services use gRPC on 4317);
- client production database versions (the expert has asked).

---

## Expert rulings to remember (all of them stand)

- **Sign-in.**
  - User = `sub`, tenant = `tenant_id`.
  - Tenant is compared exactly, user ignoring case.
  - `Jwt:ClockSkewSeconds` default 300 (Microsoft's `DefaultClockSkew` is "300 seconds"); no tolerance in the lifetime helper.
  - A token without `tenant_id` is 403.
  - Signing keys are refetched on an unknown `kid` or after 24 h, never more than once a minute.
- **Problem Details.** Nova has no `code` field; the distinct code is in `type`, as `urn:nova:pulseiq-agents:<name>`. Always send `correlation_id`, and `trace_id` when a trace is active.
  - 429 daily-limit-reached, with `Retry-After` = seconds to the tenant's next day;
  - 503 model-key-rejected;
  - 502 model-unavailable;
  - 502 model-reply-unusable (not 422);
  - 401 sign-in-too-old;
  - `/health/db` 503 is Problem Details with extension members (`database-unreachable`).
- **Request context.** All seven fields are required; `ip_address` may be null. `company_code` and `branch_code` come from the body.
- **CORS.** `Cors:AllowedOrigins` plus `Cors:AllowedOriginSuffixes` (default `lovable.app`, `lovableproject.com`, `novadhruv.com`). No allow-everything fallback; the service refuses to start if both lists are empty.
- **Database.**
  - Connection strings are in each driver's own format; for MariaDB that is a JSON object of PyMySQL arguments.
  - `migrate` refuses on MSSQL, and takes its admin connection string only from `PULSEIQ_AGENTS_ADMIN_CONNECTION_STRING`, encrypted.
  - The login has rights on `pulseiq_agents_run` and read on the journal. Start-up refuses to start if a script is missing from the journal.
- **Columns**: `ai_agent_code`, `ai_agent_version`, `prompt_version`, `model_name`, `caller_code`, `failure_class_code`, `input_token_count`, `output_token_count`, `model_cost_amount` (decimal 18,6), `model_cost_currency_code`.
- **Cost.**
  - Prices are USD per million tokens; cached input is priced at the full input price.
  - The daily limit uses the tenant's day (`Tenant:TimeZoneId`); overshoot by calls already in flight is accepted.
  - A limit refusal writes **no** run row; the warning log line is the record.
  - `model_name` in the row is the configured model. No model fallback.
- **Privacy.** Every unexpected error is logged by **type and place only, never its message or a traceback**. This applies in the gateway, the request envelope and the log formatter (`platform/logs.error_fields`). Spans have `record_exception=False`.
- **The two runs.**
  - Unit run (`uv run pytest`): no database test, no parity test, no skips.
  - Evidence run (`uv run pytest evidence [--items postgres,mariadb,mssql,cipher]`): nothing skips; a missing setting fails and names what is missing. `tests/test_evidence_run.py` guards this.
- **MSSQL evidence terms (Q19 released).**
  - DevOps run it on STUK staging as `pulseiq_agents`; the test checks `SUSER_SNAME()`.
  - It touches only rows tagged `ai_agent_code = 'zz_db_test'`, and every deleting statement carries the tag in its `WHERE` (`purge_batch(..., ai_agent_code=...)`).
  - It deletes those rows at the start and at the end.
  - A test row may cost more than zero **only if dated 2001**.
  - The cost sum is asserted as `cost_since(2001-01-01 12:00) − cost_since(2001-01-03 00:00) = 0.123000`, with rows just before, on and after both boundaries.
- **Versions.** PostgreSQL 17.12 and MariaDB 11.4 are the right ones; use no feature newer than those.
- **Python** 3.14 (uses stdlib `uuid.uuid7()`); dependencies with exact pins in `uv.lock`; `tzdata`; `pyyaml` for development only.
- **Patch 04**: the `duration_ms` registry text is widened. No other patch changes.

---

## How to run things

```bash
# Unit run and checks
uv run ruff format --check src tests tools evidence
uv run ruff check src tests tools evidence
uv run mypy
uv run pytest                                   # the unit run

# Evidence run, local Postgres and MariaDB (interim evidence only)
tools/local_db.sh setup                         # downloads, checks SHA-256, starts both servers
eval "$(tools/local_db.sh env)"
uv run pytest evidence --items postgres,mariadb
tools/local_db.sh remove                        # stop both servers and delete .local-db/

# Contract
uv run python tools/check_contract.py           # Spectral (Nova rules) + relapse + generated vs contract
```

The verified zips are cached in the session scratchpad (`...\scratchpad\dl\pg` and `\dl\maria`). Copy them into `.local-db/downloads/` to skip the download; if they are gone, `setup` downloads again.

---

## Gotchas found this session (save yourself the time)

1. **Git Bash rewrites environment values that start with `/`** when it passes them to a Windows program. A nova-cipher value can start with `/`, which broke `PULSEIQ_AGENTS_ADMIN_CONNECTION_STRING`. **Run `migrate` and `serve` from PowerShell**, not Git Bash.
2. **`uv` needs `UV_SYSTEM_CERTS=1`** here, for the corporate TLS chain. `uv` was upgraded with `pip` (it is not the standalone install).
3. **`pg_ctl start` hangs a piped shell** if the server inherits its output. `tools/local_db.sh` now sends the output to a log file.
4. **Postgres `GRANT USAGE ON SCHEMA`** only works from the schema's owner; from any other login it just warns. `tools/local_db.sh grants` runs it as `postgres`.
5. **No `dotnet` and no Docker on this machine.** Secrets for local tests are encrypted with `tests/cipher_helpers.encrypt_for_test`, never with `nova-cipher`.
6. **`git apply` in novadhruv** needs `-c safe.directory='*'` (the folder belongs to Administrators). Only ever use `--check` there; never write to it.
7. **Prove every new test can fail** (break the code on purpose, see red, restore). The expert expects this, and it has already caught four real problems:
   - a span leak of the model reply;
   - a gateway log leak;
   - a request-envelope log leak;
   - a database-shape test that ignored column widths.
8. **When the expert says something "did not reach me"**, re-send it in full in the chat reply.

---

## Next steps, in order

1. **Wait for the expert to confirm the MSSQL statement list.** If the expert asks for changes, make them, re-run the unit run and the local evidence run, and send the list again.
2. **When DevOps send the STUK staging MSSQL output** (via RJ): report the mssql item from it. You never run it yourself.
3. **When the team's Postgres and MariaDB test tenants are available:** the evidence run on each (`PULSEIQ_TEST_POSTGRES`, `PULSEIQ_TEST_MARIADB`, admin login), reported per item.
4. **When the nova-cipher sample arrives:** put it in `evidence/fixtures/nova_cipher_sample.json` (throwaway key, expected text; nothing else), then run `uv run pytest evidence --items cipher`. Then also remove the guard case `test_a_missing_cipher_sample_fails_the_evidence_run_and_names_it`, which fails on purpose once the sample exists.
5. **When the expert decides the Windows service host:** build it under `install/windows/` only, with `sc failure` restart actions, then fill in the install guide's service section.
6. **When the certificate source arrives:** build HTTPS with the accepted two-server design, and remove the `Server:HttpsPort` refusal in `platform/config.py`.
7. **After sign-off:** the handover patches are applied (by whoever the expert names), and the portfolio row status changes.
