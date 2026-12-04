-- ============================================================
-- pulseiq-agents - V001
-- MariaDB dialect. Database: nova_pulseiq (already created by Nova.PulseIQ.Api V001; not touched).
-- Applied by `pulseiq-agents migrate` with the admin connection string.
-- The migration journal (nova_pulseiq.migration_journal_pulseiq_agents) is created by that command.
-- pulseiq_agents_run: one row per model call. Never holds prompt text or a model reply.
-- Timestamps are DATETIME(6) holding UTC (audit-columns.md): the application writes UTC only.
-- ============================================================

CREATE TABLE IF NOT EXISTS `nova_pulseiq`.`pulseiq_agents_run`
(
    `id`                        CHAR(36)       NOT NULL,
    `tenant_id`                 VARCHAR(10)    NOT NULL,
    `company_code`              VARCHAR(10)    NOT NULL,
    `branch_code`               VARCHAR(10)    NOT NULL,
    `ai_agent_code`             VARCHAR(50)    NOT NULL,
    `ai_agent_version`          VARCHAR(20)    NOT NULL,
    `prompt_version`            VARCHAR(20)    NOT NULL,
    `model_name`                VARCHAR(100)   NOT NULL,
    `caller_code`               VARCHAR(10)    NOT NULL,
    `status_code`               VARCHAR(20)    NOT NULL,
    `failure_class_code`        VARCHAR(20)        NULL,
    `input_token_count`         INT            NOT NULL,
    `output_token_count`        INT            NOT NULL,
    `model_cost_amount`         DECIMAL(18,6)  NOT NULL,
    `model_cost_currency_code`  VARCHAR(3)     NOT NULL,
    `duration_ms`               INT            NOT NULL,
    `correlation_id`            VARCHAR(100)   NOT NULL,
    `lock_ver`                  INT            NOT NULL DEFAULT 0,
    `frz_ind`                   TINYINT(1)     NOT NULL DEFAULT 0,
    `created_by`                VARCHAR(10)    NOT NULL,
    `created_on`                DATETIME(6)    NOT NULL,
    `updated_by`                VARCHAR(10)    NOT NULL,
    `updated_on`                DATETIME(6)    NOT NULL,
    `updated_at`                VARCHAR(50)    NOT NULL,
    PRIMARY KEY (`id`),
    INDEX `ix_pulseiq_agents_run_01` (`created_on`)
) ENGINE=InnoDB;
