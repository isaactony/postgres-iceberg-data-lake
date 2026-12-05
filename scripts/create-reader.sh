#!/usr/bin/env bash
# A read-only role the exporter and the comparison queries use against PostgreSQL.
set -euo pipefail
ENV=/root/lake/.env
touch $ENV && chmod 600 $ENV
. $ENV
if [ -z "${LAKE_READER_PW:-}" ]; then
  echo "LAKE_READER_PW=$(openssl rand -hex 16)" >> $ENV
  . $ENV
fi
sudo -u postgres psql -v ON_ERROR_STOP=1 -q <<SQL
SELECT 'CREATE ROLE lake_reader LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='lake_reader')\gexec
ALTER ROLE lake_reader PASSWORD '$LAKE_READER_PW';
GRANT CONNECT ON DATABASE alertshop TO lake_reader;
GRANT CONNECT ON DATABASE shop TO lake_reader;
\c alertshop
GRANT USAGE ON SCHEMA public TO lake_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO lake_reader;
\c shop
GRANT USAGE ON SCHEMA public TO lake_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO lake_reader;
SQL
echo "lake_reader ready"
