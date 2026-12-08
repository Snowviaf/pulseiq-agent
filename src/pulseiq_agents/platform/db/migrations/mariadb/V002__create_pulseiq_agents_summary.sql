-- ============================================================
-- pulseiq-agents - V002
-- MariaDB dialect. Database: nova_pulseiq. Applied by `pulseiq-agents migrate` after V001.
-- pulseiq_agents_summary: one row per transcript claimed for a call summary (M1-S1, Agent 1).
-- Unique on (tenant_id, transcript_id) only (ruling X63). summary_json and headline hold the
-- client's words: the only place this service stores any.
-- Timestamps are DATETIME(6) holding UTC (audit-columns.md): the application writes UTC only.
-- ============================================================

CREATE TABLE IF NOT EXISTS `nova_pulseiq`.`pulseiq_agents_summary`
(
    `id`                    CHAR(36)       NOT NULL,
    `tenant_id`             VARCHAR(10)    NOT NULL,
    `company_code`          VARCHAR(10)    NOT NULL,
    `branch_code`           VARCHAR(10)    NOT NULL,
    `transcript_id`         CHAR(36)       NOT NULL,
    `status_code`           VARCHAR(20)    NOT NULL,
    `claimed_on`            DATETIME(6)    NOT NULL,
    `caller_code`           VARCHAR(10)    NOT NULL,
    `attempt_count`         INT            NOT NULL,
    `summary_json`          LONGTEXT           NULL,
    `headline`              VARCHAR(200)       NULL,
    `warning_count`         INT            NOT NULL DEFAULT 0,
    `content_hash`          VARCHAR(64)        NULL,
    `failure_class_code`    VARCHAR(30)        NULL,
    `failure_message_code`  VARCHAR(50)        NULL,
    `ai_agent_version`      VARCHAR(20)        NULL,
    `prompt_version`        VARCHAR(20)        NULL,
    `model_name`            VARCHAR(100)       NULL,
    `summarised_on`         DATETIME(6)        NULL,
    `run_id`                CHAR(36)           NULL,
    `lock_ver`              INT            NOT NULL DEFAULT 0,
    `frz_ind`               TINYINT(1)     NOT NULL DEFAULT 0,
    `created_by`            VARCHAR(10)    NOT NULL,
    `created_on`            DATETIME(6)    NOT NULL,
    `updated_by`            VARCHAR(10)    NOT NULL,
    `updated_on`            DATETIME(6)    NOT NULL,
    `updated_at`            VARCHAR(50)    NOT NULL,
    PRIMARY KEY (`id`),
    CONSTRAINT `uq_pulseiq_agents_summary_01` UNIQUE (`tenant_id`, `transcript_id`),
    INDEX `ix_pulseiq_agents_summary_01` (`updated_on`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
