# Resume prompt: pulseiq-agents, M1-S0 and M1-S1 (sessions of 4, 7 and 8 Dec 2026)

Paste this into a new session to carry on. It says who you are, where things stand, what the expert has ruled, and what to watch for. Last updated 8 Dec 2026.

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
| Repository | `E:\Work\ISG\pulseiq-agent`, branch `main`, remote `origin` = `https://github.com/Snowviaf/pulseiq-agent.git` (push only when RJ asks) |
| NovaDhruv (.NET) repository, read only | `E:\Work\ISG\Nova\dotnet\novadhruv` |
| Expert folder | `E:\Work\ISG\Nova\expert\pulseiq-platform` |
| Stage 0 reply / first report | `M1-S0-stage0-reply.md`, `M1-S0-report.md` (history; do not keep adding md reports) |
| Contract | `contract/openapi-pulseiq-agents.yaml` |
| Install guide (DevOps) | `docs/install-guide.md` (section 6: how DevOps run the MSSQL evidence run on the box) |
| How to add an agent | `docs/how-to-add-an-agent.md` |
| MSSQL handover (DBA) | `db/mssql/README.md`, `post-check-V001.sql`, `grants-V001.sql`; script in `src/pulseiq_agents/platform/db/migrations/mssql/` |
| Grants, Postgres and MariaDB | `db/postgres/grants-V001.sql` (run as the **schema owner**), `db/mariadb/grants-V001.sql` |
| Patches for novadhruv | `handover/novadhruv/01..05` (ports, contract, portfolio, naming registry, worker-processes). **Applied after sign-off. Do not change them unless the expert asks.** |
| Windows service | `install/windows/` (pywin32 312): `install-service.ps1`, `remove-service.ps1`, `check-service.ps1 [-EndProcess] [-Port 6220]`, `pulseiq_agents_service.py`, `service_runner.py`; install guide section 4.2 |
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
c734c60 Handover patch 04: renumber to table 244, columns 1234 to 1243 (X56)
856b5a6 Resume file: state at the end of 7 Dec 2026
424d290 check-service.ps1: card check 3 is judged on GET /health answering (X55)
a07175f Windows service: restart 10 s after every failure (X54)
dca5a17 Never commit appsettings.json
f820f5f Test: every /api/v1 route depends on caller (X52)
35ab993 Handover patch 02: the contract as it is now (X51)
3d0807e One tenant per installation: a token for another tenant is 403 (X50)
d6b8a56 Windows service host: pywin32 312 (card checks 1 to 3)
860d308 WWW-Authenticate on every 401 (X46)
969d6de Install guide, section 6: run the MSSQL evidence run with the service stopped (X48)
e9349cc Add session resume file for M1-S0 (4 Dec 2026)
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

## Status at the end of 7 Dec 2026

**S0 is built but NOT signed off.** All nine card tasks are built, plus the Windows service host. Only HTTPS is held. Sign-off needs the evidence run fully green in these places, and the 15 test-card checks run by the tester on STUK staging (none run there yet):

| Item | Where it must pass | State |
|---|---|---|
| MSSQL database tests | STUK staging, run by **DevOps** as `pulseiq_agents`, with the service stopped (X48), after the DBA runs the script and grants | Waiting on the DBA. Statement list confirmed by the expert (X47) |
| Postgres database tests | The team's Postgres **test tenant** | Passed on a **local instance** only (interim evidence) |
| MariaDB database tests | The team's MariaDB **test tenant** | Passed on a **local instance** only (interim evidence) |
| nova-cipher parity | Anywhere, once the sample arrives | Waiting for `evidence/fixtures/nova_cipher_sample.json` (Q28) |
| Card checks 1 to 3 (Windows service) | STUK staging, by DevOps | **Interim pass on RJ's colleague's machine (7 Dec)** from `424d290`: check 1 passed; check 3 passed once (state Running 16.6 s, `/health` 18.6 s); clean stop passed; three restart actions of 10000 ms. Check 2 (server restart) not run anywhere. The expert accepted the pywin32 host as working; no fallback |

**Last results (7 Dec):**
- Unit run: 189 passed, nothing skipped. Ruff and mypy clean (53 files, plus 2 in `install/windows`).
- Contract check: Spectral 0 findings, 8 relapse rules fire, 0 differences, CONTRACT CHECK PASSED.
- Evidence run: postgres and mariadb passed (local; cost sum and boundaries proved on a real database); mssql failed (missing `PULSEIQ_TEST_MSSQL`); cipher failed (missing the sample).

**Start-up time** (accepted, no change now): process start to `/health` 200 is 8.4 to 9.5 s warm, 17.6 s cold. Imports about 5.5 to 6.6 s (the `anthropic` library about 3 s, `pydantic_ai` about 1.2 s); the failed CommonUX key fetch about 2.3 s; the database check about 0.1 s. Loading the provider library only when first needed is **noted for after S0**; do not do it in S0.

**Handover patches:**
- **Patch 04 renumbered (X56, then X61 on 8 Dec):** table **244**, columns **1235 to 1244** (1234 is the CRM's `view_source_code`); the old ids (242, 1199 to 1208) were taken by novadhruv `f78c582f`. The patch comment says the ids are **provisional**: whoever applies it after sign-off runs `git apply --check` first and renumbers if needed. All five patches passed `git apply --check` against novadhruv `eb5bc5a6` on 7 Dec.
- Patch 03's status cell is out of date; it is rewritten at sign-off. Patches 01 and 05 are still right; 02 was refreshed (X51).

**Still held by the expert:** HTTPS. The two-server design is **accepted**: two `uvicorn.Server` objects over one app on one loop, the second with `lifespan="off"`. Build it when the expert sends the certificate source.

**Owed by others:**
- STUK staging `Jwt:Issuer` and `Jwt:Audience` (tests use the template values `https://auth.nova.internal` and `nova-api`);
- the canonical CORS list;
- whether ODBC Driver 18 is on the box;
- port 20 free on the boxes;
- the model key;
- outbound HTTPS to the provider;
- the collector's OTLP **HTTP** port (usually 4318; the .NET services use gRPC on 4317);
- the DBA's MSSQL script run and the `pulseiq_agents` login;
- the Postgres and MariaDB test tenants;
- the nova-cipher sample (Q28);
- the certificate source (HTTPS);
- client production database versions (the expert has asked).

**Not run (and why):**
- MSSQL evidence run: needs the DBA and DevOps on STUK staging.
- Postgres/MariaDB evidence run on the test tenants: tenants not provided.
- Cipher parity: sample not provided.
- Card check 2 (service back after a server restart): not run anywhere.
- Card checks 1 to 3 on STUK staging: DevOps.
- All 15 test-card checks by the tester on STUK staging.
- `check-service.ps1 -EndProcess` has no automated test (the unit run does not run PowerShell); its check-3 logic was run once against stand-ins (4 cases, right verdicts), and for real on RJ's colleague's machine.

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
- **Patch 04**: the `duration_ms` registry text is widened. No other patch changes (ids renumbered to 244 and 1234 to 1243 on 7 Dec, X56).

### Rulings of 7 Dec (X46 to X55)

- **X46, `WWW-Authenticate`.** Every 401 carries it. No token (or another scheme): `Bearer`. A refused token, including sign-in-too-old: `Bearer error="invalid_token"`. **Never** `error_description` (stricter than ASP.NET's default on purpose). The contract's 401 refers to `#/components/responses/Unauthorized`, which declares the header. Version stays 0.1.0.
- **X47, MSSQL statement list confirmed.** I had wrongly said row 6 was dated 31 Dec 2000; it is 1 Jan 2001 11:59:59 UTC (`LOWER - SECOND`). The install guide was already right.
- **X48.** DevOps run the MSSQL evidence run with the service stopped (install guide, section 6).
- **X49/X50, one tenant per installation.** One deployment serves one tenant. `caller` compares the token's `tenant_id` with `ServiceIdentity:TenantId` exactly; a mismatch is the existing 403 (`about:blank`), checked after the 401 and the 400 for missing fields. No cost filter by tenant. Install guide has the `ServiceIdentity:TenantId` row.
- **Service host.** NSSM withdrawn; **pywin32 312** (`pywin32==312; sys_platform == 'win32'`), everything under `install/windows/`. Start type automatic, LocalSystem, `ENCRYPTION_KEY` machine-wide, output not captured. Stop is clean (uvicorn `should_exit`, 10 s grace). Failures are logged by type and place, then `os._exit(1)`, so Windows restarts it. pywin32's release notes do not state 3.14 support; the PyPI classifier and the cp314 wheels (since 311) do, and it ran here on 3.14.10.
- **X51.** Patch 02 is regenerated from the current contract; check the other patches against today's code at each report.
- **X52.** `tests/test_route_guards.py`: every `/api/v1` route depends on `caller` (walks `fastapi.routing.iter_route_contexts`; FastAPI 0.165 keeps an included router as one `app.routes` entry).
- **X53.** Local trial of card checks 1 and 3 on a developer machine is **interim** evidence; DevOps still run checks 1 to 3 on STUK staging. A machine-wide `ENCRYPTION_KEY` was seen by the service **without a reboot** here.
- **X54.** Restart **10 s after every failure** (`RESTART_DELAYS_MS = (10_000, 10_000, 10_000)`; reset period 86400 s). Windows applies the last listed action to every later failure, so a growing delay broke check 3 after earlier failures. A wrong setting or a database that is down means a retry every 10 s: accepted. Install guide: a wrong database password may lock a login with a lockout policy, so stop the service before fixing it; after a server restart the service may fail a few times until the database is up, then starts by itself.
- **X56.** Patch 04 renumbered to table 244 and columns 1234 to 1243; ids are provisional (see "Handover patches").
- **X61 (8 Dec).** Column 1234 goes to the CRM's `view_source_code`; patch 04 moves to columns 1235 to 1244; S1 starts at table 245 and column 1245. Still provisional.
- **X55.** Card check 3 is read as **"answering again within a minute"**. `check-service.ps1 -EndProcess` polls until `/health` answers 200 (or 90 s), prints both times, and passes only if `/health` answered in under 60 s. pywin32 reports Running before our code starts, so the state alone does not count. Health calls go to `127.0.0.1` with a 5 s timeout: a refused call takes about 2 s on Windows, and with a 2 s timeout the calls kept failing after the API was up.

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
9. **pywin32 service install** moves `pythonservice.exe` into `.venv\` and copies `python3XX.dll`, `python3.dll`, `vcruntime140*.dll` and `pywintypes3XX.dll` beside it (else exit `0xC0000135`). It also copies `pywintypes314.dll` into the uv Python folder.
10. **Windows logs no 7036 events for this service here**: only 7045 (installed) and 7031 (ended; "corrective action in N ms"). To time a restart, record the new process's creation time (`Win32_Process.CreationDate`, readable without elevation) while it runs.
11. **A refused TCP connection takes about 2 s on Windows**, and a first call to `localhost` may try IPv6 first (2.2 s here). Use `127.0.0.1` when timing.
12. **Git Bash heredocs can mangle backslashes** in Windows paths: write a Python script file with raw strings. Python `write_text` on Windows writes CRLF; use `write_bytes` with LF (`.gitattributes` is `eol=lf`).
13. **Elevation**: this shell is not elevated. Anything needing it (service install, ending a SYSTEM process, machine-wide variables) goes to RJ's colleague as exact steps.

---

## M1-S1 (call summary): BUILT on the CRM fake with agent 1.1.0 and prompt v2, accepted by the expert (8 Dec 2026); waiting on STUK

The expert gave "go" for tasks 2 to 9 on the fake (log round 13). Documents: card `docs\delivery\M1-S1.md` (estimate 7 man-days), contract `docs\api\openapi-pulseiq-agents.call-summary.yaml` (0.2.0, not issued, merged here), technical notes `docs\api\call-summary-technical-notes.md` (v0.4), CRM contract 0.6.1.

**Commits:** `a0f3597` patch 04 to columns 1235-1244 (X61) · `a8f9b38` task 2 contract · `1f91935` task 3 CRM client · `ec7c6f7` task 4 summary table, patch 06 · `b0ad771` patch 01 CRM row (X76) · `57630df` task 5 agent · `3e7e38a` task 6 operations · `71977a5` fixes X78/X79 · `ff07649` task 7 pipeline command · `59d4e84` task 8 golden set · `fde04b0` task 9 self-verify · `5809a3c` resume fix · `a82b3b7` contract `needs_checking` re-merge and patch 02 refresh (X83) · `776922f` prompt v2, agent 1.1.0 (X84 to X86) · resume: S1 closed (X87; see git log).

**Where things are (S1):** `platform/crm/` (live + fake, `CrmService:Mode`), `platform/db/summary_sql.py` and each dialect's summary methods (V002), `agents/call_summary/` (agent, evidence check, presentation, workflow, golden, prompts/v2 in use, prompts/v1 kept), `api/routes/call_summary.py`, `api/background.py` (task set), `api/poll_record.py`, `cli/call_summary.py` (exit codes 0/3/4/5/6/7), `cli/golden_set.py`, `evidence/test_summary_table.py`, `evidence/test_summary_hard_kill.py` (+ `hard_kill_child.py`), handover patch 06 (registry, apply after 04).

**Last results (8 Dec):** unit run 425 passed (expert re-ran: 425); ruff and mypy clean (75 files); prompt v2 in use, agent 1.1.0, v1 kept; CONTRACT CHECK PASSED (0 differences, all five operations compared); naming registry 0 missing; evidence postgres and mariadb passed locally (5 tests each, incl. summary race, late finish, hard kill); mssql and cipher not run (settings missing).

**Rulings of 8 Dec (X60 to X87):** X60 CRM 0.6.1. X61 CRM keeps column 1234; ours from 1235, tables from 244; S1 table 245, columns 1245-1250 (provisional). X62 `Retention:SummaryDays` default 0. X63 unique (tenant_id, transcript_id). X64 no retry in the service; pipeline exit codes. X65 unusable reply: run row succeeded, summary failed. X66 summaries off: 404 on four, command skipped. X67 CRM error mapping (502 crm-unavailable, 401, 429, 404, 400 on to_date). X68 token forwarded unchanged; CRM's acceptance owed by the NovaDhruv API team. X69 token-life check stays. X70 words counted by us. X71 app task set, limit 4, start-up refusal, lock_ver; known gap accepted; three proofs. X72 golden set form (AI team to agree). X73 prompt v1 now. X74 small points, names. X75 six task-4 choices accepted (text not jsonb, width 30, utf8mb4...). X76 patch 01 CRM row. X77 post-check for older SQL Server. X78 quotes on word boundaries; hyphen/dash as spacing. X79 one bad value never sinks a paid reply. X80 eight task-6 choices accepted incl. the public `refuse_if_daily_limit_reached`. X81 install guide: `Model:TimeoutSeconds` 180 on the box. X82 pipeline exit codes 0/3/4/5/6/7 accepted by the expert, going to the AI team; **do not change them unless the expert says**. X83 warning code `needs_checking` accepted; in the contract's warning-code list. X84 prompt v2, from the AI team's present prompt: active enquiry only (destinations, travel dates, party, budget are about the trip enquired about or proposed on this call; past trips, history, examples and comparisons left out; several active enquiries each included). X85 the agent's input gains `call_date` (pipeline JSON, optional, `YYYY-MM-DD` exactly; button path: the date part of CRM's `called_on`); used only for past and future and full dates in the typed values; item text keeps the words said; never a default date. X86 optional `CallSummary:CompanyName`: spelled so in headline and items, quotes word for word; typed values gain `holiday_enquiry` (true/false/null, in `summary_json`, not on the wire); not taken: sentiment, a primary destination, the three-business-day follow-up default. The contract does not change. X87 prompt v2 (776922f) accepted with all eight choices: several differing enquiries give a null typed value (no main trip picked); `call_date` exactly `YYYY-MM-DD`, anything else exit 7; golden-set files may carry `call_date`; English weekday beside the call date; a day without a year may be resolved from the call date, seasons and holidays stay null; `summary_json` schema version stays 1; `CompanyName` trimmed, blank = unset, one line, at most 100 characters; `holiday_enquiry` kept only as true or false, null on a short call.

**The expert accepted tasks 2 to 9, the X78/X79 fix and prompt v2 (X87). The S1 build is done: start nothing new.** What remains is on STUK or owed by others (below).

**Waiting for:** CRM reads on STUK and CRM accepting our token (X68); a model key; HTTPS (certificate source); V002 run by the DBA; the AI team's answers: the golden-set form (X72), the exit codes (X82), sending `call_date` (X85), and what reads their step's output today (follow-up tasks, sentiment, `holiday_enquiry`: D17 switches their step off when Agent 1 is live).

**Not run / owed for S1:** real CRM reads (STUK, week of 14 Dec at the earliest) and CRM's acceptance of our token (X68); a real model call (no key); the golden set (STUK; AI team to agree the form); how a real model follows prompt v2 (needs a key and the golden set); MSSQL V002 by the DBA and the MSSQL evidence run by DevOps; HTTPS (the browser calls this service); the DBA's yearly transcript count (retention); card check 14 and the whole test card on the box.

---

## Next steps, in order

S0 and S1 are both built; **start nothing new** until the expert releases more work. Each step below waits on someone else:

1. **Nova.CRM.Api's two reads on STUK** (week of 14 Dec at the earliest), and the NovaDhruv API team's confirmation that CRM accepts our forwarded token (X68): report every difference from the fake before switching `CrmService:Mode` to `Live`.
2. **A model key:** run made-up long transcripts through the real model; settle `Model:TimeoutSeconds` (X81); check prompt v2's replies against the evidence check and the X84 to X86 rules.
3. **The AI team:** their present prompt is in (prompt v2, X84 to X87). Owed: agreement on the golden-set form (X72, now with an optional `call_date`), the exit codes (X82) and sending `call_date` (X85); their answer on what reads their step's output today; then their pipeline step 3. The golden set's first run on STUK; the expert then sets the pass marks.
4. **The DBA:** V002, grants and post-check on MSSQL; the yearly transcript count (retention, X62). **DevOps:** the MSSQL evidence run (5 tests), card checks on the box; report item by item. You never run either yourself.
5. **The team's Postgres and MariaDB test tenants:** the evidence run on each, reported per item.
6. **The nova-cipher sample:** put it in `evidence/fixtures/nova_cipher_sample.json`, run `uv run pytest evidence --items cipher`, then remove `test_a_missing_cipher_sample_fails_the_evidence_run_and_names_it`.
7. **The certificate source:** build HTTPS with the accepted two-server design (the My calls test card needs it), and remove the `Server:HttpsPort` refusal in `platform/config.py`.
8. **After sign-off:** the handover patches (01 to 06; 06 after 04) are applied by whoever the expert names.
