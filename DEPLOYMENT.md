# FSLab Desk — Production Deployment Runbook

Target VPS: **Saad's Oracle Cloud Ubuntu Server** (`ubuntu@129.80.245.202`)  
DNS & SSL: **Secondary Cloudflare Account** (Full / Strict SSL mode)  
Placeholder Domain: `desk.faizansoft.site` *(search & replace with your final domain if different)*

---

## 1. Connect to Oracle Cloud VPS (from Windows PowerShell)

```powershell
ssh -i "C:\Users\pakcomp\Downloads\ssh-key-2026-12-17 (1).key" ubuntu@129.80.245.202
```

---

## 2. Server Packages & PostgreSQL Setup

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3-venv python3-pip postgresql postgresql-contrib nginx git

# Create PostgreSQL database and dedicated role
sudo -u postgres psql <<'EOF'
CREATE DATABASE fslab_desk;
CREATE USER fslab_user WITH PASSWORD 'REPLACE_WITH_STRONG_PASSWORD';
ALTER ROLE fslab_user SET client_encoding TO 'utf8';
ALTER ROLE fslab_user SET default_transaction_isolation TO 'read committed';
ALTER ROLE fslab_user SET timezone TO 'UTC';
GRANT ALL PRIVILEGES ON DATABASE fslab_desk TO fslab_user;
\c fslab_desk
GRANT ALL ON SCHEMA public TO fslab_user;
EOF
```

---

## 3. Deploy Code, Directories & Virtual Environment

```bash
sudo mkdir -p /srv/fslab_desk /var/lib/fslab_desk/private_uploads /var/log/fslab_desk
sudo chown -R ubuntu:www-data /srv/fslab_desk /var/lib/fslab_desk /var/log/fslab_desk
sudo chmod 750 /var/lib/fslab_desk/private_uploads

# Upload project from Windows (run on local Windows PowerShell):
# scp -i "C:\Users\pakcomp\Downloads\ssh-key-2026-12-17 (1).key" -r C:\FSLab_Desk\* ubuntu@129.80.245.202:/srv/fslab_desk/

cd /srv/fslab_desk
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

---

## 4. Production `.env` Configuration

```bash
cp /srv/fslab_desk/.env.example /srv/fslab_desk/.env
chmod 600 /srv/fslab_desk/.env
nano /srv/fslab_desk/.env
```

Generate a fresh secret key:
```bash
/srv/fslab_desk/.venv/bin/python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Verify key `.env` entries:
- `DJANGO_DEBUG=False`
- `FSLAB_ENV=production`
- `DJANGO_ALLOWED_HOSTS=desk.faizansoft.site,129.80.245.202`
- `DJANGO_CSRF_TRUSTED_ORIGINS=https://desk.faizansoft.site`
- `DB_ENGINE=postgresql` + matching `DB_NAME`, `DB_USER`, `DB_PASSWORD`
- `PRIVATE_MEDIA_ROOT=/var/lib/fslab_desk/private_uploads`
- `SECURE_SSL_REDIRECT=True`, `SESSION_COOKIE_SECURE=True`, `CSRF_COOKIE_SECURE=True`

---

## 5. Run Migrations, Collect Static & Create Admin User

```bash
cd /srv/fslab_desk
source .venv/bin/activate
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py createsuperuser
```

*(Note: `seed_fslab_demo` intentionally refuses to run when `FSLAB_ENV=production` or `DJANGO_DEBUG=False`.)*

---

## 6. Configure Cloudflare Secondary Account + Origin SSL

1. In your **secondary Cloudflare account**, add an **A Record**:
   - Name: `desk` (or your chosen subdomain)
   - IPv4 Address: `129.80.245.202`
   - Proxy Status: **Proxied (Orange Cloud)**
2. Navigate to **SSL/TLS → Overview** and set encryption mode to **Full (Strict)**.
3. Navigate to **SSL/TLS → Origin Server → Create Certificate**, generate an RSA 15-year Origin Certificate for `desk.faizansoft.site`, and install it on the VPS:

```bash
sudo mkdir -p /etc/ssl/cloudflare
sudo nano /etc/ssl/cloudflare/fslab_desk_origin.pem   # Paste Origin Certificate
sudo nano /etc/ssl/cloudflare/fslab_desk_origin.key   # Paste Private Key
sudo chmod 600 /etc/ssl/cloudflare/fslab_desk_origin.key
```

---

## 7. Enable Gunicorn Systemd Service & Nginx

```bash
sudo cp /srv/fslab_desk/deploy/gunicorn.service /etc/systemd/system/fslab_desk.service
sudo systemctl daemon-reload
sudo systemctl enable --now fslab_desk
sudo systemctl status fslab_desk

sudo cp /srv/fslab_desk/deploy/nginx_fslab_desk.conf /etc/nginx/sites-available/fslab_desk
sudo ln -sf /etc/nginx/sites-available/fslab_desk /etc/nginx/sites-enabled/fslab_desk
sudo nginx -t
sudo systemctl reload nginx
```

Ensure Oracle Cloud Security List + Ubuntu `ufw`/iptables allow inbound `80/tcp` and `443/tcp` (ideally restricting direct origin traffic to Cloudflare IP ranges once DNS propagation is verified).

---

## 8. Daily PostgreSQL Backup (Recommended Cron)

```bash
crontab -e
# Daily encrypted-ready pg_dump at 02:30 UTC (retain 14 days)
30 2 * * * pg_dump -U fslab_user -h 127.0.0.1 fslab_desk | gzip > /var/backups/fslab_desk_$(date +\%F).sql.gz && find /var/backups -name "fslab_desk_*.sql.gz" -mtime +14 -delete
```
