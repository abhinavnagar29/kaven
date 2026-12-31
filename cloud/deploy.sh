#!/usr/bin/env bash
# Deploy TRAVO to a fresh Ubuntu VM, from your laptop. Run once the VM exists:
#     bash cloud/deploy.sh <PUBLIC_IP> [domain]
# The Groq key is read from ~/.config/travo/groq.key on THIS laptop (never from the command line or chat);
# if that file is absent, TRAVO is deployed with the key left blank and you add it on the server later.
set -euo pipefail
IP="${1:?usage: deploy.sh <PUBLIC_IP> [domain]}"
DOMAIN="${2:-}"
KEY_FILE="$HOME/.config/travo/groq.key"
SSH_KEY="$HOME/.ssh/travo_oracle"
SSH="ssh -i $SSH_KEY -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15 ubuntu@$IP"

GROQ_KEY=""; [ -f "$KEY_FILE" ] && GROQ_KEY="$(tr -d '[:space:]' < "$KEY_FILE")"
AUTH_PW="$(openssl rand -base64 12 | tr -dc 'A-Za-z0-9' | cut -c1-14)"
DB_PW="$(openssl rand -base64 18 | tr -dc 'A-Za-z0-9' | cut -c1-20)"

echo ">> waiting for SSH on $IP ..."
for i in $(seq 40); do $SSH true 2>/dev/null && break; sleep 5; done

echo ">> installing docker, git, and a 2 GB swap file (safe on 1 GB VMs) ..."
$SSH 'sudo bash -s' <<'REMOTE'
set -e
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq docker.io docker-compose-v2 git >/dev/null
systemctl enable --now docker
usermod -aG docker ubuntu
if ! swapon --show | grep -q /swapfile; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q /swapfile /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
# Oracle images block inbound by default in iptables too; allow 80/443
iptables -I INPUT -p tcp --dport 80 -j ACCEPT || true
iptables -I INPUT -p tcp --dport 443 -j ACCEPT || true
(netfilter-persistent save || true) 2>/dev/null
REMOTE

echo ">> fetching TRAVO and writing config ..."
$SSH "GROQ='$GROQ_KEY' AUTH='$AUTH_PW' DBPW='$DB_PW' DOMAIN='$DOMAIN' bash -s" <<'REMOTE'
set -e
cd ~
[ -d travo ] || sudo -u ubuntu git clone -q https://github.com/abhinavnagar29/kaven.git travo
cd travo && sudo -u ubuntu git pull -q || true
cd cloud
sudo -u ubuntu tee .env.cloud >/dev/null <<ENV
TRAVO_AUTH_PASSWORD=$AUTH
TRAVO_DB_PASSWORD=$DBPW
TRAVO_MODEL_BACKEND=groq
TRAVO_GROQ_API_KEY=$GROQ
TRAVO_MODEL_NAME=llama-3.3-70b-versatile
TRAVO_ALLOW_NON_LOOPBACK=true
TRAVO_API_HOST=0.0.0.0
TRAVO_DATA_DIR=/data
TRAVO_TAVILY_API_KEY=
TRAVO_GOOGLE_PLACES_KEY=
TRAVO_ALLOW_ESCALATION=false
ENV
sudo -u ubuntu docker compose --env-file .env.cloud up -d --build
REMOTE

if [ -n "$DOMAIN" ]; then
  echo ">> setting up HTTPS for $DOMAIN with Caddy ..."
  $SSH "sudo bash -s $DOMAIN" <<'REMOTE'
set -e
D="$1"; export DEBIAN_FRONTEND=noninteractive
apt-get install -y -qq debian-keyring debian-archive-keyring apt-transport-https curl >/dev/null
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
echo "deb [signed-by=/usr/share/keyrings/caddy-stable-archive-keyring.gpg] https://dl.cloudsmith.io/public/caddy/stable/deb/debian any-version main" > /etc/apt/sources.list.d/caddy-stable.list
apt-get update -qq && apt-get install -y -qq caddy >/dev/null
echo "$D { reverse_proxy 127.0.0.1:80 }" > /etc/caddy/Caddyfile
systemctl restart caddy
REMOTE
fi

echo
echo "================ TRAVO is deploying ================"
[ -n "$DOMAIN" ] && echo "Open:  https://$DOMAIN/phone" || echo "Open:  http://$IP/phone"
echo "Login password:  $AUTH_PW   (write this down)"
[ -z "$GROQ_KEY" ] && echo "NOTE: no Groq key set. Add it on the server: ~/travo/cloud/.env.cloud then 'docker compose --env-file .env.cloud up -d'"
echo "==================================================="
