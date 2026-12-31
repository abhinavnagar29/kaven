# TRAVO in the cloud — always online, free

This runs the **site, your data, trips, research, travel and weather** 24/7, with **Groq** as the model
(free, fast). The sandbox, terminal, computer-control and GPU model stay on your laptop — the cloud site
is the always-on front; your laptop is "full power" when it's on.

## 1. Get the two free accounts

- **Groq key** (the model): sign in at <https://console.groq.com>, open **API Keys**, create one (starts `gsk_`).
- **A server with a public IP.** Free option: **Oracle Cloud Always Free**
  <https://www.oracle.com/cloud/free/> — create an account (needs a card for verification, not charged),
  then **Create a VM instance** → shape **VM.Standard.A1.Flex** (Ampere ARM, Always Free), **Ubuntu 24.04**,
  give it 2 OCPU / 6 GB, and add your SSH key. Open ports **80** and **443** in the instance's
  *Security List / Network Security Group* (ingress, 0.0.0.0/0).

## 2. Put TRAVO on it

SSH in, then:

```
sudo apt update && sudo apt install -y docker.io docker-compose-v2 git
sudo usermod -aG docker $USER && newgrp docker
git clone https://github.com/abhinavnagar29/kaven.git travo && cd travo/cloud
cp .env.cloud.example .env.cloud
nano .env.cloud          # set the passwords and paste your Groq key
docker compose --env-file .env.cloud up -d --build
```

Give it a minute (first build). Then it's live on the VM's public IP, port 80.

## 3. A real address + HTTPS (premium)

Point a domain (or a free one from DuckDNS/nip.io) at the VM's IP, then put **Caddy** in front for
automatic HTTPS:

```
sudo apt install -y caddy
echo "yourname.example.com { reverse_proxy 127.0.0.1:80 }" | sudo tee /etc/caddy/Caddyfile
sudo systemctl restart caddy
```

Open `https://yourname.example.com` on any device, log in with `TRAVO_AUTH_PASSWORD`, and **Add to Home
Screen**. Done.

## Updating later
```
cd travo && git pull && cd cloud && docker compose --env-file .env.cloud up -d --build
```

## Notes
- The cloud site uses **Groq** for chat. Your laptop's own model, the coding sandbox and computer-control
  are not on the cloud — they run on your laptop (reach it via Tailscale when it's on).
- Your **documents vault stays on your laptop**; don't upload it here.
- Everything is one `docker compose` — move it to any other host (Hetzner, a Pi, your laptop) the same way.
