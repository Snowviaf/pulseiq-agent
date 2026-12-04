# MSSQL handover: pulseiq-agents V001 (for the DBA)

No script, agent, service or deploy step applies a script on MSSQL. The DBA runs these by hand, in this order, on the target server (first: STUK staging):

| Step | File | What it does |
|---|---|---|
| 1 | `src/pulseiq_agents/platform/db/migrations/mssql/V001__create_pulseiq_agents_run.sql` | Creates `nova_pulseiq.dbo.migration_journal_pulseiq_agents`, `nova_pulseiq.dbo.pulseiq_agents_run` and index `ix_pulseiq_agents_run_01`, then writes its own journal row. One transaction; safe to run twice. Needs database `nova_pulseiq` to exist already (it does wherever Nova.PulseIQ.Api is installed). |
| 2 | `db/mssql/grants-V001.sql` | Gives the `pulseiq_agents` login exactly SELECT, INSERT and DELETE on `pulseiq_agents_run` and SELECT on the journal, then lists the rights it holds. Create the login first (card Ready item). |
| 3 | `db/mssql/post-check-V001.sql` | Read-only. Lists both tables, every column, the indexes and the journal row, then prints one line: `PASS`, or `FAIL:` with what is wrong (card check 6). |

The service reads the journal at start-up and refuses to start if the V001 row is missing. Its log then says so in plain words.

Nothing here touches Nova.PulseIQ.Api's twelve tables or its own journal.
