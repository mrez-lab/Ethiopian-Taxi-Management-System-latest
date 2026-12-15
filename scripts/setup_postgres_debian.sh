#!/usr/bin/env bash
# Helper script to create the PostgreSQL user and database on Debian/Ubuntu.
# Usage: DB_PASSWORD='your-strong-password' ./scripts/setup_postgres_debian.sh
set -euo pipefail

DB_NAME="${DB_NAME:-ettms_db}"
DB_USER="${DB_USER:-ettms_user}"
DB_PASSWORD="${DB_PASSWORD:?Please set DB_PASSWORD before running this script}"

if [[ ! "$DB_NAME" =~ ^[a-zA-Z_][a-zA-Z0-9_]*$ ]]; then
  echo "Invalid DB_NAME identifier: '$DB_NAME'" >&2
  exit 1
fi
if [[ ! "$DB_USER" =~ ^[a-zA-Z_][a-zA-Z0-9_]*$ ]]; then
  echo "Invalid DB_USER identifier: '$DB_USER'" >&2
  exit 1
fi

sudo -u postgres psql -v ON_ERROR_STOP=1 \
  -v db_name="$DB_NAME" \
  -v db_user="$DB_USER" \
  -v db_password="$DB_PASSWORD" <<'SQL'
SELECT format('CREATE USER %I WITH PASSWORD %L', :'db_user', :'db_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = :'db_user') \gexec

SELECT format('CREATE DATABASE %I OWNER %I', :'db_name', :'db_user')
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'db_name') \gexec

SELECT format('ALTER ROLE %I SET client_encoding TO %L', :'db_user', 'utf8') \gexec
SELECT format('ALTER ROLE %I SET default_transaction_isolation TO %L', :'db_user', 'read committed') \gexec
SELECT format('ALTER ROLE %I SET timezone TO %L', :'db_user', 'Africa/Addis_Ababa') \gexec
SELECT format('GRANT ALL PRIVILEGES ON DATABASE %I TO %I', :'db_name', :'db_user') \gexec
SQL

echo "PostgreSQL database '${DB_NAME}' and user '${DB_USER}' configured."
