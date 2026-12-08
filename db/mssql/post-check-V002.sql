-- ============================================================
-- pulseiq-agents - post-check for V002 (MSSQL). Read-only: changes nothing.
-- Run after the DBA has run
--   src/pulseiq_agents/platform/db/migrations/mssql/V002__create_pulseiq_agents_summary.sql
-- and db/mssql/grants-V002.sql.
-- The last result set is one line: PASS, or FAIL with what is wrong.
-- ============================================================

SET NOCOUNT ON;

-- 1. The table
SELECT t.name AS table_name, t.create_date
FROM nova_pulseiq.sys.tables AS t
JOIN nova_pulseiq.sys.schemas AS s ON s.schema_id = t.schema_id
WHERE s.name = N'dbo' AND t.name = N'pulseiq_agents_summary';

-- 2. Every column, as the database holds it (nvarchar(max) shows as -1)
SELECT c.ORDINAL_POSITION, c.COLUMN_NAME, c.DATA_TYPE, c.CHARACTER_MAXIMUM_LENGTH, c.IS_NULLABLE
FROM nova_pulseiq.INFORMATION_SCHEMA.COLUMNS AS c
WHERE c.TABLE_SCHEMA = N'dbo' AND c.TABLE_NAME = N'pulseiq_agents_summary'
ORDER BY c.ORDINAL_POSITION;

-- 3. Keys and indexes, one line per key column
SELECT i.name AS index_name, i.is_primary_key, i.is_unique, i.type_desc,
       ic.key_ordinal, c.name AS column_name
FROM nova_pulseiq.sys.indexes AS i
JOIN nova_pulseiq.sys.index_columns AS ic ON ic.object_id = i.object_id AND ic.index_id = i.index_id
JOIN nova_pulseiq.sys.columns AS c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
WHERE i.object_id = OBJECT_ID(N'nova_pulseiq.dbo.pulseiq_agents_summary')
ORDER BY i.name, ic.key_ordinal;

-- 4. The journal row the service checks at start-up
SELECT [Id], [ScriptName], [Applied]
FROM nova_pulseiq.dbo.migration_journal_pulseiq_agents
WHERE [ScriptName] LIKE N'%V002%';

-- 5. Verdict
DECLARE @expected TABLE (column_name sysname, data_type sysname, max_length int NULL, is_nullable varchar(3));
INSERT INTO @expected VALUES
 (N'id', N'uniqueidentifier', NULL, 'NO'),
 (N'tenant_id', N'nvarchar', 10, 'NO'),
 (N'company_code', N'nvarchar', 10, 'NO'),
 (N'branch_code', N'nvarchar', 10, 'NO'),
 (N'transcript_id', N'uniqueidentifier', NULL, 'NO'),
 (N'status_code', N'nvarchar', 20, 'NO'),
 (N'claimed_on', N'datetime2', NULL, 'NO'),
 (N'caller_code', N'nvarchar', 10, 'NO'),
 (N'attempt_count', N'int', NULL, 'NO'),
 (N'summary_json', N'nvarchar', -1, 'YES'),
 (N'headline', N'nvarchar', 200, 'YES'),
 (N'warning_count', N'int', NULL, 'NO'),
 (N'content_hash', N'nvarchar', 64, 'YES'),
 (N'failure_class_code', N'nvarchar', 30, 'YES'),
 (N'failure_message_code', N'nvarchar', 50, 'YES'),
 (N'ai_agent_version', N'nvarchar', 20, 'YES'),
 (N'prompt_version', N'nvarchar', 20, 'YES'),
 (N'model_name', N'nvarchar', 100, 'YES'),
 (N'summarised_on', N'datetime2', NULL, 'YES'),
 (N'run_id', N'uniqueidentifier', NULL, 'YES'),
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
       ON c.TABLE_SCHEMA = N'dbo' AND c.TABLE_NAME = N'pulseiq_agents_summary'
      AND c.COLUMN_NAME = e.column_name
      AND c.DATA_TYPE = e.data_type
      AND (e.max_length IS NULL OR c.CHARACTER_MAXIMUM_LENGTH = e.max_length)
      AND c.IS_NULLABLE = e.is_nullable
WHERE c.COLUMN_NAME IS NULL;

IF (SELECT COUNT(*) FROM nova_pulseiq.INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_SCHEMA = N'dbo' AND TABLE_NAME = N'pulseiq_agents_summary') <> 27
    SET @problems = @problems + N'pulseiq_agents_summary should have exactly 27 columns; ';

IF NOT EXISTS (
    SELECT 1
    FROM nova_pulseiq.sys.indexes AS i
    WHERE i.object_id = OBJECT_ID(N'nova_pulseiq.dbo.pulseiq_agents_summary')
      AND i.name = N'uq_pulseiq_agents_summary_01' AND i.is_unique = 1
      AND (SELECT COUNT(*) FROM nova_pulseiq.sys.index_columns AS ic
           WHERE ic.object_id = i.object_id AND ic.index_id = i.index_id) = 2
      AND EXISTS (SELECT 1 FROM nova_pulseiq.sys.index_columns AS ic
                  JOIN nova_pulseiq.sys.columns AS c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
                  WHERE ic.object_id = i.object_id AND ic.index_id = i.index_id
                    AND ic.key_ordinal = 1 AND c.name = N'tenant_id')
      AND EXISTS (SELECT 1 FROM nova_pulseiq.sys.index_columns AS ic
                  JOIN nova_pulseiq.sys.columns AS c ON c.object_id = ic.object_id AND c.column_id = ic.column_id
                  WHERE ic.object_id = i.object_id AND ic.index_id = i.index_id
                    AND ic.key_ordinal = 2 AND c.name = N'transcript_id'))
    SET @problems = @problems + N'unique key uq_pulseiq_agents_summary_01 (tenant_id, transcript_id) is missing or wrong; ';

IF (SELECT COUNT(*) FROM nova_pulseiq.sys.indexes
    WHERE object_id = OBJECT_ID(N'nova_pulseiq.dbo.pulseiq_agents_summary') AND is_unique = 1
      AND is_primary_key = 0) <> 1
    SET @problems = @problems + N'there should be exactly one unique key besides the primary key (ruling X63); ';

IF NOT EXISTS (SELECT 1 FROM nova_pulseiq.sys.indexes
               WHERE name = N'ix_pulseiq_agents_summary_01'
                 AND object_id = OBJECT_ID(N'nova_pulseiq.dbo.pulseiq_agents_summary'))
    SET @problems = @problems + N'index ix_pulseiq_agents_summary_01 is missing; ';

IF NOT EXISTS (SELECT 1 FROM nova_pulseiq.dbo.migration_journal_pulseiq_agents
               WHERE [ScriptName] = N'pulseiq_agents.migrations.mssql.V002__create_pulseiq_agents_summary.sql')
    SET @problems = @problems + N'the V002 journal row is missing (the service will refuse to start); ';

IF (SELECT COUNT(*)
    FROM nova_pulseiq.sys.database_permissions AS p
    JOIN nova_pulseiq.sys.database_principals AS u ON u.principal_id = p.grantee_principal_id
    WHERE u.name = N'pulseiq_agents' AND p.class = 1 AND p.state_desc = N'GRANT'
      AND p.major_id = OBJECT_ID(N'nova_pulseiq.dbo.pulseiq_agents_summary')
      AND p.permission_name IN (N'SELECT', N'INSERT', N'UPDATE', N'DELETE')) <> 4
    SET @problems = @problems + N'pulseiq_agents should hold SELECT, INSERT, UPDATE, DELETE on pulseiq_agents_summary (grants-V002.sql); ';

SELECT CASE WHEN @problems = N'' THEN N'PASS' ELSE N'FAIL: ' + @problems END AS post_check_result;
