-- ============================================================
-- pulseiq-agents - post-check for V001 (MSSQL). Read-only: changes nothing.
-- Run after the DBA has run
--   src/pulseiq_agents/platform/db/migrations/mssql/V001__create_pulseiq_agents_run.sql
-- Card check 6: tables pulseiq_agents_run and migration_journal_pulseiq_agents exist with the
-- columns in the script.
-- The last result set is one line: PASS, or FAIL with what is wrong.
-- ============================================================

SET NOCOUNT ON;

-- 1. The two tables
SELECT t.name AS table_name, t.create_date
FROM nova_pulseiq.sys.tables AS t
JOIN nova_pulseiq.sys.schemas AS s ON s.schema_id = t.schema_id
WHERE s.name = N'dbo'
  AND t.name IN (N'pulseiq_agents_run', N'migration_journal_pulseiq_agents')
ORDER BY t.name;

-- 2. Every column, as the database holds it
SELECT c.TABLE_NAME, c.ORDINAL_POSITION, c.COLUMN_NAME, c.DATA_TYPE,
       c.CHARACTER_MAXIMUM_LENGTH, c.NUMERIC_PRECISION, c.NUMERIC_SCALE, c.IS_NULLABLE
FROM nova_pulseiq.INFORMATION_SCHEMA.COLUMNS AS c
WHERE c.TABLE_SCHEMA = N'dbo'
  AND c.TABLE_NAME IN (N'pulseiq_agents_run', N'migration_journal_pulseiq_agents')
ORDER BY c.TABLE_NAME, c.ORDINAL_POSITION;

-- 3. Primary keys and the created_on index
SELECT OBJECT_NAME(i.object_id, DB_ID(N'nova_pulseiq')) AS table_name, i.name AS index_name,
       i.is_primary_key, i.type_desc
FROM nova_pulseiq.sys.indexes AS i
WHERE i.object_id IN (OBJECT_ID(N'nova_pulseiq.dbo.pulseiq_agents_run'),
                      OBJECT_ID(N'nova_pulseiq.dbo.migration_journal_pulseiq_agents'))
  AND i.name IS NOT NULL;

-- 4. The journal row the service checks at start-up
SELECT [Id], [ScriptName], [Applied]
FROM nova_pulseiq.dbo.migration_journal_pulseiq_agents;

-- 5. Verdict
DECLARE @expected TABLE (column_name sysname, data_type sysname, max_length int NULL, is_nullable varchar(3));
INSERT INTO @expected VALUES
 (N'id', N'uniqueidentifier', NULL, 'NO'),
 (N'tenant_id', N'nvarchar', 10, 'NO'),
 (N'company_code', N'nvarchar', 10, 'NO'),
 (N'branch_code', N'nvarchar', 10, 'NO'),
 (N'ai_agent_code', N'nvarchar', 50, 'NO'),
 (N'ai_agent_version', N'nvarchar', 20, 'NO'),
 (N'prompt_version', N'nvarchar', 20, 'NO'),
 (N'model_name', N'nvarchar', 100, 'NO'),
 (N'caller_code', N'nvarchar', 10, 'NO'),
 (N'status_code', N'nvarchar', 20, 'NO'),
 (N'failure_class_code', N'nvarchar', 20, 'YES'),
 (N'input_token_count', N'int', NULL, 'NO'),
 (N'output_token_count', N'int', NULL, 'NO'),
 (N'model_cost_amount', N'decimal', NULL, 'NO'),
 (N'model_cost_currency_code', N'nvarchar', 3, 'NO'),
 (N'duration_ms', N'int', NULL, 'NO'),
 (N'correlation_id', N'nvarchar', 100, 'NO'),
 (N'lock_ver', N'int', NULL, 'NO'),
 (N'frz_ind', N'bit', NULL, 'NO'),
 (N'created_by', N'nvarchar', 10, 'NO'),
 (N'created_on', N'datetime2', NULL, 'NO'),
 (N'updated_by', N'nvarchar', 10, 'NO'),
 (N'updated_on', N'datetime2', NULL, 'NO'),
 (N'updated_at', N'nvarchar', 50, 'NO');

DECLARE @problems nvarchar(max) = N'';

SELECT @problems = @problems + N'missing or wrong column: ' + e.column_name + N'; '
FROM @expected AS e
LEFT JOIN nova_pulseiq.INFORMATION_SCHEMA.COLUMNS AS c
       ON c.TABLE_SCHEMA = N'dbo' AND c.TABLE_NAME = N'pulseiq_agents_run'
      AND c.COLUMN_NAME = e.column_name
      AND c.DATA_TYPE = e.data_type
      AND (e.max_length IS NULL OR c.CHARACTER_MAXIMUM_LENGTH = e.max_length)
      AND c.IS_NULLABLE = e.is_nullable
WHERE c.COLUMN_NAME IS NULL;

IF (SELECT COUNT(*) FROM nova_pulseiq.INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_SCHEMA = N'dbo' AND TABLE_NAME = N'pulseiq_agents_run') <> 24
    SET @problems = @problems + N'pulseiq_agents_run should have exactly 24 columns; ';

IF NOT EXISTS (SELECT 1 FROM nova_pulseiq.INFORMATION_SCHEMA.COLUMNS
               WHERE TABLE_SCHEMA = N'dbo' AND TABLE_NAME = N'pulseiq_agents_run'
                 AND COLUMN_NAME = N'model_cost_amount' AND NUMERIC_PRECISION = 18 AND NUMERIC_SCALE = 6)
    SET @problems = @problems + N'model_cost_amount should be decimal(18,6); ';

IF OBJECT_ID(N'nova_pulseiq.dbo.migration_journal_pulseiq_agents', N'U') IS NULL
    SET @problems = @problems + N'migration_journal_pulseiq_agents is missing; ';
ELSE IF NOT EXISTS (SELECT 1 FROM nova_pulseiq.dbo.migration_journal_pulseiq_agents
                    WHERE [ScriptName] = N'pulseiq_agents.migrations.mssql.V001__create_pulseiq_agents_run.sql')
    SET @problems = @problems + N'the V001 journal row is missing (the service will refuse to start); ';

IF NOT EXISTS (SELECT 1 FROM nova_pulseiq.sys.indexes
               WHERE name = N'ix_pulseiq_agents_run_01'
                 AND object_id = OBJECT_ID(N'nova_pulseiq.dbo.pulseiq_agents_run'))
    SET @problems = @problems + N'index ix_pulseiq_agents_run_01 is missing; ';

SELECT CASE WHEN @problems = N'' THEN N'PASS' ELSE N'FAIL: ' + @problems END AS post_check_result;
