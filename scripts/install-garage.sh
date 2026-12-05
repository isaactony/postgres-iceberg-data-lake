#!/usr/bin/env bash
# Single-node Garage S3 store, listening on localhost only.
set -euo pipefail
VER=v2.6.0
install -d /var/lib/garage/meta /var/lib/garage/data /etc/garage
if [ ! -x /usr/local/bin/garage ] || ! /usr/local/bin/garage --version | grep -q "$VER"; then
  curl -sfLo /usr/local/bin/garage "https://garagehq.deuxfleurs.fr/_releases/$VER/x86_64-unknown-linux-musl/garage"
  chmod +x /usr/local/bin/garage
fi

if [ ! -f /etc/garage/garage.toml ]; then
  cat > /etc/garage/garage.toml <<CONF
metadata_dir = "/var/lib/garage/meta"
data_dir = "/var/lib/garage/data"
db_engine = "lmdb"
replication_factor = 1
compression_level = "none"

rpc_bind_addr = "127.0.0.1:3901"
rpc_public_addr = "127.0.0.1:3901"
rpc_secret = "$(openssl rand -hex 32)"

[s3_api]
s3_region = "garage"
api_bind_addr = "127.0.0.1:3900"
root_domain = ".s3.garage.localhost"

[admin]
api_bind_addr = "127.0.0.1:3903"
admin_token = "$(openssl rand -base64 32)"
metrics_token = "$(openssl rand -base64 32)"
CONF
  chmod 600 /etc/garage/garage.toml
fi

cat > /etc/systemd/system/garage.service <<'UNIT'
[Unit]
Description=Garage S3 object store
After=network-online.target

[Service]
Environment=RUST_LOG=garage=info
ExecStart=/usr/local/bin/garage -c /etc/garage/garage.toml server
StateDirectory=garage
MemoryMax=1G

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now garage
sleep 3

G="garage -c /etc/garage/garage.toml"
NODE=$($G node id -q | cut -d@ -f1)
if $G layout show | grep -q "No nodes currently have a role"; then
  $G layout assign -z dc1 -c 60G "$NODE"
  $G layout apply --version 1
fi
$G bucket info lake >/dev/null 2>&1 || $G bucket create lake
if ! $G key info lake-key >/dev/null 2>&1; then
  $G key create lake-key >/dev/null
fi
$G bucket allow --read --write --owner lake --key lake-key >/dev/null

# Keep the key out of the repository, in /root/lake/.env
ENV=/root/lake/.env
touch $ENV && chmod 600 $ENV
KEYINFO=$($G key info --show-secret lake-key)
sed -i '/^S3_/d' $ENV
echo "S3_KEY_ID=$(echo "$KEYINFO" | awk '/Key ID:/{print $3}')" >> $ENV
echo "S3_SECRET=$(echo "$KEYINFO" | awk '/Secret key:/{print $3}')" >> $ENV
$G status
