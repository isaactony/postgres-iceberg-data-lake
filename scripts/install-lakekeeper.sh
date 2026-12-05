#!/usr/bin/env bash
# Lakekeeper Iceberg REST catalog, with its catalog stored in the local PostgreSQL.
set -euo pipefail
VER=v0.15.1
ENV=/root/lake/.env
touch $ENV && chmod 600 $ENV
. $ENV

if [ ! -x /usr/local/bin/lakekeeper ] || ! /usr/local/bin/lakekeeper --version 2>/dev/null | grep -q "${VER#v}"; then
  tmp=$(mktemp -d)
  curl -sfL "https://github.com/lakekeeper/lakekeeper/releases/download/$VER/lakekeeper-x86_64-unknown-linux-gnu.tar.gz" | tar xz -C "$tmp"
  install -m 755 "$tmp/lakekeeper" /usr/local/bin/lakekeeper
  rm -rf "$tmp"
fi

if [ -z "${LAKEKEEPER_PG_PW:-}" ]; then
  echo "LAKEKEEPER_PG_PW=$(openssl rand -hex 16)" >> $ENV
  echo "LAKEKEEPER_ENC_KEY=$(openssl rand -hex 32)" >> $ENV
  . $ENV
fi

sudo -u postgres psql -v ON_ERROR_STOP=1 -q <<SQL
SELECT 'CREATE ROLE lakekeeper LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='lakekeeper')\gexec
ALTER ROLE lakekeeper PASSWORD '$LAKEKEEPER_PG_PW';
SELECT 'CREATE DATABASE lakekeeper OWNER lakekeeper' WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname='lakekeeper')\gexec
SQL

install -d -m 700 /etc/lakekeeper
cat > /etc/lakekeeper/env <<CONF
LAKEKEEPER__PG_DATABASE_URL_READ=postgresql://lakekeeper:$LAKEKEEPER_PG_PW@127.0.0.1:5432/lakekeeper
LAKEKEEPER__PG_DATABASE_URL_WRITE=postgresql://lakekeeper:$LAKEKEEPER_PG_PW@127.0.0.1:5432/lakekeeper
LAKEKEEPER__PG_ENCRYPTION_KEY=$LAKEKEEPER_ENC_KEY
LAKEKEEPER__BIND_IP=127.0.0.1
LAKEKEEPER__LISTEN_PORT=8181
LAKEKEEPER__BASE_URI=http://127.0.0.1:8181
RUST_LOG=info
CONF
chmod 600 /etc/lakekeeper/env

set -a; . /etc/lakekeeper/env; set +a
/usr/local/bin/lakekeeper migrate

cat > /etc/systemd/system/lakekeeper.service <<'UNIT'
[Unit]
Description=Lakekeeper Iceberg REST catalog
After=network-online.target postgresql.service garage.service

[Service]
EnvironmentFile=/etc/lakekeeper/env
ExecStart=/usr/local/bin/lakekeeper serve
MemoryMax=512M
Restart=on-failure

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now lakekeeper
for i in $(seq 1 20); do curl -sf http://127.0.0.1:8181/health >/dev/null && break; sleep 1; done

# Bootstrap (no auth, localhost only) and create the warehouse on Garage
curl -s -X POST http://127.0.0.1:8181/management/v1/bootstrap \
  -H 'Content-Type: application/json' -d '{"accept-terms-of-use": true}' || true
echo
if ! curl -sf http://127.0.0.1:8181/management/v1/warehouse | grep -q '"shop"'; then
  curl -s -X POST http://127.0.0.1:8181/management/v1/warehouse -H 'Content-Type: application/json' -d @- <<JSON
{
  "warehouse-name": "shop",
  "storage-profile": {
    "type": "s3",
    "bucket": "lake",
    "key-prefix": "warehouse",
    "region": "garage",
    "endpoint": "http://127.0.0.1:3900",
    "path-style-access": true,
    "flavor": "s3-compat",
    "sts-enabled": false
  },
  "storage-credential": {
    "type": "s3",
    "credential-type": "access-key",
    "aws-access-key-id": "$S3_KEY_ID",
    "aws-secret-access-key": "$S3_SECRET"
  }
}
JSON
  echo
fi
curl -s http://127.0.0.1:8181/management/v1/warehouse | python3 -m json.tool | grep -E '"(name|status|id)"'
