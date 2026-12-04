-- ============================================================
-- pulseiq-agents - rights for the service's own login on MSSQL. FOR THE DBA.
-- Run after V001. The login pulseiq_agents is created by the DBA (card Ready item, line 22).
--
-- The service needs exactly:
--   pulseiq_agents_run                 SELECT, INSERT, DELETE (read the day's cost, write a run
--                                      row, purge old rows; it never updates a row)
--   migration_journal_pulseiq_agents   SELECT (start-up check; expert reply Q17)
-- and nothing on any other table, including Nova.PulseIQ.Api's twelve.
--
-- GRANT names an object in the current database, so this script switches to nova_pulseiq.
-- ============================================================

USE nova_pulseiq;

IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name = N'pulseiq_agents')
    CREATE USER pulseiq_agents FOR LOGIN pulseiq_agents;

GRANT SELECT, INSERT, DELETE ON OBJECT::dbo.pulseiq_agents_run TO pulseiq_agents;
GRANT SELECT ON OBJECT::dbo.migration_journal_pulseiq_agents TO pulseiq_agents;

-- Check: the rights the user holds, by object. Expect exactly the four rows above.
SELECT OBJECT_NAME(p.major_id) AS object_name, p.permission_name, p.state_desc
FROM sys.database_permissions AS p
JOIN sys.database_principals AS u ON u.principal_id = p.grantee_principal_id
WHERE u.name = N'pulseiq_agents' AND p.class = 1
ORDER BY object_name, p.permission_name;
