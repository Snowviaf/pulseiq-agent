-- pulseiq-agents - rights for the service's own login on MariaDB. Run as an admin after
-- `pulseiq-agents migrate`. The user 'pulseiq_agents' is created by the DBA; adjust the host part
-- ('%' below) to the service's own host.
-- The service needs: pulseiq_agents_run SELECT, INSERT, DELETE; the journal SELECT; nothing else.

GRANT SELECT, INSERT, DELETE ON `nova_pulseiq`.`pulseiq_agents_run` TO 'pulseiq_agents'@'%';
GRANT SELECT ON `nova_pulseiq`.`migration_journal_pulseiq_agents` TO 'pulseiq_agents'@'%';
