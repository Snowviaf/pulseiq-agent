-- ============================================================
-- pulseiq-agents - V002
-- MSSQL dialect. Database: nova_pulseiq (V001 must have been run first).
--
-- FOR THE DBA ONLY. No script, agent, service or deploy step applies this on MSSQL.
-- Run it once on the target server, then grants-V002.sql and post-check-V002.sql
-- (db/mssql in the pulseiq-agents repository).
--
-- What it does:
--   1. creates nova_pulseiq.dbo.pulseiq_agents_summary (if missing) and its indexes;
--   2. writes this script's row in the journal (if missing).
-- The service reads the journal at start-up and refuses to start without step 2's row.
-- Safe to run twice: every step checks first.
--
-- pulseiq_agents_summary: one row per transcript claimed for a call summary (M1-S1, Agent 1).
-- Unique on (tenant_id, transcript_id) only (ruling X63): company_code and branch_code are the
-- claimer's, stored but never part of the key or a lookup.
-- summary_json and headline hold the client's words: the only place this service stores any.
-- No transcript text, name or phone number is stored. Every text column is nvarchar.
-- Timestamps are datetime2 holding UTC.
-- ============================================================

SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF OBJECT_ID(N'nova_pulseiq.dbo.pulseiq_agents_summary', N'U') IS NULL
BEGIN
    CREATE TABLE nova_pulseiq.dbo.pulseiq_agents_summary
    (
        id                    uniqueidentifier  NOT NULL,
        tenant_id             nvarchar(10)      NOT NULL,
        company_code          nvarchar(10)      NOT NULL,
        branch_code           nvarchar(10)      NOT NULL,
        transcript_id         uniqueidentifier  NOT NULL,
        status_code           nvarchar(20)      NOT NULL,
        claimed_on            datetime2         NOT NULL,
        caller_code           nvarchar(10)      NOT NULL,
        attempt_count         int               NOT NULL,
        summary_json          nvarchar(max)         NULL,
        headline              nvarchar(200)         NULL,
        warning_count         int               NOT NULL DEFAULT 0,
        content_hash          nvarchar(64)          NULL,
        failure_class_code    nvarchar(30)          NULL,
        failure_message_code  nvarchar(50)          NULL,
        ai_agent_version      nvarchar(20)          NULL,
        prompt_version        nvarchar(20)          NULL,
        model_name            nvarchar(100)         NULL,
        summarised_on         datetime2             NULL,
        run_id                uniqueidentifier      NULL,
        lock_ver              int               NOT NULL DEFAULT 0,
        frz_ind               bit               NOT NULL DEFAULT 0,
        created_by            nvarchar(10)      NOT NULL,
        created_on            datetime2         NOT NULL,
        updated_by            nvarchar(10)      NOT NULL,
        updated_on            datetime2         NOT NULL,
        updated_at            nvarchar(50)      NOT NULL,
        CONSTRAINT pk_pulseiq_agents_summary PRIMARY KEY (id),
        CONSTRAINT uq_pulseiq_agents_summary_01 UNIQUE (tenant_id, transcript_id)
    );
END;

-- The retention purge (Retention:SummaryDays) selects by updated_on.
IF NOT EXISTS (SELECT 1 FROM nova_pulseiq.sys.indexes
               WHERE name = N'ix_pulseiq_agents_summary_01'
                 AND object_id = OBJECT_ID(N'nova_pulseiq.dbo.pulseiq_agents_summary'))
BEGIN
    CREATE INDEX ix_pulseiq_agents_summary_01 ON nova_pulseiq.dbo.pulseiq_agents_summary (updated_on);
END;

IF NOT EXISTS (SELECT 1 FROM nova_pulseiq.dbo.migration_journal_pulseiq_agents
               WHERE [ScriptName] = N'pulseiq_agents.migrations.mssql.V002__create_pulseiq_agents_summary.sql')
BEGIN
    INSERT INTO nova_pulseiq.dbo.migration_journal_pulseiq_agents ([ScriptName], [Applied])
    VALUES (N'pulseiq_agents.migrations.mssql.V002__create_pulseiq_agents_summary.sql', GETUTCDATE());
END;

COMMIT TRANSACTION;
