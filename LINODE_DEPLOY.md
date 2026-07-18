# Rachi Algo Console — Linode VPS Deploy (Live Trading Ready)

Your **whitelisted Dhan IP: `69.164.244.18`** (Linode). Deploy this app on that machine to enable LIVE order placement (Dhan will accept requests).

---

## Option A — Docker Compose (Recommended)

### 1. SSH into Linode

```bash
ssh root@69.164.244.18
```

### 2. Install Docker + Compose (one-time)

```bash
curl -fsSL https://get.docker.com | sh
apt install -y docker-compose-plugin
```

### 3. Clone repo

```bash
git clone https://github.com/your-username/rachi-algo-console.git
cd rachi-algo-console
```

### 4. Create `docker-compose.yml` at repo root

```yaml
version: "3.9"
services:
  mongo:
    image: mongo:7
    restart: unless-stopped
    volumes:
      - mongo_data:/data/db

  backend:
    build: ./backend
    restart: unless-stopped
    env_file: ./backend/.env
    environment:
      MONGO_URL: mongodb://mongo:27017
      DB_NAME: rachi_prod
      CORS_ORIGINS: https://app.your-domain.com
    depends_on: [mongo]
    ports: ["8001:8001"]

  frontend:
    build: ./frontend
    restart: unless-stopped
    environment:
      REACT_APP_BACKEND_URL: https://api.your-domain.com
    ports: ["3000:3000"]

  nginx:
    image: nginx:alpine
    restart: unless-stopped
    volumes:
      - ./nginx.conf:/etc/nginx/conf.d/default.conf
      - /etc/letsencrypt:/etc/letsencrypt
    ports: ["80:80", "443:443"]
    depends_on: [backend, frontend]

volumes:
  mongo_data:
```

### 5. Create `backend/Dockerfile`

```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8001"]
```

### 6. Create `frontend/Dockerfile`

```dockerfile
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json yarn.lock ./
RUN yarn install --frozen-lockfile
COPY . .
RUN yarn build

FROM nginx:alpine
COPY --from=build /app/build /usr/share/nginx/html
COPY nginx-spa.conf /etc/nginx/conf.d/default.conf
EXPOSE 3000
```

### 7. Create `nginx.conf` (reverse proxy + TLS)

```nginx
server {
    listen 80;
    server_name app.your-domain.com api.your-domain.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name api.your-domain.com;
    ssl_certificate /etc/letsencrypt/live/your-domain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/your-domain.com/privkey.pem;
    location / { proxy_pass http://backend:8001; proxy_set_header Host $host; }
}

server {
    listen 443 ssl http2;
    server_name app.your-domain.com;
    ssl_certificate /etc/letsencrypt/live/your-domain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/your-domain.com/privkey.pem;
    location / { proxy_pass http://frontend:3000; proxy_set_header Host $host; }
}
```

### 8. Get SSL cert (Let's Encrypt)

```bash
apt install -y certbot
certbot certonly --standalone -d app.your-domain.com -d api.your-domain.com
```

### 9. Update `.env` for production

```bash
# /app/backend/.env
JWT_SECRET="<run: openssl rand -hex 32>"
ADMIN_EMAIL="susheel@rachialgo.com"
ADMIN_PASSWORD="<change-from-Seelu_75@>"
BROKER_CLIENT_ID="1110864931"
BROKER_PIN="456165"
BROKER_TOTP_SECRET="4AWIDHBMVJF3W3AFI3R34N5GB22Z3OWX"
STATIC_IP="69.164.244.18"

# Razorpay (when ready)
RAZORPAY_KEY_ID="rzp_live_xxx"
RAZORPAY_KEY_SECRET="xxx"
RAZORPAY_PLAN_ID="plan_xxx"
RAZORPAY_WEBHOOK_SECRET="xxx"
```

### 10. Launch

```bash
docker compose up -d --build
docker compose logs -f backend  # watch logs
```

### 11. Verify

```bash
# IP match check
curl https://api.your-domain.com/api/broker/runtime-ip
# Expected: {"runtime_ip":"69.164.244.18","matches":true}
```

If `matches: true` → LIVE Dhan orders will be accepted.

---

## Option B — Bare Metal (No Docker)

```bash
# Backend (use systemd service)
cd backend && pip install -r requirements.txt
sudo cp scripts/rachi-backend.service /etc/systemd/system/
sudo systemctl enable --now rachi-backend

# Frontend (build static + serve via Nginx)
cd frontend && yarn install && yarn build
sudo cp -r build/* /var/www/rachi/
sudo cp scripts/nginx-rachi.conf /etc/nginx/sites-enabled/
sudo nginx -s reload
```

---

## Linode-specific Tips

- **Open firewall**: Linode Cloud Manager → Firewalls → add rules for ports 80, 443
- **MongoDB backup**: enable Linode Backups (₹/month) on the volume
- **Telegram alerts on disk full**: add a cron job for `df -h | grep -E "9[0-9]%"` → curl telegram bot
- **Static IP cost**: Linode includes 1 IPv4 free per Nanode
- **Recommended plan**: Linode 4 GB (₹600/mo) — handles ~50 paying users comfortably

---

## DNS Records (at your registrar)

| Type | Name | Value |
|------|------|-------|
| A    | app  | 69.164.244.18 |
| A    | api  | 69.164.244.18 |

After 5 min DNS propagation → `https://app.your-domain.com` will load Rachi Algo Console with LIVE-trading enabled.
