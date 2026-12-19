# Deploying MassAction on a Raspberry Pi

Tested target: Raspberry Pi 4 or 5 on Raspberry Pi OS (Bookworm, 64-bit). Assumes the
user `beaver`; change paths if yours differs. Uses port **8088** so it won't collide
with other services (e.g. something already on 7777).

## 1. Install

```bash
sudo apt update && sudo apt install -y python3-venv git sqlite3
cd ~
git clone git@github.com:<you>/<repo>.git massaction
cd massaction
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env            # set MASSACTION_CHAPTER
.venv/bin/flask --app massaction init-db
.venv/bin/flask --app massaction create-admin
chmod 700 instance
```

## 2. Run it as a service

```bash
sudo cp deploy/massaction.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now massaction
systemctl status massaction          # should be "active (running)"
curl -I http://127.0.0.1:8088/login
```

Logs: `journalctl -u massaction -f`

## 3. HTTPS (required)

Phones only allow install-to-home-screen and offline mode over HTTPS, and login cookies
are HTTPS-only. Pick one:

### Option A — Cloudflare Tunnel (public URL, nothing opened on your router)

Needs a domain on Cloudflare (free plan is fine).

```bash
# install cloudflared for arm64 from Cloudflare's apt repo, then:
cloudflared tunnel login
cloudflared tunnel create massaction
cloudflared tunnel route dns massaction canvass.yourchapter.org
```

`~/.cloudflared/config.yml`:

```yaml
tunnel: massaction
credentials-file: /home/beaver/.cloudflared/<TUNNEL-ID>.json
ingress:
  - hostname: canvass.yourchapter.org
    service: http://127.0.0.1:8088
  - service: http_status:404
```

```bash
sudo cloudflared service install && sudo systemctl enable --now cloudflared
```

Strongly consider adding **Cloudflare Access** (Zero Trust → Access → Applications)
with an email one-time-PIN policy as a second lock in front of the login page.

### Option B — Tailscale (private, only people on your tailnet)

Every volunteer installs Tailscale and joins your tailnet. Then:

```bash
sudo tailscale serve --bg --https=443 http://127.0.0.1:8088
```

The app is at `https://<pi-name>.<tailnet>.ts.net`. Most private, more setup per volunteer.

## 4. Backups

```bash
crontab -e
# add:
15 3 * * * /home/beaver/massaction/scripts/backup.sh >> /home/beaver/massaction/backups/backup.log 2>&1
```

Copy `backups/` off the Pi regularly (encrypted USB drive, or `rclone` to encrypted
cloud storage). An SD card is not a backup — consider booting the Pi from an SSD.

## 5. Load the voter file

1. In the app: **More → Import** → upload the CSV → check the column matches → Import.
2. On the Pi, add map coordinates (free U.S. Census geocoder; sends addresses only):
   ```bash
   cd ~/massaction && .venv/bin/python scripts/geocode.py
   ```
   Roughly 1,000 households per minute. Re-run after each new import — it only does
   addresses still missing coordinates.

## 6. Updating

```bash
cd ~/massaction && git pull
.venv/bin/pip install -r requirements.txt
.venv/bin/flask --app massaction init-db     # adds any new tables/columns; never deletes data
sudo systemctl restart massaction
```

## Security checklist

- [ ] HTTPS only (tunnel or Tailscale); port 8088 is **not** forwarded on your router
- [ ] `instance/` is `chmod 700` and owned by the service user
- [ ] Pi OS auto-updates: `sudo apt install unattended-upgrades`
- [ ] SSH key-only login (`PasswordAuthentication no`)
- [ ] Off-device backups tested by actually restoring one
- [ ] Deactivate volunteer accounts when people leave; review the audit log monthly
