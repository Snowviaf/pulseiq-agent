# MSSQL handover: pulseiq-agents V001 and V002 (for the DBA)

No script, agent, service or deploy step applies a script on MSSQL. The DBA runs these by hand, in this order, on the target server (first: STUK staging):

| Step | File | What it does |
|---|---|---|
| 1 | `src/pulseiq_agents/platform/db/migrations/mssql/V001__create_pulseiq_agents_run.sql` | Creates `nova_pulseiq.dbo.migration_journal_pulseiq_agents`, `nova_pulseiq.dbo.pulseiq_agents_run` and index `ix_pulseiq_agents_run_01`, then writes its own journal row. One transaction; safe to run twice. Needs database `nova_pulseiq` to exist already (it does wherever Nova.PulseIQ.Api is installed). |
| 2 | `db/mssql/grants-V001.sql` | Gives the `pulseiq_agents` login exactly SELECT, INSERT and DELETE on `pulseiq_agents_run` and SELECT on the journal, then lists the rights it holds. Create the login first (card Ready item). |
| 3 | `db/mssql/post-check-V001.sql` | Read-only. Lists both tables, every column, the indexes and the journal row, then prints one line: `PASS`, or `FAIL:` with what is wrong (card check 6). |
| 4 | `src/pulseiq_agents/platform/db/migrations/mssql/V002__create_pulseiq_agents_summary.sql` | M1-S1 (call summary). Creates `nova_pulseiq.dbo.pulseiq_agents_summary`, unique on (`tenant_id`, `transcript_id`), with index `ix_pulseiq_agents_summary_01` on `updated_on`, then writes its own journal row. One transaction; safe to run twice. Needs V001 first. |
| 5 | `db/mssql/grants-V002.sql` | Gives `pulseiq_agents` SELECT, INSERT, UPDATE and DELETE on `pulseiq_agents_summary`, then lists the rights it holds (eight rows in all). |
| 6 | `db/mssql/post-check-V002.sql` | Read-only. Lists the table, every column, the keys and the journal row, then prints one line: `PASS`, or `FAIL:` with what is wrong (columns, the one unique key, the index, the journal row, the four rights). |

The service reads the journal at start-up and refuses to start if the V001 or V002 row is missing. Its log then says so in plain words.

`pulseiq_agents_summary.summary_json` and `headline` hold what clients said on calls (the summary and its quotes). Treat the table as you treat the transcripts. Nothing else this service stores holds client words.

Nothing here touches Nova.PulseIQ.Api's twelve tables or its own journal.
