-- pulseiq-agents - rights on the call summary table (V002) for the service's login on MariaDB.
-- Run as an admin after `pulseiq-agents migrate`; adjust the host part ('%') as in grants-V001.sql.
-- The service needs on pulseiq_agents_summary: SELECT, INSERT, UPDATE, DELETE; nothing else.

GRANT SELECT, INSERT, UPDATE, DELETE ON `nova_pulseiq`.`pulseiq_agents_summary` TO 'pulseiq_agents'@'%';
