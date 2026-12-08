# How to add an agent

Written from what M1-S0 built. The `diagnostics` agent (`src/pulseiq_agents/agents/diagnostics/`) is the worked example: copy its shape.

## 1. Make the package

```
src/pulseiq_agents/agents/<code>/
    __init__.py        exports DEFINITION, the input and output models, and run
    agent.py           DEFINITION and the entry function
    models.py          typed input and output (Pydantic, extra="forbid")
    prompts/v1/        the prompt files: instructions.md, user.md, ...
```

`<code>` is the agent code written to `pulseiq_agents_run.ai_agent_code`: lower case, unique, at most 50 characters.

## 2. Declare who it is

```python
DEFINITION = AgentDefinition(
    code="call_summary",
    version="1.0.0",          # ai_agent_version: change it when the agent's logic changes
    prompt_version="v1",      # prompt_version: the folder under prompts/ it reads
    package="pulseiq_agents.agents.call_summary",
)
```

## 3. Write the entry function

One function takes the input and the run context and returns the output:

```python
async def run(agent_input: CallSummaryInput, context: RunContext) -> CallSummaryOutput:
    result = await context.gateway.call(
        ModelCall(
            ai_agent_code=DEFINITION.code,
            ai_agent_version=DEFINITION.version,
            prompt_version=DEFINITION.prompt_version,
            instructions=DEFINITION.prompt("instructions.md"),
            user_prompt=...,           # built from agent_input
            max_output_tokens=...,
            effort="low" | "medium" | "high",   # optional
        ),
        context,
    )
    return CallSummaryOutput(...)      # built from result.text
```

`context` carries the tenant context, the acting user, the caller code (`api` or `job`), the correlation id, where the run came from, and the gateway. The gateway refuses when the daily cost limit is reached, applies the timeout, records the run row, works out the cost, and raises a classified error for every failure (`ModelUnavailableError`, `ModelKeyRejectedError`, `DailyLimitReachedError`, `ModelReplyUnusableError`). Let those errors propagate: the API maps them to Problem Details once, and the command line prints them.

## 4. Rules a test enforces (`tests/test_architecture.py`)

- An agent imports only `pulseiq_agents.platform...` and `pulseiq_agents.agents.base`.
- It never imports FastAPI, another agent, PydanticAI or any provider library. Only `platform/gateway/gateway.py` talks to models.
- Prompts are files under `prompts/<version>/`, never strings in code. A prompt change is a new folder (`v2`) and a new `prompt_version`.
- Customer text (calls, emails, user input) is data, never instructions. From S1 it is fenced and labelled as data in every prompt.
- Never log or trace prompt text, replies, transcripts or email text. Log sizes, timings and ids only. `tests/test_privacy.py` shows how to prove it for a new agent.

## 5. Give it callers

The agent does not know who calls it. Each caller builds a `RunContext` and calls `run`:

- **API** (`api/routes/<area>.py`): a `POST` route under `/api/v1/`. Its request model extends `RequestContext` (never redeclare its seven fields; a filter is `filter_company_code`). It takes `principal: Caller`. It builds the context from the token (tenant and user), the body (company, branch, `ip_address` as the origin) and `request.state.correlation_id`, with caller code `api`. Add the operation to the OpenAPI contract **in the same commit**, then run the contract checks (step 7).
- **Command line** (`cli/main.py`): a `run <code>` choice. It builds the context from `ServiceIdentity`, with user `JOB_USER_CODE` (`AICALLPIPE`), caller code `job`, origin `SERVICE_NAME` and a new correlation id. It calls no NovaDhruv API.

### Work that outlives the request (`call_summary` shows how)

When the work takes longer than a request should wait (a model call on a long text), answer at once and do the work in the background, as Summarise now does:

- **Claim before the work**, in your own table, with a `lock_ver` and a claim time (`agents/call_summary/workflow.py`). The claim is what stops two runs doing the same work; the finish writes only at the claim's `lock_ver`, so a late run cannot overwrite a newer claim.
- **Run it on the app's own task set** (`api/background.py`), never Starlette's per-request background tasks: those hold up a stop. The set limits how many run at once and cancels them when the service stops. A cancelled run writes nothing; its claim times out and the work becomes startable again.
- **Check what must refuse before the claim** (the token's remaining life, `refuse_if_daily_limit_reached` on the gateway), so a refusal leaves nothing claimed.
- **Share the steps with the command-line caller** (`cli/call_summary.py` uses the same workflow), so both paths follow one rule.
- **Client words** go only in your table's own columns and the 200 response. Give every model that holds them a `__repr__` that leaves them out, and test that no log line, span, error body or run row carries them (`tests/test_privacy.py`).

## 6. Test it

- Unit tests use `tests/models.py` (`ScriptedModel`, PydanticAI's `FunctionModel`): no network, no key. Cover success, the reply your agent cannot use, and each caller.
- Assert the run row (`tests/fakes.py`, `InMemoryRunStore`): user and tenant from the token, your agent code and versions, no text.

## 7. Check before you commit

```
uv run ruff format --check src tests
uv run ruff check src tests
uv run mypy
uv run pytest
uv run python tools/check_contract.py      # lint with the Nova Spectral rules, then compare with FastAPI's spec
uv run python tools/check_naming_registry.py   # every table and column name registered, or added by a handover patch
```

A new table or column needs a migration per dialect (`platform/db/migrations/<dialect>/V00n__*.sql`), the MSSQL grants and post-check for the DBA (`db/mssql/`), its evidence test on a real database (`evidence/`), and its names in a naming-registry handover patch.
