-- ============================================================
-- pulseiq-agents - V001
-- Postgres dialect. Schema: nova_pulseiq (already created by Nova.PulseIQ.Api V001; not touched).
-- Applied by `pulseiq-agents migrate` with the admin connection string.
-- The migration journal (nova_pulseiq.migration_journal_pulseiq_agents) is created by that command.
-- pulseiq_agents_run: one row per model call. Never holds prompt text or a model reply.
-- ============================================================

CREATE TABLE IF NOT EXISTS nova_pulseiq.pulseiq_agents_run
(
    id                        uuid           NOT NULL,
    tenant_id                 varchar(10)    NOT NULL,
    company_code              varchar(10)    NOT NULL,
    branch_code               varchar(10)    NOT NULL,
    ai_agent_code             varchar(50)    NOT NULL,
    ai_agent_version          varchar(20)    NOT NULL,
    prompt_version            varchar(20)    NOT NULL,
    model_name                varchar(100)   NOT NULL,
    caller_code               varchar(10)    NOT NULL,
    status_code               varchar(20)    NOT NULL,
    failure_class_code        varchar(20)        NULL,
    input_token_count         int            NOT NULL,
    output_token_count        int            NOT NULL,
    model_cost_amount         numeric(18,6)  NOT NULL,
    model_cost_currency_code  varchar(3)     NOT NULL,
    duration_ms               int            NOT NULL,
    correlation_id            varchar(100)   NOT NULL,
    lock_ver                  int            NOT NULL DEFAULT 0,
    frz_ind                   boolean        NOT NULL DEFAULT false,
    created_by                varchar(10)    NOT NULL,
    created_on                timestamptz    NOT NULL,
    updated_by                varchar(10)    NOT NULL,
    updated_on                timestamptz    NOT NULL,
    updated_at                varchar(50)    NOT NULL,
    CONSTRAINT pk_pulseiq_agents_run PRIMARY KEY (id)
);

-- The daily cost total and the retention purge both select by created_on.
CREATE INDEX IF NOT EXISTS ix_pulseiq_agents_run_01 ON nova_pulseiq.pulseiq_agents_run (created_on);
