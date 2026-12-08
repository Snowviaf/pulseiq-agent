#!/usr/bin/env bash
# =================================================================================================
# tools/local_db.sh - LOCAL Postgres and MariaDB servers for the pulseiq-agents database tests.
#
# WHAT IT DOWNLOADS (official builds, each checked against the vendor's published SHA-256):
#   PostgreSQL 17.12  https://get.enterprisedb.com/postgresql/postgresql-17.12-2-windows-x64-binaries.zip
#   MariaDB 11.4.14   https://downloads.mariadb.org/rest-api/mariadb/11.4.14/mariadb-11.4.14-winx64.zip
#   (the same major versions as NovaDhruv's dev containers: postgres:17, mariadb:11)
#
# WHERE IT PUTS THEM: one folder, $PULSEIQ_LOCAL_DB_DIR, default .local-db/ in this repository
#   (git-ignored): downloads/, the unpacked servers, their data folders and logs. Nothing is
#   installed system-wide, no Windows service is registered, and both servers listen on
#   127.0.0.1 only: Postgres on 55432, MariaDB on 53306.
#
# HOW TO REMOVE IT: `tools/local_db.sh stop`, then delete the folder (`tools/local_db.sh remove`
#   does both).
#
# CREDENTIALS: the passwords below are THROWAWAY, LOCAL-ONLY values for servers that exist only on
#   127.0.0.1 of a developer's machine. They are not, and must never become, real credentials.
#
# Windows, Git Bash. Usage:
#   tools/local_db.sh setup    download, verify, unpack, initialise, start, create databases/logins
#   tools/local_db.sh start    start both servers (after setup)
#   tools/local_db.sh grants   run db/postgres and db/mariadb grants (after `pulseiq-agents migrate`)
#   tools/local_db.sh env      print the PULSEIQ_TEST_* values for the database tests
#   tools/local_db.sh stop     stop both servers
#   tools/local_db.sh remove   stop both servers and delete the folder
# =================================================================================================
set -euo pipefail

REPOSITORY="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT="${PULSEIQ_LOCAL_DB_DIR:-$REPOSITORY/.local-db}"

PG_VERSION="17.12-2"
PG_ZIP="postgresql-${PG_VERSION}-windows-x64-binaries.zip"
PG_URL="https://get.enterprisedb.com/postgresql/${PG_ZIP}"
PG_SHA256_URL="${PG_URL}.sha256"
MARIA_VERSION="11.4.14"
MARIA_ZIP="mariadb-${MARIA_VERSION}-winx64.zip"
MARIA_URL="https://downloads.mariadb.org/rest-api/mariadb/${MARIA_VERSION}/${MARIA_ZIP}"
MARIA_SHA256="9d9b410eb7b65f6616f29d933d76ee90cf7af4ba179a2d437e0f09f5bf6650df"  # MariaDB REST API, 4 Dec 2026

PG_PORT=55432
MARIA_PORT=53306
# THROWAWAY, LOCAL-ONLY credentials (127.0.0.1 only; see the header).
LOCAL_ONLY_ADMIN_PASSWORD="local-only-admin-pw"
LOCAL_ONLY_SERVICE_PASSWORD="local-only-service-pw"

PG_BIN="$ROOT/pg/pgsql/bin"
maria_bin() { echo "$ROOT/maria/mariadb-${MARIA_VERSION}-winx64/bin"; }

download() {
  mkdir -p "$ROOT/downloads"
  cd "$ROOT/downloads"
  [ -f "$PG_ZIP" ] || curl -fSL --retry 2 -o "$PG_ZIP" "$PG_URL"
  local pg_expected
  pg_expected="$(curl -fsSL "$PG_SHA256_URL" | awk '{print $1}')"
  [ -f "$MARIA_ZIP" ] || curl -fSL --retry 2 -o "$MARIA_ZIP" "$MARIA_URL"
  echo "$pg_expected *$PG_ZIP" | sha256sum -c -
  echo "$MARIA_SHA256 *$MARIA_ZIP" | sha256sum -c -
  cd - >/dev/null
}

unpack() {
  unzip -q -o "$ROOT/downloads/$PG_ZIP" -d "$ROOT/pg"
  unzip -q -o "$ROOT/downloads/$MARIA_ZIP" -d "$ROOT/maria"
}

pg_start() {
  # Output to a log file, never to this shell: a server that inherits the shell's output keeps
  # the pipe open and the command never returns.
  "$PG_BIN/pg_ctl.exe" -D "$ROOT/pg-data" -o "-p $PG_PORT -c listen_addresses=127.0.0.1" \
    -l "$ROOT/pg.log" -w start >"$ROOT/pg_ctl.out" 2>&1
  echo "postgres running on 127.0.0.1:$PG_PORT"
}

maria_start() {
  nohup "$(maria_bin)/mariadbd.exe" --datadir="$ROOT/maria-data" --port=$MARIA_PORT \
    --bind-address=127.0.0.1 --log-error="$ROOT/maria.log" >/dev/null 2>&1 </dev/null &
  disown
  for _ in $(seq 1 60); do
    "$(maria_bin)/mariadb-admin.exe" -h 127.0.0.1 -P $MARIA_PORT -u root \
      -p"$LOCAL_ONLY_ADMIN_PASSWORD" ping >/dev/null 2>&1 && { echo "mariadb running on 127.0.0.1:$MARIA_PORT"; return; }
    sleep 1
  done
  echo "mariadb did not start; see $ROOT/maria.log" >&2
  exit 1
}

psql_as() {  # psql_as <user> <database> <psql arguments...>
  local user="$1" database="$2"
  shift 2
  PGPASSWORD="$LOCAL_ONLY_ADMIN_PASSWORD" "$PG_BIN/psql.exe" -h 127.0.0.1 -p $PG_PORT -U "$user" \
    -d "$database" -v ON_ERROR_STOP=1 -q "$@"
}

maria_as_root() {
  "$(maria_bin)/mariadb.exe" -h 127.0.0.1 -P $MARIA_PORT -u root -p"$LOCAL_ONLY_ADMIN_PASSWORD" "$@"
}

setup() {
  download
  unpack
  # Postgres: as on a client box, the PulseIQ store's schema exists already, an admin login runs
  # `pulseiq-agents migrate`, and the service's own login gets only the grants.
  local pwfile="$ROOT/pg-local-only-password.txt"
  printf '%s' "$LOCAL_ONLY_ADMIN_PASSWORD" >"$pwfile"
  "$PG_BIN/initdb.exe" -D "$ROOT/pg-data" -U postgres --auth=scram-sha-256 --pwfile="$pwfile" \
    -E UTF8 --locale=C >"$ROOT/initdb.out" 2>&1
  rm -f "$pwfile"
  pg_start
  psql_as postgres postgres -c "CREATE DATABASE nova_pulseiq_test"
  psql_as postgres nova_pulseiq_test -c "CREATE SCHEMA nova_pulseiq"
  psql_as postgres nova_pulseiq_test -c "CREATE TABLE nova_pulseiq.agent (id uuid PRIMARY KEY)"  # stands for Nova.PulseIQ.Api's tables
  psql_as postgres nova_pulseiq_test -c "CREATE ROLE pulseiq_admin LOGIN PASSWORD '$LOCAL_ONLY_ADMIN_PASSWORD'"
  psql_as postgres nova_pulseiq_test -c "GRANT USAGE, CREATE ON SCHEMA nova_pulseiq TO pulseiq_admin"
  psql_as postgres nova_pulseiq_test -c "CREATE ROLE pulseiq_agents LOGIN PASSWORD '$LOCAL_ONLY_SERVICE_PASSWORD'"

  # MariaDB: the same arrangement.
  "$(maria_bin)/mariadb-install-db.exe" --datadir="$ROOT/maria-data" \
    --password="$LOCAL_ONLY_ADMIN_PASSWORD" >"$ROOT/maria-install.out" 2>&1
  maria_start
  maria_as_root -e "CREATE DATABASE nova_pulseiq CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
  maria_as_root -e "CREATE TABLE nova_pulseiq.agent (id CHAR(36) PRIMARY KEY)"
  maria_as_root -e "CREATE USER 'pulseiq_admin'@'127.0.0.1' IDENTIFIED BY '$LOCAL_ONLY_ADMIN_PASSWORD'"
  maria_as_root -e "GRANT CREATE, ALTER, INDEX, SELECT, INSERT, UPDATE, DELETE, GRANT OPTION ON nova_pulseiq.* TO 'pulseiq_admin'@'127.0.0.1'"
  maria_as_root -e "CREATE USER 'pulseiq_agents'@'%' IDENTIFIED BY '$LOCAL_ONLY_SERVICE_PASSWORD'"
  echo "setup done. Next: pulseiq-agents migrate (see README), then tools/local_db.sh grants"
}

grants() {
  # Postgres: GRANT USAGE ON SCHEMA must come from the schema's owner (here: postgres).
  for version in V001 V002; do
    psql_as postgres nova_pulseiq_test -f "$REPOSITORY/db/postgres/grants-$version.sql"
    maria_as_root <"$REPOSITORY/db/mariadb/grants-$version.sql"
  done
  echo "grants applied"
}

print_env() {
  cat <<EOF
# Database tests (admin login; the tests apply the scripts themselves if needed):
export PULSEIQ_TEST_POSTGRES='host=127.0.0.1 port=$PG_PORT dbname=nova_pulseiq_test user=pulseiq_admin password=$LOCAL_ONLY_ADMIN_PASSWORD'
export PULSEIQ_TEST_MARIADB='{"host": "127.0.0.1", "port": $MARIA_PORT, "user": "pulseiq_admin", "password": "$LOCAL_ONLY_ADMIN_PASSWORD", "database": "nova_pulseiq"}'
# The service's own logins (encrypt with nova-cipher for Database:ConnectionString):
#   Postgres: host=127.0.0.1 port=$PG_PORT dbname=nova_pulseiq_test user=pulseiq_agents password=$LOCAL_ONLY_SERVICE_PASSWORD
#   MariaDB:  {"host": "127.0.0.1", "port": $MARIA_PORT, "user": "pulseiq_agents", "password": "$LOCAL_ONLY_SERVICE_PASSWORD", "database": "nova_pulseiq"}
EOF
}

stop() {
  if [ -x "$(maria_bin)/mariadb-admin.exe" ]; then
    maria_as_root -e "SELECT 1" >/dev/null 2>&1 && \
      "$(maria_bin)/mariadb-admin.exe" -h 127.0.0.1 -P $MARIA_PORT -u root -p"$LOCAL_ONLY_ADMIN_PASSWORD" shutdown && \
      echo "mariadb stopped"
  fi
  if [ -x "$PG_BIN/pg_ctl.exe" ] && [ -f "$ROOT/pg-data/postmaster.pid" ]; then
    "$PG_BIN/pg_ctl.exe" -D "$ROOT/pg-data" -m fast stop >"$ROOT/pg_ctl.out" 2>&1 && echo "postgres stopped"
  fi
  return 0
}

case "${1:-}" in
  setup) setup ;;
  start) pg_start; maria_start ;;
  grants) grants ;;
  env) print_env ;;
  stop) stop ;;
  remove) stop; rm -rf "$ROOT"; echo "removed $ROOT" ;;
  *) sed -n '2,31p' "$0"; exit 2 ;;
esac
