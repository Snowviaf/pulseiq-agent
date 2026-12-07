# pulseiq-agents: install guide for DevOps

One Python process. It listens on its own port, like the .NET services, with nothing in front of it. Port number **20**: HTTP **6220** on a staging box, **6120** on live, **5120** locally.

It runs as the Windows service `pulseiq-agents` (section 4.2), hosted by pywin32.

> **Not in this version: HTTPS.** TLS waits for the certificate source (Stage 0 reply, section 3.2).

## 1. Prerequisites (once per server)

| What | Why | Check |
|---|---|---|
| `uv` (Astral) | Installs Python 3.14 and the exact locked packages | `uv --version` |
| Python 3.14, in a machine folder | The service's runtime. Not under a user's profile: the service runs as LocalSystem and must not depend on one person's account | `$env:UV_PYTHON_INSTALL_DIR = "C:\nova\python"; uv python install 3.14` |
| Microsoft ODBC Driver 18 for SQL Server (MSSQL installations only) | The MSSQL database driver | `Get-OdbcDriver -Name "ODBC Driver 18 for SQL Server"` |
| Outbound HTTPS to the model provider (`api.anthropic.com:443`) | Model calls | Card Ready item |
| `ENCRYPTION_KEY`, machine-wide | Decrypts the encrypted settings; the same key the .NET services use | `setx ENCRYPTION_KEY "<key>" /M` (never in a file) |
| The DBA's script and grants (MSSQL) | The service refuses to start without its tables | `db/mssql/README.md` |

## 2. Install

```powershell
# Copy the pulseiq-agents folder (this repository, at the released commit) to the server, e.g.
cd C:\nova\pulseiq-agents
$env:UV_PYTHON_INSTALL_DIR = "C:\nova\python"   # the Python from section 1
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
| `ServiceIdentity:TenantId` | Also the one tenant this installation serves: a sign-in token for any other tenant is refused (403). Must be the tenant id exactly as CommonUX puts it in tokens (case counts). |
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

### 4.1 From a console (first check, and troubleshooting)

Stop the Windows service first if it is installed (`Stop-Service pulseiq-agents`): both use the same port.

```powershell
uv run pulseiq-agents serve                  # the API; Ctrl+C stops it
curl http://localhost:6220/health            # {"status":"Healthy"}
curl http://localhost:6220/health/db         # "database":"nova_pulseiq", "reachable":true
uv run pulseiq-agents run diagnostics        # one model call as a scheduled program: prints model, time, tokens, cost
```

If it will not start, it prints why and exits with code 2 (configuration, secrets or database). Code 1 means the work failed (for example, the model key was rejected). The log file has the detail, under the correlation id.

### 4.2 As a Windows service

From an **elevated** PowerShell, in the service's folder, after sections 1 to 3 and a good start from the console (4.1):

```powershell
cd C:\nova\pulseiq-agents
.\install\windows\install-service.ps1      # registers pulseiq-agents; does not start it
Start-Service pulseiq-agents
.\install\windows\check-service.ps1        # card check 1: present, Running, StartMode Auto; /health answers
```

What the install sets up (`install/windows/pulseiq_agents_service.py`):

| | |
|---|---|
| Name | `pulseiq-agents` (display name "Nova PulseIQ Agents") |
| Program | pywin32's `pythonservice.exe`, in `.venv\`, with Python's DLLs copied beside it. No PATH change. |
| Account | LocalSystem, as the .NET services are registered |
| Start type | Automatic |
| Recovery | Restart 10 seconds after every failure, however many there were that day. Also when it stops with an error. |
| Settings, logs | `appsettings.json` in the service's folder; a relative `Logging:Directory` starts there too |
| `ENCRYPTION_KEY` | The machine-wide variable from section 1, as the .NET services use it. Never put it in the service's own settings. |
| Output | Not captured. The service's own log files are the record. |

**Stopping** (`Stop-Service pulseiq-agents`, or Windows shutting down) stops the API cleanly: it stops taking new requests, lets the ones in flight finish (at most 10 seconds), then closes its connections and sends its last traces. If the API ends any other way, or cannot start, it records the error type and place (never the message) in its log and in the Windows Application event log, and the process ends; Windows then starts it again. If a setting is wrong it keeps failing, every 10 seconds, and each failure is logged: `Stop-Service pulseiq-agents`, fix the setting, then `Start-Service pulseiq-agents`.

**After a server restart** the service may fail a few times until the database is up, then starts by itself (Windows retries every 10 seconds).

**If the database login's password is wrong**, the service retries every 10 seconds, and a login with a lockout policy may be locked. Stop the service before fixing the setting.

**Card checks 1 to 3**, on the box, elevated; send the whole output back:

| Check | Command |
|---|---|
| 1. Present, running, automatic | `.\install\windows\check-service.ps1 -Port 6220` |
| 2. Running again after a server restart | Restart the server, then `.\install\windows\check-service.ps1 -Port 6220` |
| 3. Answering again within a minute after its process is ended | `.\install\windows\check-service.ps1 -Port 6220 -EndProcess` (ends it as Task Manager does, then times until `GET /health` answers 200 again; the state "Running" alone does not count, because Windows shows it before the API has started) |

**Upgrade:** `Stop-Service pulseiq-agents`, update the folder, `uv sync --frozen --no-dev`, then `.\install\windows\remove-service.ps1` and `.\install\windows\install-service.ps1` (this copies the new Python DLLs), then `Start-Service pulseiq-agents`.

**Remove:** `.\install\windows\remove-service.ps1` stops it, then removes the registration. The folder, settings and logs stay.

## 5. Roll back

1. `Stop-Service pulseiq-agents`.
2. Put the previous release's folder back, or `git checkout <previous tag>` and run `uv sync --frozen --no-dev`.
3. Run `.\install\windows\remove-service.ps1`, then the previous release's `.\install\windows\install-service.ps1`, then `Start-Service pulseiq-agents`.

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
