#!/usr/bin/env bash
# Rachi Algo Console — One-command deploy for InterServer/Linode/any VPS
# Run on the VPS (69.164.244.18 — Dhan whitelisted): bash deploy.sh

set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_DIR"

echo "═══════════════════════════════════════════════════"
echo "🚀 Rachi Algo Console — VPS Deploy"
echo "═══════════════════════════════════════════════════"

# 1. Check Docker
if ! command -v docker &> /dev/null; then
    echo "📦 Installing Docker..."
    curl -fsSL https://get.docker.com | sh
fi
if ! docker compose version &> /dev/null; then
    echo "📦 Installing docker-compose-plugin..."
    apt install -y docker-compose-plugin 2>/dev/null || apt install -y docker-compose
fi

# 2. Detect public IP
PUBLIC_IP=$(curl -s https://api.ipify.org 2>/dev/null || echo "unknown")
echo "🌐 Detected public IP: $PUBLIC_IP"

# 3. Read STATIC_IP from .env
STATIC_IP=$(grep "^STATIC_IP=" backend/.env 2>/dev/null | cut -d'"' -f2)
if [ "$PUBLIC_IP" != "$STATIC_IP" ]; then
    echo "⚠️  WARNING: VPS public IP ($PUBLIC_IP) does NOT match whitelisted STATIC_IP ($STATIC_IP)"
    echo "    Live Dhan orders will be REJECTED with DH-905. Update STATIC_IP in backend/.env or whitelist this IP at web.dhan.co"
else
    echo "✅ Public IP matches whitelisted IP — LIVE trading ready"
fi

# 4. Set frontend backend URL
read -p "🔧 Public backend URL [default: http://${PUBLIC_IP}:8001]: " PUBLIC_BACKEND_URL
PUBLIC_BACKEND_URL=${PUBLIC_BACKEND_URL:-"http://${PUBLIC_IP}:8001"}
export PUBLIC_BACKEND_URL

# 5. Generate JWT secret if missing
if ! grep -q "^JWT_SECRET=" backend/.env || grep -q "change-me" backend/.env; then
    NEW_SECRET=$(openssl rand -hex 32)
    sed -i.bak "s|^JWT_SECRET=.*|JWT_SECRET=\"$NEW_SECRET\"|" backend/.env
    echo "🔐 Generated new JWT_SECRET"
fi

# 6. Build + start
echo ""
echo "🧹 Cleaning up any old containers (data volumes are preserved)..."
docker compose down --remove-orphans 2>/dev/null || true
# Belt-and-suspenders: force remove if named containers are still hanging around
for c in rachi-mongo rachi-backend rachi-frontend; do
    docker rm -f "$c" 2>/dev/null || true
done

echo ""
echo "🏗️  Building containers (first time: 5-8 min, subsequent: 30s)..."
docker compose up -d --build

# 7. Wait for backend health
echo ""
echo "⏳ Waiting for backend to come up..."
for i in {1..30}; do
    if curl -sf http://localhost:8001/api/health >/dev/null 2>&1; then
        echo "✅ Backend healthy"
        break
    fi
    sleep 2
done

# 8. Verify IP match through the app
echo ""
echo "🔍 Verifying IP match via app..."
RESULT=$(curl -s http://localhost:8001/api/broker/runtime-ip)
echo "   $RESULT"
if echo "$RESULT" | grep -q '"matches":true'; then
    echo "✅✅✅ IP MATCHES — LIVE trading is ready!"
else
    echo "⚠️  IP mismatch — only PAPER mode will work safely"
fi

# 9. Print URLs
echo ""
echo "═══════════════════════════════════════════════════"
echo "🎉 Deployment Complete"
echo "═══════════════════════════════════════════════════"
echo ""
echo "  Frontend:  http://${PUBLIC_IP}:3000"
echo "  Backend:   http://${PUBLIC_IP}:8001/api/"
echo "  Admin:     susheel@rachialgo.com / Seelu_75@"
echo ""
echo "  Logs:      docker compose logs -f backend"
echo "  Stop:      docker compose down"
echo "  Restart:   docker compose restart"
echo ""
echo "  Next: Open http://${PUBLIC_IP}:3000 in browser, login, click"
echo "        'Auto-Generate Token (TOTP)' to refresh Dhan access token"
echo ""
