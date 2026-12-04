-- pulseiq-agents - rights for the service's own login on Postgres. Run as an admin after
-- `pulseiq-agents migrate`. The role pulseiq_agents is created by the DBA.
-- The service needs: pulseiq_agents_run SELECT, INSERT, DELETE; the journal SELECT; nothing else.

GRANT USAGE ON SCHEMA nova_pulseiq TO pulseiq_agents;
GRANT SELECT, INSERT, DELETE ON nova_pulseiq.pulseiq_agents_run TO pulseiq_agents;
GRANT SELECT ON nova_pulseiq.migration_journal_pulseiq_agents TO pulseiq_agents;
