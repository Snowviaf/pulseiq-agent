-- ============================================================
-- pulseiq-agents - V002
-- Postgres dialect. Schema: nova_pulseiq. Applied by `pulseiq-agents migrate` after V001.
-- pulseiq_agents_summary: one row per transcript claimed for a call summary (M1-S1, Agent 1).
-- Unique on (tenant_id, transcript_id) only (ruling X63). summary_json and headline hold the
-- client's words: the only place this service stores any. summary_json is text, not jsonb, so
-- it reads back exactly as written and the DBA can read it as it is.
-- ============================================================

CREATE TABLE IF NOT EXISTS nova_pulseiq.pulseiq_agents_summary
(
    id                    uuid           NOT NULL,
    tenant_id             varchar(10)    NOT NULL,
    company_code          varchar(10)    NOT NULL,
    branch_code           varchar(10)    NOT NULL,
    transcript_id         uuid           NOT NULL,
    status_code           varchar(20)    NOT NULL,
    claimed_on            timestamptz    NOT NULL,
    caller_code           varchar(10)    NOT NULL,
    attempt_count         int            NOT NULL,
    summary_json          text               NULL,
    headline              varchar(200)       NULL,
    warning_count         int            NOT NULL DEFAULT 0,
    content_hash          varchar(64)        NULL,
    failure_class_code    varchar(30)        NULL,
    failure_message_code  varchar(50)        NULL,
    ai_agent_version      varchar(20)        NULL,
    prompt_version        varchar(20)        NULL,
    model_name            varchar(100)       NULL,
    summarised_on         timestamptz        NULL,
    run_id                uuid               NULL,
    lock_ver              int            NOT NULL DEFAULT 0,
    frz_ind               boolean        NOT NULL DEFAULT false,
    created_by            varchar(10)    NOT NULL,
    created_on            timestamptz    NOT NULL,
    updated_by            varchar(10)    NOT NULL,
    updated_on            timestamptz    NOT NULL,
    updated_at            varchar(50)    NOT NULL,
    CONSTRAINT pk_pulseiq_agents_summary PRIMARY KEY (id),
    CONSTRAINT uq_pulseiq_agents_summary_01 UNIQUE (tenant_id, transcript_id)
);

-- The retention purge (Retention:SummaryDays) selects by updated_on.
CREATE INDEX IF NOT EXISTS ix_pulseiq_agents_summary_01 ON nova_pulseiq.pulseiq_agents_summary (updated_on);
