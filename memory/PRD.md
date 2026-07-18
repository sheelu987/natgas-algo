# Rachi Algo Console — PRD

## Original Problem Statement
> Dhan API algo trading interface with multi-tenant SaaS — anyone can buy ₹1000/month, enter own Dhan credentials, trade NIFTY/BANKNIFTY/SENSEX/MCX/stocks options simultaneously. Mobile-friendly (Android + iOS).

## Architecture
- **Backend**: FastAPI + Motor + httpx + pyotp + bcrypt + PyJWT + cryptography (Fernet) + Razorpay
- **Frontend**: React + shadcn/ui + Tailwind CSS, mobile-responsive, PWA-installable
- **Multi-tenancy**: every doc has `user_id`. JWT (Bearer) + httpOnly cookie auth. Subscription gate on protected endpoints.


## Implemented (Iter 8) — Pre-Live Bug-Fix Pass [2026-06-24]
- [x] **NIFTY vs FINNIFTY symbol resolution bug FIXED** in `/app/backend/services/scrip_master.py`
  - Earlier code used `underlying in sym` (substring) → "NIFTY" matched "FINNIFTY"/"MIDCPNIFTY"/"BANKNIFTY"
  - Now uses **strict exact-match** against `UNDERLYING_SYMBOL`, `SM_SYMBOL_NAME`, `SYMBOL_NAME`, `UNDERLYING`
- [x] **MCX commodity spot-LTP fallback added** (`ScripMaster.find_nearest_future`)
  - For NATURALGAS / CRUDEOIL etc. there is no IDX spot — now auto-selects nearest FUTCOM expiry to derive ATM
  - `scrip_resolve` in `server.py` uses this when `spot_security_id` is empty
- [x] **Made-with-Emergent badge removed** from `/app/frontend/public/index.html` (production Docker build will drop it automatically on next `./deploy.sh`)
- [x] **20 pytest tests added** at `/app/backend/tests/test_scrip_master.py` & `test_strategy_math.py` — all PASS
  - NIFTY/FINNIFTY/MIDCPNIFTY/BANKNIFTY exact-match
  - Nearest-future fallback for NATURALGAS & CRUDEOIL (skips expired)
  - 25/25/50% & EQUAL qty split, T1/T2/T3 math, SL math, NATGAS lot math


## Implemented (Iter 1–4)
### Iter 7 (Native Payments)
- [x] **`capacitor-razorpay`** plugin installed (v1.3.0) — wraps Razorpay native iOS/Android SDKs
- [x] **`@capacitor/browser`** plugin for fallback hosted-page checkout
- [x] **PaywallPage** auto-detects platform (`Capacitor.isNativePlatform()`) and routes:
  - Native → `Checkout.open()` with subscription_id (Razorpay native SDK)
  - Web → `window.Razorpay()` JS Checkout
  - Fallback → external browser via `@capacitor/browser`
- [x] All 5 native plugins (razorpay, browser, app, splash-screen, status-bar) synced to both Android & iOS projects
- [x] Build guide updated with native Razorpay setup notes (test card, pod install, etc.)

### Iter 6 (Capacitor — Native Apps)
- [x] **Capacitor 7.6** integrated: appId=`co.rachialgo.app`, appName="Rachi Algo Console"
- [x] **Android** native project at `/app/frontend/android/` (open in Android Studio)
- [x] **iOS** native project at `/app/frontend/ios/` (open in Xcode on macOS)
- [x] Splash screen (1.5s, amber spinner on black) + StatusBar plugins configured
- [x] yarn scripts: `cap:sync`, `cap:android`, `cap:ios`, `cap:android:build`, `cap:android:debug`
- [x] Full release guide at `/app/CAPACITOR_BUILD.md` (signing, store upload, version bumps, troubleshooting)
- [x] `.gitignore` updated for android/ios build artifacts + key.properties

### Iter 5 (Onboarding)
- [x] **3-step setup wizard** auto-opens on first login (data-testid="setup-wizard")
  - Step 1: Dhan creds (Client ID, Access Token, PIN, TOTP optional) → saves + validates
  - Step 2: Telegram bot setup → saves + tests delivery
  - Step 3: First strategy preset (NIFTY/BANKNIFTY/SENSEX/MCX × CE/PE × ATM/OTM/ITM) → saves DRAFT
- [x] Sparkles icon in topbar opens wizard anytime
- [x] localStorage `rachi_wizard_dismissed` flag prevents re-showing
- [x] Skippable from any step
- [x] Mobile-responsive

### Iter 4 (Multi-tenant SaaS)
- [x] **Auth** — JWT + bcrypt, signup/login/logout, /auth/me
- [x] **Per-tenant data** — every BrokerConfig/Strategy/TradeLog has user_id; isolation enforced
- [x] **7-day free trial** auto-activated on signup
- [x] **Razorpay subscription** integration — /billing/subscribe creates subscription, /billing/webhook (HMAC SHA256 verified) marks user paid until current_end
- [x] **Admin role** — auto-seeded from ADMIN_EMAIL/PASSWORD env, lifetime sub
- [x] `/api/admin/stats` — total users, active subscribers, MRR, user list
- [x] **Multi-strategy parallel** — `/api/strategy/deploy-all` deploys all DRAFT strategies for a user (NIFTY+BANKNIFTY+SENSEX simultaneously)
- [x] **Daily MTM Telegram summary** at 15:30 IST per user
- [x] **PWA** — manifest.json, service worker (sw.js), 192/512 icons, apple-touch-icon, "Add to Home Screen" works on iOS/Android
- [x] **Mobile-responsive** — col-span-12 → 1 below `lg`, all grids cascade to 1/2 col on small screens
- [x] AuthPage + PaywallPage + Console
- [x] Razorpay Checkout.js injected for one-tap payment
- [x] Migration: legacy single-tenant Dhan creds auto-attached to admin user on first run

### Iter 3 (Automation + Security)
- [x] AlgoScheduler (5s loop): re-entry poller + time scheduler (HH:MM IST entry/exit)
- [x] Telegram alerts on every deploy/re-entry/auto-action
- [x] Fernet at-rest encryption of access_token/PIN/TOTP/Telegram-bot-token
- [x] entry_time/exit_time fields, ⏰ Schedule button

### Iter 2 (Real Dhan integration)
- [x] TOTP auto-token (`pyotp` → /generateAccessToken)
- [x] Static IP mismatch detection
- [x] Funds widget, spot LTP fallback via /charts/historical

### Iter 1 (MVP)
- [x] Dhan v2 Super Order, Scrip Master (~230k rows), strike resolution, T1/T2/T3 split, paper/live, kill switch

## Validated
- Backend tests: **22/22 PASSED** (iter 4 covers auth, billing, admin, multi-tenancy isolation, gating)
- Frontend: AuthPage + PaywallPage + Console all rendering, mobile overflow fixed
- Real Dhan: Susheel's account migrated, auto-token rotation works, paper deploy generates 3 super orders

## Pending Setup (User Action Required)
1. **Razorpay keys** — add to `/app/backend/.env`:
   - `RAZORPAY_KEY_ID=rzp_live_xxx`
   - `RAZORPAY_KEY_SECRET=xxx`
   - `RAZORPAY_PLAN_ID=plan_xxx` (or leave blank — auto-creates ₹1000/mo plan)
   - `RAZORPAY_WEBHOOK_SECRET=xxx`
   - Create webhook in Razorpay dashboard pointing to `<FRONTEND_URL>/api/billing/webhook` with events: `subscription.activated`, `subscription.charged`, `subscription.cancelled`
2. **Customer signup** — share signup URL; users register, enter own Dhan creds, pay after trial
3. **Static IP whitelist** for live trading — each customer must run from their own whitelisted IP (or deploy this app on an IP they whitelist on Dhan)

## Backlog
- **P1**: Login rate-limit (5 attempts/min)
- **P1**: Stronger JWT_SECRET (currently placeholder)
- **P1**: Scheduler N-user query optimization (currently iterates all users every 5s)
- **P2**: WebSocket live LTP feed
- **P2**: Capacitor wrap for native iOS/Android apps
- **P2**: Admin dashboard frontend page (currently API-only)
- **P2**: Refer-a-friend / referral commission

## Test Coverage
- Iter 1: 16/16, Iter 2: 15/15, Iter 3: 12/12, Iter 4: 22/22 = **65/65 backend tests PASSED**
