# pulseiq-agents: install guide for DevOps

One Python process. It listens on its own port, like the .NET services, with nothing in front of it. Port number **20**: HTTP **6220** on a staging box, **6120** on live, **5120** locally.

> **Not in this version: the Windows service install and HTTPS.** Which host runs the process as a Windows service is still to be decided by the expert (Stage 0 reply, section 3.1), and so is TLS (3.2). Until then the service runs from a console (step 4). This page gets the Windows service steps when the expert decides.

## 1. Prerequisites (once per server)

| What | Why | Check |
|---|---|---|
| `uv` (Astral) | Installs Python 3.14 and the exact locked packages | `uv --version` |
| Python 3.14 | The service's runtime | `uv python install 3.14` |
| Microsoft ODBC Driver 18 for SQL Server (MSSQL installations only) | The MSSQL database driver | `Get-OdbcDriver -Name "ODBC Driver 18 for SQL Server"` |
| Outbound HTTPS to the model provider (`api.anthropic.com:443`) | Model calls | Card Ready item |
| `ENCRYPTION_KEY`, machine-wide | Decrypts the encrypted settings; the same key the .NET services use | `setx ENCRYPTION_KEY "<key>" /M` (never in a file) |
| The DBA's script and grants (MSSQL) | The service refuses to start without its tables | `db/mssql/README.md` |

## 2. Install

```powershell
# Copy the pulseiq-agents folder (this repository, at the released commit) to the server, e.g.
cd C:\nova\pulseiq-agents
uv sync --frozen --no-dev          # exact versions from uv.lock, checked against its hashes
copy appsettings.template.json appsettings.json
```

## 3. Settings

Every setting is in `appsettings.json` beside the service (start from `appsettings.template.json`, which explains each section). An environment variable `Section__Key` beats the file, e.g. `CommonUxService__BaseUrl=http://localhost:6202`. Keys ignore case. An unknown key stops the service, so typing mistakes cannot go unnoticed.

| Setting | Where it comes from |
|---|---|
| `Jwt:Issuer`, `Jwt:Audience` | The installation's Nova.CommonUX.Api settings (its `Jwt` section). Required. |
| `CommonUxService:BaseUrl` | Loopback HTTP to CommonUX: `http://localhost:6202` (staging), `http://localhost:6102` (live). |
| `Cors:AllowedOrigins`, `Cors:AllowedOriginSuffixes` | The canonical Nova origin list (from the API team). |
| `Database:DbType` | `MsSql`, `Postgres` or `MariaDb`. |
| `Database:ConnectionString` | **Encrypted.** Login `pulseiq_agents`, database `nova_pulseiq`, in the driver's own format: **MSSQL**: `Driver={ODBC Driver 18 for SQL Server};Server=<host>;Database=nova_pulseiq;Uid=pulseiq_agents;Pwd=<password>;Encrypt=yes;TrustServerCertificate=yes` · **Postgres**: `host=<host> port=5432 dbname=<db> user=pulseiq_agents password=<password>` · **MariaDB**: JSON, `{"host": "<host>", "port": 3306, "user": "pulseiq_agents", "password": "<password>", "database": "nova_pulseiq"}`. Not the .NET format. |
| `Model:ApiKey` | **Encrypted.** The installation's model key. |
| `Model:DailyCostLimit` | US dollars per tenant day. `0` refuses every model call. |
| `Model:Prices` | US dollars per million tokens, for the configured `Model:Name`. |
| `ServiceIdentity:*` | Tenant, company and branch that scheduled programs run under. |
| `Retention:RunDays` | Days of run rows kept (default 400). |
| `Logging:Directory` | Where the rotating log files go (`pulseiq-agents.log`). |
| `OpenTelemetry:OtlpEndpoint` | Empty = off. An OTLP **HTTP** endpoint (usually port 4318), not the gRPC 4317 the .NET services use. |
| `Server:HttpPort` | `6220` staging, `6120` live. |

**Encrypt a secret** with the same tool and key as the .NET services, then paste the output into the setting:

```powershell
$env:ENCRYPTION_KEY = "<key>"; dotnet run --project src/tools/Nova.Cipher/Nova.Cipher.csproj -- encrypt "<plain text>"
```

The service decrypts every secret when it starts and refuses to start if any fails. It also opens the database connection at start-up, because a wrong key can decrypt to garbage instead of failing.

**Postgres and MariaDB only:** create the tables with `pulseiq-agents migrate`. Give it the admin connection string, encrypted, for that command only: `$env:PULSEIQ_AGENTS_ADMIN_CONNECTION_STRING = "<encrypted>"; uv run pulseiq-agents migrate`. Then run `db/postgres/grants-V001.sql` or `db/mariadb/grants-V001.sql`. The command refuses to run on MSSQL.

## 4. Run and check it works

```powershell
uv run pulseiq-agents serve                  # the API; Ctrl+C stops it
curl http://localhost:6220/health            # {"status":"Healthy"}
curl http://localhost:6220/health/db         # "database":"nova_pulseiq", "reachable":true
uv run pulseiq-agents run diagnostics        # one model call as a scheduled program: prints model, time, tokens, cost
```

If it will not start, it prints why and exits with code 2 (configuration, secrets or database). Code 1 means the work failed (for example, the model key was rejected). The log file has the detail, under the correlation id.

## 5. Roll back

1. Stop the process.
2. Put the previous release's folder back, or `git checkout <previous tag>` and run `uv sync --frozen --no-dev`.
3. Start it again.

The database is unchanged by a rollback. V001 only adds this service's own two tables, which nothing else reads. To remove the service entirely, the DBA drops `nova_pulseiq.dbo.pulseiq_agents_run` and `nova_pulseiq.dbo.migration_journal_pulseiq_agents`, and nothing else.

## 6. Evidence run on the box (MSSQL database tests; DevOps only)

Proves the MSSQL script, the grants and the queries on the real server. Run by DevOps on the STUK staging box, after the DBA has run the script and the grants (`db/mssql/README.md`). The output goes back to RJ. It needs no `appsettings.json` and no `ENCRYPTION_KEY`.

**What it touches:** only rows with `ai_agent_code = 'zz_db_test'`: six rows dated 1 to 3 January 2001, with small costs, used to prove the daily cost total. Being dated 2001, they can never count towards a real day. It deletes them at the start and at the end, and every statement that deletes carries that tag in its `WHERE`. It connects as `pulseiq_agents` and refuses to run as any other login.

**Run it with the `pulseiq-agents` service stopped, or before the service is first started**, and with no `pulseiq-agents run` or `pulseiq-agents purge` command running. A real run row written between the test's two cost totals would fail the test wrongly, and so would the service's own retention purge, which deletes the 2001 rows.

```powershell
cd C:\nova\pulseiq-agents
uv sync --frozen                                   # includes pytest (the development group)
# Set for this PowerShell session only, never with setx. Plain text, not encrypted; Uid must be pulseiq_agents.
$env:PULSEIQ_TEST_MSSQL = 'Driver={ODBC Driver 18 for SQL Server};Server=<host>;Database=nova_pulseiq;Uid=pulseiq_agents;Pwd=<password>;Encrypt=yes;TrustServerCertificate=yes'
uv run pytest evidence --items mssql
Remove-Item Env:PULSEIQ_TEST_MSSQL
```

**A pass looks like this** (the last lines):

```
================================ evidence items ================================
postgres  not requested
mariadb   not requested
mssql     passed (2 tests; cost sum and boundaries proved on a real database)
cipher    not requested
2 passed, 5 deselected
```

Anything else is a fail: send the whole output. `MISSING: PULSEIQ_TEST_MSSQL` means the variable is not set in this session.

**Confirm no test rows are left** (the DBA, afterwards; expect 0):

```sql
SELECT COUNT(*) AS test_rows_left
FROM nova_pulseiq.dbo.pulseiq_agents_run
WHERE ai_agent_code = N'zz_db_test';
```
