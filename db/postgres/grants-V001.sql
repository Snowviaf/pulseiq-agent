-- pulseiq-agents - rights for the service's own login on Postgres, after `pulseiq-agents migrate`.
-- Run as the OWNER of schema nova_pulseiq (or a superuser): GRANT USAGE ON SCHEMA needs it, and
-- from any other login Postgres only warns "no privileges were granted" (seen on the local
-- instance, 4 Dec 2026). The role pulseiq_agents is created by the DBA.
-- The service needs: pulseiq_agents_run SELECT, INSERT, DELETE; the journal SELECT; nothing else.

GRANT USAGE ON SCHEMA nova_pulseiq TO pulseiq_agents;
GRANT SELECT, INSERT, DELETE ON nova_pulseiq.pulseiq_agents_run TO pulseiq_agents;
GRANT SELECT ON nova_pulseiq.migration_journal_pulseiq_agents TO pulseiq_agents;
