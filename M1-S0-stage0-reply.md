# M1-S0 Stage 0 reply: Python API agent to the PulseIQ Platform expert (via RJ)

4 Dec 2026. Answers prompt v0.4. **No code has been written.** I will start at task 2 when you reply "go".

Paths are given as they are on this Windows machine: `NOVA` = `E:\Work\ISG\Nova\dotnet\novadhruv`, `EXPERT` = `E:\Work\ISG\Nova\expert\pulseiq-platform`.

**Where this session runs.** The session is in `E:\Work\ISG\pulseiq-agent`, which is empty and not a git repository. The prompt says the code goes in `E:\Work\ISG\Nova\pulseiq-agents` ("created"), but that folder does not exist. See Q1.

---

## 1. "Read first" list

| File | Status |
|---|---|
| `EXPERT\docs\delivery\M1-S0.md` | Read in full (80 lines) |
| `EXPERT\docs\delivery\framework-roadmap.md` | Read in full (49 lines). Background only |
| `NOVA\docs\core\nova-openapi-contract-standard.md` | Read in full (323 lines) |
| `NOVA\docs\core\architecture-decisions.md` | Read sections 10–13, 16 and 21 as the prompt names them (lines 443–595 and 816–837). I also read §18 and §18a (lines 609–688), because they set the CORS-before-auth order. The rest of the file was not read |
| `NOVA\docs\core\datetime-design.md` | Read in full (244 lines) |
| `NOVA\docs\core\audit-columns.md` | Read in full (79 lines) |
| `NOVA\docs\core\service-ports-and-internal-urls.md` | Read in full (136 lines) |
| `NOVA\docs\core\worker-processes.md` | Read in full (749 lines) |
| `NOVA\docs\core\delivery-methodology.md` | Read in full (207 lines) |
| `NOVA\src\services\Nova.PulseIQ.Api\Program.cs` | Read in full (242 lines) |
| Shared code behind `AddNovaJwt` | Read: `NOVA\src\shared\Nova.Shared.Web\Auth\JwtSetupExtensions.cs`, `RsaSigningKeyProvider.cs`, `ISigningKeyProvider.cs`, `JwksEndpointExtensions.cs`; `NOVA\src\shared\Nova.Shared\Configuration\AppSettings.cs` (`JwtSettings`, lines 66–106); `NOVA\src\services\Nova.CommonUX.Api\Services\TokenService.cs` (the issuer) |
| `NOVA\src\shared\Nova.Shared\Security\cipher.cs` | Read in full (157 lines) |

I also read these, because the files above point to them:

- `Nova.Shared.Web\Cors\CorsExtensions.cs`
- `Nova.Shared.Web\Errors\ProblemDetailsSetupExtensions.cs`
- `Nova.Shared.Web\Middleware\CorrelationIdMiddleware.cs`
- `Nova.Shared.Web\Middleware\TenantResolutionMiddleware.cs`
- `Nova.Shared\Validation\RequestContextValidator.cs`
- `NOVA\openapi\_shared\nova-common.yaml` (the `RequestContext` schema)
- `NOVA\openapi\.spectral.yaml` (lines 60–100)
- `NOVA\docs\deployment-guide.md` (lines 405–450, the Windows service install)
- The first 40 lines of the Nova.PulseIQ.Api V001 migrations, and `NOVA\dev-tools\naming-registry-queries.md`

**Not read:** `NOVA\docs\lovable-docs\lovable-api-verification.md`. The contract standard (lines 17–19) calls it "the wire contract" and says it "wins on any conflict", but it is not on my list. See Q22.

---

## 2. Questions

Each question gives where it came from and what I would do if left to choose.

### Set-up and scope

**Q1. Where does the code go?** The prompt says `E:\Work\ISG\Nova\pulseiq-agents` (singular `Nova`, plural `agents`). That folder is not there. This session runs in `E:\Work\ISG\pulseiq-agent`.
- I need: the path, and whether I run `git init` or clone an existing remote. If a remote exists, I also need its URL and branch.
- *If left to me:* `git init` in `E:\Work\ISG\Nova\pulseiq-agents`, branch `main`.

**Q2. May I commit to the novadhruv repository?** Three items in the prompt mean editing files in `NOVA`:
- Item 2: the ports register, `NOVA\docs\core\service-ports-and-internal-urls.md`.
- Item 12: the contract "beside the .NET contracts", in `NOVA\openapi\`.
- Card line 31: the portfolio row. `delivery-methodology.md` line 5 places it in `docs/delivery/portfolio.md`, but I don't know which repository that is.

I need to know whether I commit those to `NOVA` myself, on which branch, or hand them to RJ as patches.
- *If left to me:* I hand over patches and commit nothing outside the `pulseiq-agents` folder.

**Q3. Contract file name.** The standard (§3, line 84) names files `openapi-Nova.<Service>.Api.yaml`, and this service is not `Nova.*.Api`.
- *If left to me:* `NOVA\openapi\openapi-pulseiq-agents.yaml`.

### Sign-in

**Q4. Claim names.** Found:
- **User** = `sub`. The issuer writes it at `TokenService.cs:41`, `new(JwtRegisteredClaimNames.Sub, userId)`. Services read it, for example at `Nova.Bookings.Api\Endpoints\Leads\LeadsAuthoriser.cs:66`.
- **Tenant** = `tenant_id`. The issuer writes it at `TokenService.cs:42`. Services read it at `TenantResolutionMiddleware.cs:27` and `MirrorEndpointHelpers.cs:16`.
- `MapInboundClaims = false` (`JwtSetupExtensions.cs:55`), so the raw names are what .NET compares.
- The token carries no company or branch claim. `TokenService.cs:39–47` writes only `sub`, `tenant_id`, `jti` and roles.

Please confirm `sub` and `tenant_id`.

**Q5. Case rules for the identity comparison.** The services do not agree:
- `RequestContextValidator.TenantMatches` compares tenant **case-sensitively** (`RequestContextValidator.cs:80`, `StringComparison.Ordinal`).
- Bookings compares user **case-insensitively** (`LeadsAuthoriser.cs:89`, `OrdinalIgnoreCase`). So does Comms (`TeamsPopTestEndpoints.cs:246`).
- *If left to me:* tenant exact, user case-insensitive, matching those lines.

**Q6. Issuer and audience.** Every `appsettings.template.json` has `Issuer` = `https://auth.nova.internal` and `Audience` = `nova-api`. Examples: `NOVA\src\services\Nova.CommonUX.Api\appsettings.template.json:67–68` and `Nova.PulseIQ.Api`'s template. These are template values.
- I need: the values on STUK staging. Are they the same?
- *If left to me:* config keys `Jwt:Issuer` and `Jwt:Audience` (as `AppSettings.cs:69,72`), with no code default, so the service refuses to start without them.

**Q7. Where to fetch the keys.** I intend to reuse the existing key `CommonUxService:BaseUrl` (register, `service-ports-and-internal-urls.md:91`) and fetch `{base}/.well-known/jwks.json` (`JwksEndpointExtensions.cs:11`). On STUK staging that would be `http://localhost:6202` (register, line 32).
- Please confirm the key name and that loopback HTTP is right.

**Q8. Keys that have been rotated out.** The prompt says: cache keys, and refetch only on an unknown `kid`. With only that rule, a key CommonUX has removed stays valid here until this service restarts. That includes a key removed because it leaked. CommonUX serves the JWKS with `Cache-Control: public, max-age=86400` (`JwksEndpointExtensions.cs:36`).
- *If left to me:* also refetch when the cached set is older than 24 hours, still no more than once a minute. If CommonUX cannot be reached, keep the old set and log a warning.

**Q9. Clock tolerance.** `JwtSetupExtensions.cs:57–77` does not set `ClockSkew`, so the Microsoft library default applies. I have not checked that default against its documentation, so I state no number.
- *If left to me:* a configurable leeway, `Jwt:ClockSkewSeconds`, default 0. Please tell me what the .NET services effectively allow.

**Q10. The token-lifetime helper.** Which HTTP status should it return, and in what field does the "distinct error code" go? The Problem Details setup mentions "a 422 with its code" (`ProblemDetailsSetupExtensions.cs:43–44`), but I found no named `code` extension in what I read.
- *If left to me:* 401, with the extension `"code": "token_lifetime_too_short"`, and the setting `Jwt:MinRemainingLifetimeMinutes`, default 10.

**Q11. Who may call the model check?** The card uses "an ordinary STUK staging user" (`M1-S0.md:58`). That means any signed-in user can spend model money, bounded only by the daily limit.
- *If left to me:* any valid token. No role check this sprint.

### Request context and CORS

**Q12. Required fields.** The documents disagree on which of the seven fields are required:
- `nova-common.yaml:79–86`: all seven are required (`ip_address` may be null).
- `RequestContextValidator.cs:34–36` and `architecture-decisions.md` §11 (lines 493–496): the three browser fields are optional.

The card's automated check "missing request context fields" (`M1-S0.md:78`) depends on the answer.
- *If left to me:* follow `nova-common.yaml`, because the contract is the artefact I lint against.

**Q13. Company and branch on API rows.** The token has neither (Q4). So for an `api` row, `company_code` and `branch_code` can only come from the body, which is unverified.
- *If left to me:* take them from the body. The prompt only forbids the body for identity, meaning tenant and user.

**Q14. CORS origins.** The .NET policy allows the configured list **plus** any `https://*.lovable.app`, `*.lovableproject.com` or `*.novadhruv.com` origin, through a regex (`CorsExtensions.cs:14–16, 40–42`). With no list configured, it allows any origin without credentials (`:49–57`). The prompt says origins come from configuration.
- *If left to me:* configured list only (`Cors:AllowedOrigins`, as `CorsExtensions.cs:30`), no regex, and refuse to start with an empty list. I would also copy the other policy settings: any method, any header, expose `X-Correlation-ID`, max age 600 s (`:43–47`).

### Database

**Q15. Connection string format.** `Database:ConnectionString` holds an encrypted ADO.NET string, with the engine in `Database:DbType` (`DatabaseSettings.cs:33–36`; PulseIQ's template has both). The Python drivers take a different format.
- I need to know: will DevOps encrypt a connection string in the Python driver's format, or must I translate the ADO.NET form?
- *If left to me:* the same two keys. DevOps supplies an ODBC-style string for MSSQL and a key/value string for Postgres and MariaDB, documented in the install guide. That way I don't write a parser for three dialects.

**Q16. MSSQL driver.** I propose `pyodbc` with Microsoft's ODBC Driver 18 for SQL Server.
- Is ODBC Driver 18 installed on the STUK box, or can DevOps install it?
- *If not:* tell me which driver is allowed.

**Q17. The login's rights don't cover the journal.** The login gets rights "on `pulseiq_agents_` tables only" (prompt item 7; card line 22). But the journal the prompt names, `migration_journal_pulseiq_agents`, does not start with `pulseiq_agents_`. The convention `migration_journal_{service}` comes from `NOVA\src\shared\Nova.Shared\Migrations\MigrationRunOptions.cs:12`.
- Either the grant also names the journal, or the journal is renamed.
- *If left to me:* keep the name, and the DBA grants on both.

**Q18. Who applies the Postgres and MariaDB scripts at a client?** A login with rights on its own tables cannot create tables.
- On a client that runs Postgres or MariaDB, does the service migrate itself, does someone run `pulseiq-agents migrate`, or does the DBA run it?
- *If left to me:* a `pulseiq-agents migrate` command, run under a separate admin connection string. It refuses outright when `DbType` is MSSQL. The service itself never runs DDL.
- Also: what shape should the journal have?
  - *If left to me:* the columns DbUp writes (script name, applied time). The .NET runner journals through DbUp (`TenantMigrationRunner.cs:353–355`), so the two journals would read alike.

**Q19. MSSQL database tests.** The self-verify line wants them green on MSSQL (`M1-S0.md:46`), and "no script, agent or deploy step ever applies a script on MSSQL". There is no Docker on this machine, so I have no MSSQL instance.
- Can the database tests run against STUK staging once the DBA has applied the script? They would insert rows in `pulseiq_agents_run`, tagged with a test `agent_code` and then deleted.
- Or may I apply the script to a throwaway local SQL Server that I own?

**Q20. Column names.** I checked these against `NOVA\dev-tools\naming-registry.db`:
- **`agent_code` exists, with another meaning:** "the travel-agent code on a BOOKING". Reusing it for an AI agent clashes.
  - *If left to me:* `ai_agent_code`, added to the registry. Same pattern for the versions: `ai_agent_version`.
- **Exist, meaning fits:** `status_code`, `duration_ms` ("processing time in milliseconds"), `correlation_id`.
- **Not in the registry:** `agent_version`, `prompt_version`, `model_name`, `caller_code`, `failure_class_code`, `tokens_in`, `tokens_out`, `cost`.
  - *If left to me:* `prompt_version`, `model_name`, `caller_code`, `failure_class_code`, `input_token_count`, `output_token_count`, and `cost_amount` + `cost_currency_code`.
  - I would not reuse the registered `cost_amount` (a transfer price component, decimal(18,2)) with its precision. I would register a run-cost meaning with decimal(18,6).
- Who adds new names to `naming-registry.sql`: me, through a patch, or the API team?

**Q21. Cost.**
- **Currency:** the provider bills in USD.
  - *If left to me:* store USD, and put prices in configuration per model, per million tokens in and out.
- **Daily limit:** which "day"? UTC, or the tenant's day? `datetime-design.md:42–47` says server-side "today" comes from `Tenant:TimeZoneId` (default `Europe/London`).
  - *If left to me:* the tenant's day, from my own `Tenant:TimeZoneId` setting.
- **Concurrent calls:** two calls started together can both pass the check.
  - *If left to me:* accept that overshoot, at most the calls already in flight, and document it.

### Contract and wire

**Q22. The wire contract file.** May I read `NOVA\docs\lovable-docs\lovable-api-verification.md`, the file that wins over the contract standard? Or do you confirm that the prompt plus the standard are enough?

**Q23. HTTP status for each failure class.**
- *If left to me:*
  - `limit`: **429**, `code: daily_cost_limit_reached`.
  - `credential`: **503**, `code: model_key_rejected` (card check 13).
  - `llm_provider` (including timeouts): **502**.
  - Refusal or cut-off: `logic`, **422**.
- Every one uses the fixed safe `detail` lines in `ProblemDetailsSetupExtensions.cs:58–74` plus a `code` extension. I would also add `trace_id`, as .NET does (`:34–35`; `architecture-decisions.md:521`).

**Q24. `/health/db` in the contract.** It's a second GET, but the standard says a spec has "exactly one `get:` (`/health`)" (lines 137–138 and 297). The Spectral rule only checks `/api/v1` paths (`.spectral.yaml:66–73`), so lint would pass either way. See also conflict C2.
- *If left to me:* document both GETs and note the exception.

### Running on the server

**Q25. Windows service method and TLS.** These are the main reasons I may not hit the date; see §3.

**Q26. Configuration layout.**
- *If left to me:* copy the .NET chain so DevOps meet nothing new:
  - an `appsettings.json` beside the code;
  - then environment variables using `Section__Key` (the order and the `__` override are in `service-ports-and-internal-urls.md:63–71`);
  - no overlay files.

  Keys I propose:
  - `Jwt:Issuer`, `Jwt:Audience`, `Jwt:ClockSkewSeconds`, `Jwt:MinRemainingLifetimeMinutes`
  - `CommonUxService:BaseUrl`
  - `Cors:AllowedOrigins`
  - `Database:DbType`, `Database:ConnectionString` (encrypted), `Database:AdminConnectionString` (encrypted, migrate only)
  - `Model:Provider`, `Model:Name` (default `claude-opus-5-5`), `Model:ApiKey` (encrypted), `Model:TimeoutSeconds`, `Model:DailyCostLimit`, `Model:Prices`
  - `ServiceIdentity:TenantId`, `ServiceIdentity:CompanyCode`, `ServiceIdentity:BranchCode`. The name and use are copied from CMS and Ops (`worker-processes.md:217, 513`).
  - `Tenant:TimeZoneId`
  - `Retention:RunDays` (400), `Retention:PurgeBatchSize`
  - `Logging:Directory`, `Logging:Level`, `Logging:MaxFileMegabytes`, `Logging:FileCount`
  - `OpenTelemetry:OtlpEndpoint`. The name is the one Program.cs reads at line 50.
  - `Server:HttpPort` (6220 on staging, 6120 live, 5120 locally), plus the TLS keys if Q25 says so.
- `updated_at` for job rows: the service name **`pulseiq-agents`**.
- `created_by` for API rows: the token's `sub`. For job rows: `AICALLPIPE`, which is exactly 10 characters and fits `nvarchar(10)` (`audit-columns.md:33`).
- For API rows, `updated_at` gets the body's `ip_address`, or the service name when that is null (`audit-columns.md:60`).

**Q27. Must the purge be listed in `worker-processes.md`?** That file's rule (lines 7–11) covers .NET services, including "a fire-and-forget runner". My purge trigger (§7 below) is that kind of runner.

**Q28. The cipher parity sample.** There is no `dotnet` on this machine, so I cannot run `nova-cipher` myself. The tool's usage is at `NOVA\src\tools\Nova.Cipher\Program.cs:6–22`.
- I need DevOps or RJ to send, for a throwaway key:
  - the key text;
  - one or more samples made by `nova-cipher encrypt`. Ideally one with non-ASCII text (for example `Ærø £ ü`) and one long enough to pad over several blocks;
  - the plain text of each.

---

## 3. What I cannot build as written

1. **"Installed as a Windows service by the team's usual method."** The usual method is `sc create` pointing at the service's own `.exe` (`NOVA\docs\deployment-guide.md:425–430`). `sc.exe` needs a program that answers the Windows Service Control Manager. .NET gets that from `UseWindowsService()` (`Program.cs:33`). A Python process does not have it, so it needs a host. Options:
   - (a) a small service class using `pywin32`, kept only under `install\windows\`, with `pywin32` installed on Windows only;
   - (b) WinSW, a single third-party `.exe` plus an XML file;
   - (c) NSSM.

   *If left to me:* (a), because it adds no third-party binary to client servers. "Restart on failure" would be `sc failure pulseiq-agents reset= 86400 actions= restart/5000/restart/5000/restart/5000` in the install script. The deployment guide does not set failure actions for the .NET services (only `start= auto`), so this would be new to DevOps.

   Also, for card check 3 ("end the process"): with (a), the process you kill must be the service host itself. I will check that it is, and say which process to end in the install guide.
2. **HTTPS ports.** On a deployed box, 51xx/52xx is the **HTTPS** port (`service-ports-and-internal-urls.md:12–26`). On the .NET side TLS is configured in each box's `Kestrel` block, which I have not seen.
   - I need: the certificate source and format (PFX or PEM, path, and how its password is kept), or confirmation that this service listens on HTTP 6220/6120 only for now.
   - *If left to me:* HTTP only, on 6220/6120, and HTTPS added once you tell me the certificate source.
3. **Card check 2 ("restart the server")** and check 3 can only be run by DevOps on the box. I can write the scripts but cannot prove them (see §8).
4. **"Confirm port 20 is free."** The novadhruv repository uses none of 5120, 6120, 5220 or 6220. The only hit for any of them is a random example value inside a generated Postman file. I cannot see the STUK box. DevOps must run `netstat -ano | findstr ":5220 :6220"` there, and the same for 5120/6120 on live. Card line 23 is still open.

## 4. Conflicts between standards and the prompt

- **C1.** `architecture-decisions.md` §11, lines 489–490: "`company_id` — scope queries to company", "`branch_id` — scope queries to branch". The prompt says `company_code` and `branch_code`. So do the code (`RequestContextValidator.cs:44–48`) and the shared contract (`nova-common.yaml:96`: "Company code — NOT a company id. There is no `company_id` field"). I follow the prompt. §11 looks out of date.
- **C2.** Contract standard §4.1, lines 137–138: "There is exactly one `get:` in a Nova spec — `/health`". The same in §10, line 297. The prompt (item 3) says "`GET /health` and `GET /health/db`. These are the only GET routes". See Q24.
- **C3.** `architecture-decisions.md` §16, line 591: "Config: `appsettings.json` → `Jwt` section (`Issuer`, `Audience`, `SecretKey` encrypted)". The .NET services in fact load public keys from `Jwt:SigningKeys` in their own settings (`RsaSigningKeyProvider.cs:13, 28`). The prompt says "Do not put a public key in this service's settings … Never hold the HS256 secret". I follow the prompt. No question; I'm recording it.
- **C4.** `cipher.cs:15` defaults to `DB_ENCRYPTION_KEY`. The prompt says `ENCRYPTION_KEY`, which matches `NOVA\src\shared\Nova.Shared\Security\CipherService.cs:11` and `architecture-decisions.md:569`. The prompt already settles this; recorded only.
- **C5.** The required RequestContext fields: `nova-common.yaml:79–86` against `RequestContextValidator.cs:34–36` and `architecture-decisions.md:493`. See Q12.
- **C6.** The prompt's own items: the login has rights on `pulseiq_agents_` tables only, and the journal is named `migration_journal_pulseiq_agents`. See Q17.
- **C7.** `delivery-methodology.md:83`: "Incomplete or untested behaviour sits behind a toggle that defaults off". The card says "Toggle: none needed" (`M1-S0.md:6`). The card is more specific, so I follow it. Recorded only.

## 5. Estimate

**6 man-days**, against the card's 5:
- 3.5 days build plus review (tasks 2–8);
- 1.5 days three-database work, including the MSSQL handover and post-check;
- 1 day test and fix.

What drives it:
- the Windows-service host (§3.1), which is new for DevOps;
- testing MSSQL without an instance (Q19);
- the connection-string format (Q15).

If Q15, Q19 and Q25 are answered by Mon 7 Dec, Tue 8 Dec still holds for build and self-verify. DevOps' card run may slip by a day.

## 6. Python version and libraries

**Python 3.14.** I propose it for two reasons, both from memory and not yet checked against python.org: its support should last until about October 2030, which fits the five-year horizon, and its standard library should have `uuid.uuid7()`, which would remove a dependency.

Two things are not yet verified:
- this machine has only 3.12.6, and its `uv` (0.6.14) offers 3.14 only as a pre-release. Before locking I will upgrade `uv`, install 3.14, and confirm `uuid.uuid7()` exists;
- every package below must have a Windows wheel for 3.14.

If either check fails, I fall back to **3.13** plus a small uuid v7 function (RFC 9562) with its own tests, and tell you.

Versions below are the latest on PyPI today (I read them from `pypi.org/pypi/<name>/json` this session). Exact pins with hashes go into `uv.lock` at task 2, and I will report them then.

| Library | Latest today | Why this sprint needs it |
|---|---|---|
| `fastapi` | 0.165.1 | The service (item 1) |
| `uvicorn` | 0.55.0 | Runs FastAPI in one process |
| `pydantic` | 2.14.4 | Models at every boundary (coding standards). Already needed by FastAPI |
| `pydantic-ai-slim[anthropic]` | 2.78.0 | Required by item 9. The slim package with only the provider extra this sprint uses; other providers are added as extras later, inside the gateway only |
| `pyjwt[crypto]` | 2.15.1 | RS256 checking with a fixed algorithm list. I fetch and cache the JWKS myself (item 4 asks for specific refetch rules) rather than use its built-in client |
| `httpx` | 0.29.0 | Async JWKS fetch. Already needed by PydanticAI. Its `MockTransport` lets unit tests run with no network |
| `cryptography` | 51.0.1 | Required by item 8 (AES-256-CBC, PKCS7). Also needed by `pyjwt[crypto]` |
| `pyodbc` | 5.5.0 | MSSQL (Q16) |
| `psycopg[binary]` | 3.3.9 | Postgres |
| `pymysql` | 1.2.4 | MariaDB. Pure Python, so no C client library on the server |
| `opentelemetry-sdk`, `opentelemetry-exporter-otlp-proto-http` | 1.45.3 | Item 11. I instrument the request and the model call by hand, in one middleware and in the gateway, rather than adding the instrumentation packages |
| `pywin32` (Windows only) | to pin | Only if you pick option (a) in §3.1 |

Not added:
- `pydantic-settings`: configuration is one JSON file plus environment variables, read by a small loader into a Pydantic model;
- `structlog`: the standard `logging` module with `RotatingFileHandler` and a JSON formatter;
- SQLAlchemy: plain parameterised SQL, one module per dialect.

Development only:

| Tool | Latest today | Use |
|---|---|---|
| `ruff` | 0.17.6 | Format and lint |
| `mypy` (strict) | 2.4.1 | Strict type check |
| `pytest` | 9.2.0 | Tests |

Spectral runs through `npx @stoplight/spectral-cli`, as the standard says (§6.3). Node 22.15 is on this machine.

## 7. Retention purge trigger: no new scheduled process, no polling

The proposal:

1. **At service start-up**, after the database check passes, purge once on a background thread. Start-up is not delayed.
2. **After a run row is written:** if this process has not purged in the last 24 hours, start one purge on a background thread, off the request path. The service is used every working day, so in practice this runs about once a day. It never runs on an idle service, and an idle service adds no rows. The "last purged" time is held in the application's state object, not at module level.
3. **`pulseiq-agents purge`** for DevOps to run by hand, for example after changing the retention period.

How the purge runs:
- It deletes `WHERE created_on < now − Retention:RunDays` in batches of `Retention:PurgeBatchSize` (default 1000), one short transaction per batch, until a batch deletes nothing. Small batches keep MSSQL clear of lock escalation, and keep the transaction log small on SQL Express.
- An index on `created_on` makes this cheap; the daily cost total uses the same index.
- Two purges running at once (the service and the command-line job) are harmless, because deleting old rows gives the same result however often it runs.
- `RunDays <= 0` means no purge, logged as a warning. That follows the WhatsApp and Teams purges (`worker-processes.md:369, 647`).

There is no timer and no loop that wakes up to check. It is the same pattern as Nova.PulseIQ.Api's `RetentionPurgeJob`, a fire-and-forget runner (`NOVA\src\services\Nova.PulseIQ.Api\Workers\RetentionPurgeJob.cs:12–30`). The difference is that a write starts it instead of an admin endpoint. See Q27 on listing it.

## 8. What I cannot test on this machine

| Item | Status here | Plan |
|---|---|---|
| **MSSQL** | No instance, no Docker | The DBA applies the script on STUK staging, then the database tests run there (Q19). Until then: "not run" |
| **Postgres** | No instance | Needs the test tenant (card line 28, still open): host, database, admin login and service login |
| **MariaDB** | No instance | Same as Postgres |
| **The model** | No key on this machine | Unit tests use PydanticAI's test model, with no network. A real call needs a key; until one arrives, card checks 8, 13 and 14 are "not run" by me |
| **Windows service** (checks 1–3), port, TLS, outbound HTTPS to the provider | No access to the STUK box | Scripts written and run here only as far as Windows 11 allows (install, start, stop, kill-and-restart on this machine, if I get admin rights). Proof on the box is DevOps' |
| **Linux** | No Linux machine | The test suite has no Windows-only paths outside `install\windows\`. A Linux run is "not run" unless one is provided |
| **Cipher parity** | No `dotnet` here | Needs the sample from Q28 |
| **A real STUK token** | None here | Unit tests sign tokens with a throwaway RS256 key and serve a fake JWKS. A real token is DevOps' check (card line 24) |

Stopping here until the expert replies "go".
