"""``pulseiq-agents migrate``: apply this service's scripts on Postgres or MariaDB.

* Refuses on MSSQL, always: there the DBA runs the script.
* Uses the admin connection string from the ``PULSEIQ_AGENTS_ADMIN_CONNECTION_STRING`` environment
  variable, encrypted with nova-cipher like every other secret. It is never in the settings file,
  and the service itself never runs DDL (expert reply Q18).
* Creates the journal if missing, then runs each script not yet in it, in name order.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping

from pulseiq_agents.platform.config import DbType
from pulseiq_agents.platform.db.interface import MigrationRunner
from pulseiq_agents.platform.db.mariadb import MariaDbMigrationRunner
from pulseiq_agents.platform.db.postgres import PostgresMigrationRunner
from pulseiq_agents.platform.db.scripts import scripts_for
from pulseiq_agents.platform.errors import ConfigurationError
from pulseiq_agents.platform.secrets import (
    ADMIN_CONNECTION_STRING_VARIABLE,
    decrypt_setting,
    encryption_key,
)

_log = logging.getLogger(__name__)


def migration_runner(db_type: DbType, environment: Mapping[str, str]) -> MigrationRunner:
    """The runner for the dialect, with the decrypted admin connection string."""
    if db_type == "MsSql":
        raise ConfigurationError(
            "pulseiq-agents migrate never runs on MSSQL. The DBA applies the MSSQL script "
            "(db/mssql in the repository) and runs its post-check."
        )
    encrypted = environment.get(ADMIN_CONNECTION_STRING_VARIABLE, "")
    if not encrypted:
        raise ConfigurationError(
            f"Set {ADMIN_CONNECTION_STRING_VARIABLE} (encrypted with nova-cipher) for this command."
        )
    admin = decrypt_setting(
        encrypted, encryption_key(environment), ADMIN_CONNECTION_STRING_VARIABLE
    )
    if db_type == "Postgres":
        return PostgresMigrationRunner(admin)
    try:
        return MariaDbMigrationRunner(admin)
    except ValueError as error:
        raise ConfigurationError(
            f"{ADMIN_CONNECTION_STRING_VARIABLE} is not usable: {error}"
        ) from error


def run_migrations(db_type: DbType, runner: MigrationRunner) -> list[str]:
    """Apply every script not yet in the journal. Returns the names applied, in order."""
    runner.ensure_journal()
    applied = runner.applied_scripts()
    newly_applied: list[str] = []
    for script in scripts_for(db_type):
        if script.journal_name in applied:
            continue
        _log.info("Applying migration script", extra={"script": script.journal_name})
        runner.apply(script.journal_name, script.sql)
        newly_applied.append(script.journal_name)
    return newly_applied
