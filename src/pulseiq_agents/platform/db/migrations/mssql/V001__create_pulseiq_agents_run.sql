-- ============================================================
-- pulseiq-agents - V001
-- MSSQL dialect. Database: nova_pulseiq (must already exist; created for Nova.PulseIQ.Api).
--
-- FOR THE DBA ONLY. No script, agent, service or deploy step applies this on MSSQL.
-- Run it once on the target server, then run the post-check
-- (db/mssql/post-check-V001.sql in the pulseiq-agents repository).
--
-- What it does:
--   1. creates nova_pulseiq.dbo.migration_journal_pulseiq_agents (if missing);
--   2. creates nova_pulseiq.dbo.pulseiq_agents_run (if missing) and its index;
--   3. writes this script's row in the journal (if missing).
-- The service reads the journal at start-up and refuses to start without step 3's row.
-- Safe to run twice: every step checks first.
--
-- pulseiq_agents_run: one row per model call. Never holds prompt text or a model reply.
-- Every text column is nvarchar. Timestamps are datetime2 holding UTC.
-- ============================================================

SET XACT_ABORT ON;
BEGIN TRANSACTION;

IF OBJECT_ID(N'nova_pulseiq.dbo.migration_journal_pulseiq_agents', N'U') IS NULL
BEGIN
    CREATE TABLE nova_pulseiq.dbo.migration_journal_pulseiq_agents
    (
        [Id]          int            IDENTITY(1,1) NOT NULL
            CONSTRAINT pk_migration_journal_pulseiq_agents PRIMARY KEY,
        [ScriptName]  nvarchar(255)  NOT NULL,
        [Applied]     datetime       NOT NULL
    );
END;

IF OBJECT_ID(N'nova_pulseiq.dbo.pulseiq_agents_run', N'U') IS NULL
BEGIN
    CREATE TABLE nova_pulseiq.dbo.pulseiq_agents_run
    (
        id                        uniqueidentifier  NOT NULL,
        tenant_id                 nvarchar(10)      NOT NULL,
        company_code              nvarchar(10)      NOT NULL,
        branch_code               nvarchar(10)      NOT NULL,
        ai_agent_code             nvarchar(50)      NOT NULL,
        ai_agent_version          nvarchar(20)      NOT NULL,
        prompt_version            nvarchar(20)      NOT NULL,
        model_name                nvarchar(100)     NOT NULL,
        caller_code               nvarchar(10)      NOT NULL,
        status_code               nvarchar(20)      NOT NULL,
        failure_class_code        nvarchar(20)          NULL,
        input_token_count         int               NOT NULL,
        output_token_count        int               NOT NULL,
        model_cost_amount         decimal(18,6)     NOT NULL,
        model_cost_currency_code  nvarchar(3)       NOT NULL,
        duration_ms               int               NOT NULL,
        correlation_id            nvarchar(100)     NOT NULL,
        lock_ver                  int               NOT NULL DEFAULT 0,
        frz_ind                   bit               NOT NULL DEFAULT 0,
        created_by                nvarchar(10)      NOT NULL,
        created_on                datetime2         NOT NULL,
        updated_by                nvarchar(10)      NOT NULL,
        updated_on                datetime2         NOT NULL,
        updated_at                nvarchar(50)      NOT NULL,
        CONSTRAINT pk_pulseiq_agents_run PRIMARY KEY (id)
    );
END;

IF NOT EXISTS (SELECT 1 FROM nova_pulseiq.sys.indexes
               WHERE name = N'ix_pulseiq_agents_run_01'
                 AND object_id = OBJECT_ID(N'nova_pulseiq.dbo.pulseiq_agents_run'))
BEGIN
    CREATE INDEX ix_pulseiq_agents_run_01 ON nova_pulseiq.dbo.pulseiq_agents_run (created_on);
END;

IF NOT EXISTS (SELECT 1 FROM nova_pulseiq.dbo.migration_journal_pulseiq_agents
               WHERE [ScriptName] = N'pulseiq_agents.migrations.mssql.V001__create_pulseiq_agents_run.sql')
BEGIN
    INSERT INTO nova_pulseiq.dbo.migration_journal_pulseiq_agents ([ScriptName], [Applied])
    VALUES (N'pulseiq_agents.migrations.mssql.V001__create_pulseiq_agents_run.sql', GETUTCDATE());
END;

COMMIT TRANSACTION;
