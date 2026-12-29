# TrainTrack Production VPS Deployment & Database Migration Guide

Target OS: **Ubuntu 24.04 LTS**  
Recommended specs: **Minimum:** 2 vCPU, 4 GB RAM, 40 GB SSD · **Preferred:** 2–4 vCPU, 8 GB RAM, 80 GB SSD  
Public API: `https://api.falkenbeast.in` · Frontend (separate Cloudflare stage): `https://falkenbeast.in/traintrack`

> Do **not** commit real `.env` files, SSH keys, R2 secrets, or `.dump` backups to Git.

---

## 1. Provision & Harden VPS

1. Create a non-root sudo user and disable root/password SSH login:
   ```bash
   adduser deploy
   usermod -aG sudo deploy
   mkdir -p /home/deploy/.ssh && chmod 700 /home/deploy/.ssh
   # Add your SSH public key to /home/deploy/.ssh/authorized_keys (chmod 600)
   ```
   In `/etc/ssh/sshd_config`: set `PermitRootLogin no`, `PasswordAuthentication no`, `PubkeyAuthentication yes`, then `sudo systemctl reload ssh`.

2. Configure UFW firewall (expose **only** SSH, HTTP, HTTPS — **never** 5432 or 8000):
   ```bash
   sudo ufw default deny incoming
   sudo ufw default allow outgoing
   sudo ufw allow OpenSSH
   sudo ufw allow 80/tcp
   sudo ufw allow 443/tcp
   sudo ufw allow 443/udp
   sudo ufw enable
   sudo ufw status verbose
   ```

3. Install Docker Engine + Compose plugin (official Docker repository):
   ```bash
   sudo apt-get update
   sudo apt-get install -y ca-certificates curl gnupg
   sudo install -m 0755 -d /etc/apt/keyrings
   curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
   sudo chmod a+r /etc/apt/keyrings/docker.gpg
   echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
   sudo apt-get update
   sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
   sudo usermod -aG docker deploy
   ```

---

## 2. Directory Layout & Environment Setup

```bash
sudo mkdir -p /opt/traintrack /var/backups/traintrack
sudo chown -R deploy:deploy /opt/traintrack
sudo chmod 700 /var/backups/traintrack
```

Clone repository into `/opt/traintrack`, then create `/opt/traintrack/backend/.env` from the template:
```bash
cd /opt/traintrack
cp backend/.env.production.example backend/.env
chmod 600 backend/.env
# Generate strong ADMIN_API_KEY and POSTGRES_PASSWORD:
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```
Set:
- `APP_ENV=production`, `DEBUG=false`
- `DATABASE_URL=postgresql+psycopg://<DB_USER>:<STRONG_DB_PASSWORD>@db:5432/traintrack`
- `FRONTEND_URL=https://falkenbeast.in`
- `CORS_ORIGINS=https://falkenbeast.in,https://www.falkenbeast.in` (no `/traintrack` path!)
- `NTES_SCHEDULER_ENABLED=true`, `NTES_REFRESH_INTERVAL_SECONDS=480`
- `CATALOGUE_VERIFY_SCHEDULER_ENABLED=false`
- `ADMIN_API_KEY=<STRONG_RANDOM_SECRET>`

---

## 3. Database Migration (Zero Data Loss)

### On Local Source Machine (read-only dump, never destructive)
```bash
# Create custom-format backup outside Git:
docker exec -i traintrack-db pg_dump -U <LOCAL_USER> -d traintrack -Fc --no-owner --no-acl -Z 6 > ~/traintrack_prod_seed.dump
# Verify TOC:
docker exec -i traintrack-db pg_restore --list < ~/traintrack_prod_seed.dump | head -n 30
# Transfer securely via scp:
scp ~/traintrack_prod_seed.dump deploy@<VPS_IP>:/var/backups/traintrack/
```

### On VPS (start DB container only, restore, verify)
```bash
cd /opt/traintrack
docker compose -f docker-compose.prod.yml up -d db
docker compose -f docker-compose.prod.yml ps db  # wait until healthy

# Ensure extensions exist before restore:
docker exec -i traintrack-prod-db psql -U <DB_USER> -d traintrack -c \
  "CREATE EXTENSION IF NOT EXISTS postgis; CREATE EXTENSION IF NOT EXISTS pg_trgm; CREATE EXTENSION IF NOT EXISTS fuzzystrmatch; CREATE EXTENSION IF NOT EXISTS postgis_topology;"

# Restore custom-format dump:
docker exec -i traintrack-prod-db pg_restore \
  -U <DB_USER> -d traintrack --no-owner --no-acl --clean --if-exists --exit-on-error \
  < /var/backups/traintrack/traintrack_prod_seed.dump

# Compare baseline vs target using scripts/verify_db_migration.py before starting backend.
```
Do **not** run `alembic upgrade head` blindly over a freshly restored database — verify `alembic_version` equals `f1a2b3c4d5e6` first.

---

## 4. Start Production Stack

```bash
cd /opt/traintrack
docker compose -f docker-compose.prod.yml build backend
docker compose -f docker-compose.prod.yml up -d
docker compose -f docker-compose.prod.yml ps
docker compose -f docker-compose.prod.yml logs -f --tail=50 backend
```

Verify readiness:
```bash
curl -fsS https://api.falkenbeast.in/api/v1/system/health/ready
```

---

## 5. Cloudflare DNS & Origin TLS

- DNS: Create `A` record `api.falkenbeast.in` → `<VPS_IP>` (Proxied / orange cloud).
- SSL/TLS Mode: **Full (strict)** (never use Flexible).
- Caddy automatically obtains and renews a valid TLS certificate for `api.falkenbeast.in` via Let's Encrypt on port 80/443 (or install a Cloudflare Origin CA certificate mounted into Caddy if you prefer non-public ACME challenges).
- Note: Wait until Cloudflare DNS points to the VPS before expecting Caddy's ACME certificate issuance to succeed.

---

## 6. Automated Daily Backups (Cloudflare R2 Ready)

```bash
chmod +x /opt/traintrack/deploy/backup_postgres.sh
# Optional: install awscli for R2 upload and configure /etc/traintrack-backup.env (chmod 600)
# Test run manually first:
/opt/traintrack/deploy/backup_postgres.sh

# Add cron entry (daily at 03:15 UTC):
crontab -e
# 15 3 * * * set -a && [ -f /etc/traintrack-backup.env ] && . /etc/traintrack-backup.env && set +a && /opt/traintrack/deploy/backup_postgres.sh >> /var/log/traintrack-backup.log 2>&1
```

---

## 7. Updates & Rollback

```bash
# Update
cd /opt/traintrack
docker tag traintrack-backend:prod traintrack-backend:prev
git pull origin main
docker compose -f docker-compose.prod.yml build backend
docker compose -f docker-compose.prod.yml up -d backend

# Rollback (if healthcheck fails)
docker tag traintrack-backend:prev traintrack-backend:prod
docker compose -f docker-compose.prod.yml up -d --no-build backend
```

---

## 8. Information Still Required Before Actual VPS Deployment
- VPS provider, IP address, and SSH user/key
- Newly rotated production `POSTGRES_PASSWORD` and `ADMIN_API_KEY`
- Cloudflare DNS access for `api.falkenbeast.in`
- Cloudflare R2 bucket name, account endpoint URL, and R2 API credentials (for off-server backups)
- Ops email for Let's Encrypt expiry notifications (optional in `deploy/Caddyfile`)
