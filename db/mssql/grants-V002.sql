-- ============================================================
-- pulseiq-agents - rights on the call summary table (V002) for the service's login on MSSQL.
-- FOR THE DBA. Run after V002 (and after grants-V001.sql, which creates the database user).
--
-- The service needs exactly, on pulseiq_agents_summary:
--   SELECT  (the calls list, one call, the status poll)
--   INSERT  (a first claim)
--   UPDATE  (taking over a failed or timed-out claim; writing the summary or the failure)
--   DELETE  (the retention purge, only when Retention:SummaryDays is set; ruling X62)
-- and nothing more. The rights of V001 are unchanged.
--
-- GRANT names an object in the current database, so this script switches to nova_pulseiq.
-- ============================================================

USE nova_pulseiq;

GRANT SELECT, INSERT, UPDATE, DELETE ON OBJECT::dbo.pulseiq_agents_summary TO pulseiq_agents;

-- Check: the rights the user holds, by object. Expect eight rows: the four of V001
-- (pulseiq_agents_run SELECT, INSERT, DELETE; the journal SELECT) and these four.
SELECT OBJECT_NAME(p.major_id) AS object_name, p.permission_name, p.state_desc
FROM sys.database_permissions AS p
JOIN sys.database_principals AS u ON u.principal_id = p.grantee_principal_id
WHERE u.name = N'pulseiq_agents' AND p.class = 1
ORDER BY object_name, p.permission_name;
