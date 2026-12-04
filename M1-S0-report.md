# M1-S0 report: Python API agent to the PulseIQ Platform expert (via RJ)

4 Dec 2026. Repository `E:\Work\ISG\pulseiq-agent`, branch `main`, no remote (Q1). Tasks 2 to 9 are built and committed, one commit each. The three held items are not built: the Windows service host, TLS, and the MSSQL database tests. Everything below I ran in this session unless it says **not run**.

## 1. Commits

| Task | Commit |
|---|---|
| 1 Stage 0 reply | `40fb5e6` |
| 2 Project skeleton | `2ab5d63` |
| 3 Secrets (cipher, decrypt half) | `f9e9735` |
| 4 Sign-in | `3e41ab1` |
| 5 Database (Postgres/MariaDB; MSSQL script and module written) | `cce8e4f` |
| 6 Model gateway | `a427ee3` |
| 7 Agent pattern, `diagnostics`, two callers, note | `a3a4f12` |
| 8 Contract | `a755958` |
| 9 Self-verify, install guide, handover | `4bf8071`, and `07a3127` (stores the patches byte for byte) |

## 2. Self-verify lines (card lines 45 to 52)

| # | Line | Result |
|---|---|---|
| 1 | Lint, format and strict type check clean; unit tests green with no network and no model | **Passed** (output below) |
| 2 | Database tests green on MSSQL, Postgres and MariaDB; Postgres and MariaDB scripts applied on the test tenant | **Not run.** No database server on this machine and no Docker; the Postgres and MariaDB test tenants are owed (card Ready line 28). MSSQL is held (Q19). The tests are written (`tests/db/test_run_store.py`) and run when `PULSEIQ_TEST_POSTGRES` / `_MARIADB` / `_MSSQL` is set. |
| 3 | Contract lint clean with the Nova Spectral rules; the generated spec matches the hand-written one | **Passed** (output below) |
| 4 | MSSQL script handed to the DBA with a post-check query | **Written**, not run: `src/pulseiq_agents/platform/db/migrations/mssql/V001__create_pulseiq_agents_run.sql`, `db/mssql/post-check-V001.sql`, `db/mssql/grants-V001.sql`, `db/mssql/README.md`. Handing over is RJ's step. |
| 5 | Cipher parity test green against a sample made by `nova-cipher` with a throwaway key | **Not run.** The sample is owed (Q28); the test skips until `tests/fixtures/cipher/nova_cipher_sample.json` exists. **What did run:** decryption matches three values encrypted by .NET Framework's own AES in Windows PowerShell 5.1, repeating `cipher.cs` `EncryptWithKey` step by step (`test_matches_dotnet_aes_output`; one sample is non-ASCII, one spans several blocks). |
| 6 | A test proves no prompt text or model reply appears in logs or traces | **Passed**: `tests/test_privacy.py`. It uses real JSON logs at DEBUG (library loggers included) and real OpenTelemetry SDK spans. **It found a real leak, now fixed:** spans recorded exception stack traces, which carried the provider error quoting the reply. `record_exception` is now off on both spans. Before the fix the test failed. |
| 7 | A test proves the user and tenant written to the run register come from the token, not the request body | **Passed**: `tests/test_diagnostics_api.py::test_run_row_user_and_tenant_come_from_the_token_not_the_body` (body says `rjha`, token says `RJHA`; the row says `RJHA`). |
| 8 | Install guide and "how to add an agent" note written | **Written**: `docs/install-guide.md` (Windows service and HTTPS sections wait for the held decisions), `docs/how-to-add-an-agent.md`. |

```
== uv sync --frozen (lock + hashes)
 ~ pulseiq-agents==0.1.0 (from file:///E:/Work/ISG/pulseiq-agent)
== ruff format --check src tests tools
74 files already formatted
== ruff check src tests tools
All checks passed!
== mypy (strict)
Success: no issues found in 53 source files
== pytest
SKIPPED [1] tests\db\test_run_store.py:163: not run: PULSEIQ_TEST_POSTGRES not set
SKIPPED [1] tests\db\test_run_store.py:163: not run: PULSEIQ_TEST_MARIADB not set
SKIPPED [1] tests\db\test_run_store.py:163: not run: PULSEIQ_TEST_MSSQL not set (MSSQL tests held, expert reply Q19)
SKIPPED [1] tests\db\test_run_store.py:180: not run: PULSEIQ_TEST_POSTGRES not set
SKIPPED [1] tests\db\test_run_store.py:180: not run: PULSEIQ_TEST_MARIADB not set
SKIPPED [1] tests\db\test_run_store.py:180: not run: PULSEIQ_TEST_MSSQL not set (MSSQL tests held, expert reply Q19)
SKIPPED [1] tests\test_secrets.py:91: not run: the nova-cipher sample is owed by RJ or DevOps (Q28)
158 passed, 7 skipped in 7.52s
== tools/check_contract.py
Spectral: 0 finding(s) in openapi-pulseiq-agents.yaml (0 in all files read)
Relapse test (each rule must fire on an injected violation):
  relapse nova-no-get-on-versioned-paths           fires on a GET on an /api/v1 path
  relapse nova-no-query-parameters                 fires on a query parameter
  relapse nova-no-inline-context-fields            fires on tenant_id declared in a Request schema
  relapse nova-request-body-composes-context       fires on a request body without allOf
  relapse nova-errors-are-problem-json             fires on an error response as application/json
  relapse nova-write-documents-400                 fires on a POST without a 400 response
  relapse nova-correlation-id-documented           fires on a 200 without the correlation header
  relapse nova-operation-id-camel-case             fires on a snake_case operationId
Generated spec vs contract: 0 difference(s)
CONTRACT CHECK PASSED
```

**Smoke test of the real command, as a separate process:**
- A wrong `ENCRYPTION_KEY` gives exit 2 and the message "Database:ConnectionString could not be decrypted ... the padding is wrong".
- The right key with an unreachable database gives exit 2 and the message "Cannot use the nova_pulseiq database (Postgres): ConnectionTimeout ...".
- `migrate` with `DbType=MsSql` gives exit 2 and the message "never runs on MSSQL".

A full start (`serve` answering requests) was **not run**, because it needs a database.

**Card checks covered by automated tests** (the card's "automated instead of manual" list):

| Check | Test |
|---|---|
| Bad signature, expired, other issuer, HS256 (including HS256 signed with the public key), `alg none`, unknown `kid` | `tests/test_tokens.py` |
| Missing request context fields | `tests/test_api_sign_in.py`, one test per field |
| Wrong `ENCRYPTION_KEY` stops start-up | `tests/test_startup.py` |
| No prompt text in logs | `tests/test_privacy.py` |
| Run row user from the token | `tests/test_diagnostics_api.py` |
| Timeout and provider errors classified | `tests/test_gateway.py` |
| Lifetime helper refuses a token about to expire | `tests/test_tokens.py` |
| Purge removes old rows | `tests/test_purge.py` |

## 3. Database tests per dialect

| Dialect | Result |
|---|---|
| Postgres | **Not run**: no database here; test tenant owed. Script, module and `migrate` written; script splitting and shape tested without a database. |
| MariaDB | **Not run**: same. |
| MSSQL | **Not run**: held (Q19). No script has been applied to any MSSQL instance. |

If the expert agrees, I can run Postgres and MariaDB locally before the tenants arrive, from the official portable server builds in a scratch folder. That would be reported as "local instance", not "test tenant".

## 4. Where things are

| What | Where |
|---|---|
| MSSQL script | `src/pulseiq_agents/platform/db/migrations/mssql/V001__create_pulseiq_agents_run.sql` |
| MSSQL post-check | `db/mssql/post-check-V001.sql`, ends in one line, `PASS` or `FAIL: ...` |
| MSSQL grants | `db/mssql/grants-V001.sql` |
| Install guide | `docs/install-guide.md` |
| How to add an agent | `docs/how-to-add-an-agent.md` |
| Contract | `contract/openapi-pulseiq-agents.yaml` |
| Patches for novadhruv (Q2) | `handover/novadhruv/01..05` (below) |

**The novadhruv patches.** Each applies cleanly to the current tree; checked with `git apply --check -p1`, and nothing was written there.

| Patch | What it changes |
|---|---|
| 01 | The ports register: row 20, and the CommonUX JWKS hop |
| 02 | The contract, as `openapi/openapi-pulseiq-agents.yaml` |
| 03 | The portfolio row |
| 04 | The naming registry: table 242 `pulseiq_agents_run` (`pqar`) and columns 1199 to 1208. Verified by rebuilding the registry from the patched SQL in a scratch folder. Renumber the ids if they are taken meanwhile. |
| 05 | `worker-processes.md`: the purge, as a row and a section |

## 5. Contract changes I had to make

1. **The `/health/db` 503 is now Problem Details, with `database`, `db_type`, `reachable` and `latency_ms` as extension members.** Spectral's `nova-errors-are-problem-json` found it was `application/json`. I followed Nova.Gmail.Api's contract. Code and contract changed together; `type` is `urn:nova:pulseiq-agents:database-unreachable`.
2. **The 429 carries `Retry-After`**: the seconds until the tenant's next day. The shared Nova `TooManyRequests` response makes that header required, so the code now sends it.
3. **Order of work:** the card puts the contract at task 8, after the routes. I wrote the routes from the prompt, then the contract to the standard, then compared the two.

## 6. Answers you asked for

- **Q9, clock skew.** Microsoft's page for `TokenValidationParameters.DefaultClockSkew` (https://learn.microsoft.com/en-us/dotnet/api/microsoft.identitymodel.tokens.tokenvalidationparameters.defaultclockskew, Microsoft.IdentityModel.Tokens 8.23.0 view) says "300 seconds (5 minutes)". The `ClockSkew` property page does not itself say it starts at `DefaultClockSkew`; that link is inferred, not stated. `Jwt:ClockSkewSeconds` defaults to 300.
- **Q22, wire contract.** Read in full; no conflict with your reply. Two of its rules are now in code:
  - a token without `tenant_id` is 403 (§5);
  - a preflight is 204 and never 401 or 403 (§1).
- **Section 6, Python.** Both checks passed. Python 3.14.10 has `uuid.uuid7()` (ran `uuid.uuid7()`, version 7). Every agreed package installed on 3.14 for Windows, including `pyodbc` 5.5.0, `psycopg[binary]` 3.3.9 and `cryptography` 51.0.1. Pins and hashes are in `uv.lock`. Added: `tzdata` (needed on Windows for `Tenant:TimeZoneId`) and `pyyaml` (development only, for the contract comparison).
- **Section 3.2, serving HTTP and HTTPS from one process.** Proposal:
  - one asyncio loop runs two `uvicorn.Server` objects over the same FastAPI app, `asyncio.gather(http.serve(), https.serve())`;
  - the HTTPS `Config` gets `ssl_certfile`, `ssl_keyfile` and `ssl_keyfile_password`. These parameters are in uvicorn 0.55's `config.py`, lines 238 to 240;
  - the second server runs with `lifespan="off"`, so start-up and shut-down run once;
  - one stop signal sets `should_exit` on both servers.

  Python's `ssl` module takes PEM files, so a PFX certificate (as Kestrel uses) would need converting to PEM. The key password would be a nova-cipher encrypted setting. I need the certificate source before building it.

## 7. Built but not asked for, or asked for and left out

**Built, not asked:**
- `pulseiq-agents purge` and `pulseiq-agents migrate`. Both were agreed at Stage 0 but are not in the prompt.
- `Retry-After` on the 429.
- Requests with a query string are refused (400).
- Each Spectral rule is relapse-tested (made to fire on an injected violation), as novadhruv's `openapi/README.md` asks.
- A test that proves the contract comparison can fail.
- `tools/check_naming_registry.py`.
- Grants scripts for all three dialects.
- `appsettings.template.json`.

**Asked for, left out:**
- The Windows service install, TLS and the MSSQL database tests (held by you).
- The database tests and cipher parity (not run, above).
- Confirming port 20 is free on the boxes (owed by DevOps).

**Decisions to confirm:**

1. The run row's `model_name` is the configured model (the one asked for and priced), not the name the provider echoes back. The provider's name goes to the trace.
2. Cost prices every input token at the full input price, cached tokens included (PydanticAI counts them in `input_tokens`). The figure can overstate the bill, never understate it.
3. The OTLP exporter speaks HTTP (the agreed library). The .NET services export over gRPC to port 4317, so this service needs the collector's HTTP port, usually 4318. The install guide says so.
4. No server-side model fallback is enabled. If a model declines, the call is a classified failure, rather than being answered silently by another model.
5. The registered `duration_ms` describes a BRCM request timing. I reuse the name for model-call time; the registry text may want widening.
6. On MSSQL the primary key is a `uniqueidentifier` holding a uuid v7, as in Nova.PulseIQ.Api. SQL Server does not order those by time, so inserts land at scattered places in the index. Low volume, so I left it as the precedent has it.

**Still open on the card's Ready list:**
- the MSSQL script run;
- the `pulseiq_agents` login;
- port 20 confirmed;
- the STUK staging token decode (`RS256`, `kid nova-2026-09`);
- the model key;
- outbound HTTPS from the box;
- the CORS list;
- the Postgres and MariaDB tenants;
- STUK staging issuer and audience (Q6);
- the nova-cipher sample (Q28).

**Estimate.** Six man-days stand. The held items (Windows service host, TLS, MSSQL tests) and the DevOps installation are the remaining work.
