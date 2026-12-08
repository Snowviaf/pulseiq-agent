-- pulseiq-agents - rights on the call summary table (V002) for the service's login on Postgres,
-- after `pulseiq-agents migrate`. Run as the owner of schema nova_pulseiq, as grants-V001.sql.
-- The service needs on pulseiq_agents_summary: SELECT, INSERT, UPDATE, DELETE; nothing else.

GRANT SELECT, INSERT, UPDATE, DELETE ON nova_pulseiq.pulseiq_agents_summary TO pulseiq_agents;
