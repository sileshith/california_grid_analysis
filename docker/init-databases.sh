#!/usr/bin/env bash
set -euo pipefail
# psql variables quote passwords as SQL literals; values never appear in command output.
psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v app_password="$GRID_DB_PASSWORD" -v airflow_password="$AIRFLOW_DB_PASSWORD" <<'SQL'
CREATE USER grid WITH PASSWORD :'app_password';
CREATE DATABASE grid OWNER grid;
CREATE USER airflow WITH PASSWORD :'airflow_password';
CREATE DATABASE airflow OWNER airflow;
SQL
