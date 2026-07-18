import { useEffect, useState, useCallback, useMemo } from "react";
import axios from "axios";
import { Toaster, toast } from "sonner";
import { useAuth, API } from "@/lib/auth";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Card } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import { Eye, EyeOff, Rocket, Power, RefreshCw, Trash2, Save, Activity, TrendingUp, Shield, Zap, LogOut, Sparkles } from "lucide-react";
import { SetupWizard } from "@/pages/SetupWizard";

const SECTION = "rounded-lg border border-zinc-800 bg-zinc-950/60 p-6";
const HDR = "text-[11px] uppercase tracking-[0.2em] text-amber-500/90 font-mono mb-4 flex items-center gap-2";
const FIELD_LABEL = "text-[10px] uppercase tracking-[0.18em] text-zinc-500 font-mono";

const DEFAULT_STRATEGY = {
  name: "Intraday Algo",
  exchange: "NSE",
  exchange_segment: "NSE_FNO",
  symbol: "BANKNIFTY",
  instrument_family: "Option",
  side: "BUY",
  option_type: "CE",
  moneyness: "ATM",
  strike_selection: "AUTO",
  manual_strike: 0,
  expiry_type: "CURRENT",
  lot_size: 0,
  quantity: 1,
  entry_type: "LIMIT",
  entry_price: 120,
  limit_price: 119,
  sl_points: 2,
  target_gap: 10,
  t1: 0,
  t2: 0,
  t3: 0,
  t1_qty_pct: 25,
  t2_qty_pct: 25,
  t3_qty_pct: 50,
  trailing_sl: 0,
  strategy_mtm_sl: 0,
  strategy_mtm_target: 0,
  re_entry_on_sl: true,
  re_entry_on_target: false,
  max_reentries: 5,
  reentry_count: 0,
  reentry_grace_seconds: 0,
  entry_filter: "NONE",
  qty_split_mode: "PERCENT",
  entry_time: "",
  exit_time: "",
  product_type: "INTRADAY",
  status: "DRAFT",
};

function StatusPill({ label, value, tone = "zinc" }) {
  const tones = {
    green: "bg-emerald-950 text-emerald-400 border-emerald-900",
    red: "bg-rose-950 text-rose-400 border-rose-900",
    amber: "bg-amber-950 text-amber-400 border-amber-900",
    zinc: "bg-zinc-900 text-zinc-300 border-zinc-800",
  };
  return (
    <span className={`px-2.5 py-1 text-[10px] font-mono uppercase tracking-wider rounded border ${tones[tone]}`} data-testid={`pill-${label.toLowerCase().replace(/\s/g,'-')}`}>
      <span className="opacity-60 mr-1.5">{label}</span>
      <span>{value}</span>
    </span>
  );
}

function Field({ label, children, span = 1 }) {
  return (
    <div className={`flex flex-col gap-1.5 col-span-${span}`}>
      <Label className={FIELD_LABEL}>{label}</Label>
      {children}
    </div>
  );
}

export default function Console() {
  const { user, logout } = useAuth();
  const [showWizard, setShowWizard] = useState(false);
  const [broker, setBroker] = useState({
    broker: "dhan",
    dhan_client_id: "",
    access_token: "",
    totp_secret: "",
    broker_pin: "",
    consumer_key: "",
    consumer_secret: "",
    mode: "PAPER",
    auto_square_off: "15:15",
    max_loss: -5000,
    max_profit: 10000,
    kill_switch: false,
    telegram_bot_token: "",
    telegram_chat_id: "",
    telegram_enabled: false,
  });
  const [publicCfg, setPublicCfg] = useState({ app_name: "Dhan Algo Console", static_ip: "", secondary_static_ip: "", auto_square_off: "15:15", max_orders_per_second: 10 });
  const [show, setShow] = useState({ token: false, secret: false, pin: false, totp: false });
  const [strategy, setStrategy] = useState(DEFAULT_STRATEGY);
  const [resolution, setResolution] = useState(null);
  const [validation, setValidation] = useState(null);
  const [logs, setLogs] = useState([]);
  const [orders, setOrders] = useState([]);
  const [positions, setPositions] = useState([]);
  const [funds, setFunds] = useState(null);
  const [runtimeIp, setRuntimeIp] = useState(null);
  const [symbols, setSymbols] = useState({});
  const [loading, setLoading] = useState({ resolve: false, deploy: false, validate: false });

  // Memoized filtered symbols by exchange to avoid re-computation on every render
  const symbolsForExchange = useMemo(() => {
    return Object.keys(symbols).filter((k) => symbols[k].exchange === strategy.exchange);
  }, [symbols, strategy.exchange]);

  const refresh = useCallback(async () => {
    try {
      const [b, s, l, o, p, pc, ip, fnd] = await Promise.all([
        axios.get(`${API}/broker/config`),
        axios.get(`${API}/scrip/symbols`),
        axios.get(`${API}/logs?limit=50`),
        axios.get(`${API}/orders`).catch(() => ({ data: { orders: [] } })),
        axios.get(`${API}/positions`).catch(() => ({ data: { positions: [] } })),
        axios.get(`${API}/config/public`).catch(() => ({ data: {} })),
        axios.get(`${API}/broker/runtime-ip`).catch(() => ({ data: {} })),
        axios.get(`${API}/funds`).catch(() => ({ data: { funds: null } })),
      ]);
      setBroker((prev) => ({ ...prev, ...b.data }));
      setSymbols(s.data.symbols || {});
      setLogs(l.data || []);
      setOrders(o.data.orders || []);
      setPositions(p.data.positions || []);
      setRuntimeIp(ip.data || null);
      setFunds(fnd.data?.funds || null);
      if (pc.data?.app_name) setPublicCfg(pc.data);
      document.title = pc.data?.app_name || "Dhan Algo Console";
    } catch (e) {
      // Production-safe logging - could be replaced with proper error tracking service
      // eslint-disable-next-line no-console
      console.error(e);
    }
  }, []);

  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 15000);
    return () => clearInterval(t);
  }, [refresh]);

  // Auto-open wizard for first-time users (no broker config + no strategies + flag not set)
  useEffect(() => {
    const dismissed = localStorage.getItem("rachi_wizard_dismissed");
    if (dismissed) return;
    if (broker.dhan_client_id) return; // already configured
    // small delay to let initial refresh settle
    const t = setTimeout(() => setShowWizard(true), 500);
    return () => clearTimeout(t);
  }, [broker.dhan_client_id]);

  const applyCreds = async () => {
    setLoading((x) => ({ ...x, validate: true }));
    try {
      await axios.post(`${API}/broker/config`, broker);
      const v = await axios.post(`${API}/broker/validate`);
      setValidation(v.data);
      if (v.data.valid) toast.success("Credentials validated. Engine ready.");
      else toast.error("Token validation failed. Check credentials.");
      refresh();
    } catch (e) {
      toast.error("Save failed: " + e.message);
    } finally {
      setLoading((x) => ({ ...x, validate: false }));
    }
  };

  const autoToken = async () => {
    setLoading((x) => ({ ...x, validate: true }));
    try {
      const r = await axios.post(`${API}/broker/auto-token`);
      toast.success(`Token refreshed · expires ${r.data.expiryTime || "—"}`);
      refresh();
    } catch (e) {
      toast.error("Auto-token failed: " + (e.response?.data?.detail || e.message));
    } finally {
      setLoading((x) => ({ ...x, validate: false }));
    }
  };


  const resolveScrip = async () => {
    setLoading((x) => ({ ...x, resolve: true }));
    try {
      const r = await axios.get(`${API}/scrip/resolve`, {
        params: {
          symbol: strategy.symbol,
          instrument_family: strategy.instrument_family,
          option_type: strategy.option_type,
          moneyness: strategy.moneyness,
          expiry_type: strategy.expiry_type,
          manual_strike: strategy.manual_strike,
          strike_selection: strategy.strike_selection,
        },
      });
      setResolution(r.data);
      if (r.data.lot_size) setStrategy((s) => ({ ...s, lot_size: r.data.lot_size }));
      if (!r.data.security_id) {
        toast.warning("Resolve incomplete — no security_id. Validate token for live LTP or pick MANUAL strike.");
      } else if (!r.data.spot_ltp && r.data.available_strikes?.length) {
        // Fallback path — middle strike picked from option chain
        toast.success(`Auto-picked middle strike ${r.data.strike} · ${r.data.trading_symbol || "contract"} (LTP unavailable — verify strike before deploy)`);
      } else {
        toast.success(`Resolved: ${r.data.trading_symbol || "contract"} · strike ${r.data.strike}`);
      }
    } catch (e) {
      toast.error("Resolve failed: " + (e.response?.data?.detail || e.message));
    } finally {
      setLoading((x) => ({ ...x, resolve: false }));
    }
  };

  // Auto-fill T1/T2/T3 targets from entry_price + target_gap
  const autoTarget = (n) => {
    const ep = Number(strategy.entry_price || 0);
    const gap = Number(strategy.target_gap || 0);
    if (!ep || !gap) return 0;
    const delta = n * gap;
    return strategy.side === "SELL"
      ? Number((ep - delta).toFixed(2))
      : Number((ep + delta).toFixed(2));
  };
  const t1Effective = strategy.t1 || autoTarget(1);
  const t2Effective = strategy.t2 || autoTarget(2);
  const t3Effective = strategy.t3 || autoTarget(3);

  const resetReentry = async () => {
    if (!strategy.id || strategy.id.startsWith("draft-")) {
      toast.error("Save the strategy first before resetting re-entries.");
      return;
    }
    try {
      await axios.post(`${API}/strategy/${strategy.id}/reset-reentry`);
      setStrategy((s) => ({ ...s, reentry_count: 0 }));
      toast.success("Re-entry counter reset to 0");
    } catch (e) {
      toast.error("Reset failed: " + (e.response?.data?.detail || e.message));
    }
  };

  const toggleMode = async (toLive) => {
    const newMode = toLive ? "LIVE" : "PAPER";
    // optimistic UI
    setBroker((b) => ({ ...b, mode: newMode }));
    try {
      // persist to backend immediately so refresh() doesn't revert it
      await axios.post(`${API}/broker/config`, { ...broker, mode: newMode });
      toast.success(`Mode switched to ${newMode}${newMode === "LIVE" ? " — real orders WILL be placed" : " — simulation only"}`);
    } catch (e) {
      // rollback on failure
      setBroker((b) => ({ ...b, mode: toLive ? "PAPER" : "LIVE" }));
      toast.error("Failed to switch mode: " + (e.response?.data?.detail || e.message));
    }
  };

  const deploy = async () => {
    if (broker.kill_switch) {
      toast.error("Kill switch is ON. Release it first (Broker → Kill Switch button) before deploying.");
      return;
    }
    if (broker.mode !== "LIVE") {
      const ok = window.confirm(
        "Mode is PAPER. Orders will be simulated (no real money). Continue?\n\nClick CANCEL to switch to LIVE mode first."
      );
      if (!ok) return;
    }
    setLoading((x) => ({ ...x, deploy: true }));
    try {
      const saved = await axios.post(`${API}/strategy`, strategy);
      const d = await axios.post(`${API}/strategy/${saved.data.id}/deploy`);
      setStrategy(saved.data);
      toast.success(`${broker.mode} deploy: ${d.data.status} · ${d.data.orders.length} legs`);
      refresh();
    } catch (e) {
      toast.error("Deploy failed: " + (e.response?.data?.detail || e.message));
    } finally {
      setLoading((x) => ({ ...x, deploy: false }));
    }
  };

  const testTelegram = async () => {
    try {
      await axios.post(`${API}/broker/config`, broker);
      const r = await axios.post(`${API}/telegram/test`);
      if (r.data.ok) toast.success("Telegram alert delivered");
      else toast.error("Telegram failed: " + JSON.stringify(r.data.data).slice(0, 80));
    } catch (e) {
      toast.error("Telegram test failed: " + (e.response?.data?.detail || e.message));
    }
  };

  const killSwitch = async () => {
    try {
      const r = await axios.post(`${API}/broker/kill-switch?enable=${!broker.kill_switch}`);
      setBroker((b) => ({ ...b, kill_switch: r.data.kill_switch }));
      toast[r.data.kill_switch ? "error" : "success"](
        r.data.kill_switch ? "KILL SWITCH engaged" : "Kill switch released"
      );
      refresh();
    } catch (e) {
      toast.error(e.message);
    }
  };

  const clearLogs = async () => {
    await axios.delete(`${API}/logs`);
    toast.success("Logs cleared");
    refresh();
  };

  const tokenOk = validation?.valid === true;
  const tokenSet = !!broker.access_token;
  const modeTone = broker.mode === "LIVE" ? "red" : "amber";
  const tokenLabel = tokenOk ? "VALID" : tokenSet ? (validation?.valid === false ? "INVALID" : "SET") : "NONE";
  const tokenTone = tokenOk ? "green" : tokenSet ? "amber" : "red";

  return (
    <div className="min-h-screen bg-black text-zinc-100 font-sans overflow-x-hidden" data-testid="app-root">
      <Toaster theme="dark" position="top-right" richColors />
      {showWizard && (
        <SetupWizard
          onComplete={() => { setShowWizard(false); localStorage.setItem("rachi_wizard_dismissed", "1"); refresh(); }}
          onSkip={() => { setShowWizard(false); localStorage.setItem("rachi_wizard_dismissed", "1"); }}
        />
      )}
      {/* Top bar */}
      <div className="sticky top-0 z-30 border-b border-zinc-900 bg-black/90 backdrop-blur">
        <div className="px-4 sm:px-6 py-3 flex items-center justify-between gap-2 flex-wrap">
          <div className="flex items-center gap-3 min-w-0">
            <div className="h-8 w-8 shrink-0 rounded bg-gradient-to-br from-amber-400 to-orange-600 grid place-items-center font-black text-black">D</div>
            <div className="min-w-0">
              <div className="text-base sm:text-lg font-bold tracking-tight truncate">{publicCfg.app_name}</div>
              <div className="hidden sm:block text-[10px] text-zinc-500 font-mono uppercase tracking-widest">NSE · BSE · MCX · Super Orders</div>
            </div>
          </div>
          <div className="flex items-center gap-1.5 sm:gap-2 flex-wrap justify-end">
            <StatusPill label="Mode" value={broker.mode} tone={modeTone} />
            <StatusPill label="Token" value={tokenLabel} tone={tokenTone} />
            <StatusPill label="Kill" value={broker.kill_switch ? "ON" : "OFF"} tone={broker.kill_switch ? "red" : "green"} />
            <Button variant="ghost" size="sm" onClick={refresh} data-testid="refresh-btn" className="text-zinc-400"><RefreshCw className="h-4 w-4" /></Button>
            <Button variant="ghost" size="sm" onClick={() => setShowWizard(true)} data-testid="open-wizard-btn" className="text-amber-400" title="Setup Wizard"><Sparkles className="h-4 w-4" /></Button>
            <div className="hidden sm:flex items-center gap-1 ml-2 pl-3 border-l border-zinc-800">
              <span className="text-xs font-mono text-zinc-400 truncate max-w-[140px]" data-testid="user-email">{user?.email}</span>
              <Button onClick={logout} variant="ghost" size="sm" className="text-zinc-400" data-testid="logout-btn"><LogOut className="h-4 w-4" /></Button>
            </div>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 lg:gap-6 p-4 lg:p-6">
        {/* Static IP info banner — visible in both modes */}
        {runtimeIp && !runtimeIp.matches && runtimeIp.whitelisted_primary && (
          <div className={`lg:col-span-12 rounded-lg px-4 py-3 text-[11px] sm:text-xs font-mono flex items-start gap-3 break-words ${broker.mode === "LIVE" ? "bg-rose-950/60 border border-rose-900 text-rose-300" : "bg-amber-950/40 border border-amber-900/60 text-amber-300"}`} data-testid="ip-warning">
            <Shield className={`h-4 w-4 ${broker.mode === "LIVE" ? "text-rose-400" : "text-amber-400"}`} />
            <span>
              <strong className={broker.mode === "LIVE" ? "text-rose-200" : "text-amber-200"}>STATIC IP {broker.mode === "LIVE" ? "MISMATCH" : "NOTICE"}</strong>
              {" · "}Pod IP <code className="text-zinc-200">{runtimeIp.runtime_ip}</code> ≠ Whitelisted <code className="text-zinc-200">{runtimeIp.whitelisted_primary}</code>.
              {broker.mode === "LIVE" ? " Live orders WILL be rejected (DH-905). " : " Switching to LIVE will fail until IPs match. "}
              Either run from your whitelisted machine or update at web.dhan.co → Static IP.
            </span>
          </div>
        )}
        {funds && (
          <div className="lg:col-span-12 grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2 sm:gap-3 text-xs font-mono">
            <div className="bg-zinc-950 border border-zinc-800 rounded px-3 py-2"><div className="text-[9px] text-zinc-500 uppercase">Available</div><div className="text-emerald-400 text-base" data-testid="funds-available">₹{funds.availabelBalance?.toFixed(2) ?? "—"}</div></div>
            <div className="bg-zinc-950 border border-zinc-800 rounded px-3 py-2"><div className="text-[9px] text-zinc-500 uppercase">SOD Limit</div><div className="text-zinc-200 text-base">₹{funds.sodLimit?.toFixed(2) ?? "—"}</div></div>
            <div className="bg-zinc-950 border border-zinc-800 rounded px-3 py-2"><div className="text-[9px] text-zinc-500 uppercase">Utilized</div><div className="text-amber-400 text-base">₹{funds.utilizedAmount?.toFixed(2) ?? "—"}</div></div>
            <div className="bg-zinc-950 border border-zinc-800 rounded px-3 py-2"><div className="text-[9px] text-zinc-500 uppercase">Withdrawable</div><div className="text-zinc-200 text-base">₹{funds.withdrawableBalance?.toFixed(2) ?? "—"}</div></div>
            <div className="bg-zinc-950 border border-zinc-800 rounded px-3 py-2"><div className="text-[9px] text-zinc-500 uppercase">Client</div><div className="text-zinc-300 text-base truncate">{funds.dhanClientId}</div></div>
          </div>
        )}
        {/* Sidebar */}
        <aside className="lg:col-span-3 space-y-4 order-2 lg:order-1">
          <Card className="bg-zinc-950/80 border-zinc-800 p-5">
            <div className={HDR}><Shield className="h-3 w-3" /> Broker Credentials</div>
            <div className="space-y-3">
              <Field label="Broker"><Input value="dhan" disabled className="bg-zinc-900 border-zinc-800 text-zinc-400 font-mono" /></Field>
              <Field label="Dhan Client ID">
                <Input data-testid="input-client-id" value={broker.dhan_client_id} onChange={(e) => setBroker({ ...broker, dhan_client_id: e.target.value })} className="bg-zinc-900 border-zinc-800 font-mono" />
              </Field>
              <Field label="Access Token (JWT)">
                <div className="relative">
                  <Input data-testid="input-access-token" type={show.token ? "text" : "password"} value={broker.access_token} onChange={(e) => setBroker({ ...broker, access_token: e.target.value })} className="bg-zinc-900 border-zinc-800 font-mono pr-9" />
                  <button onClick={() => setShow({ ...show, token: !show.token })} className="absolute right-2 top-1/2 -translate-y-1/2 text-zinc-500">{show.token ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}</button>
                </div>
              </Field>
              <Field label="Broker PIN (6-digit)">
                <Input data-testid="input-pin" type={show.pin ? "text" : "password"} value={broker.broker_pin} onChange={(e) => setBroker({ ...broker, broker_pin: e.target.value })} className="bg-zinc-900 border-zinc-800 font-mono" />
              </Field>
              <Field label="TOTP Secret (optional)">
                <Input data-testid="input-totp" type={show.totp ? "text" : "password"} value={broker.totp_secret} onChange={(e) => setBroker({ ...broker, totp_secret: e.target.value })} className="bg-zinc-900 border-zinc-800 font-mono" />
              </Field>
              <Button onClick={applyCreds} disabled={loading.validate} className="w-full bg-amber-500 hover:bg-amber-400 text-black font-bold" data-testid="apply-credentials-btn">
                {loading.validate ? "Validating…" : "Apply Credentials & Validate"}
              </Button>
              <Button onClick={autoToken} disabled={loading.validate} variant="outline" className="w-full border-emerald-700 text-emerald-400 hover:bg-emerald-950" data-testid="auto-token-btn">
                <Zap className="h-4 w-4 mr-2" /> Auto-Generate Token (TOTP)
              </Button>
              {validation && (
                <div className={`text-[11px] font-mono px-3 py-2 rounded border ${validation.valid ? "border-emerald-900 bg-emerald-950/50 text-emerald-300" : "border-rose-900 bg-rose-950/50 text-rose-300"}`}>
                  {validation.valid ? `OK · ${validation.profile?.dhanClientName || "Validated"}` : "Token validation failed"}
                </div>
              )}
            </div>
          </Card>

          <Card className="bg-zinc-950/80 border-zinc-800 p-5">
            <div className={HDR}><Zap className="h-3 w-3" /> Execution Mode</div>
            <div className="flex items-center justify-between bg-zinc-900 rounded px-3 py-2 mb-3">
              <div className="text-sm font-mono">{broker.mode === "LIVE" ? "🔴 Live" : "📝 Paper"}</div>
              <Switch data-testid="mode-toggle" checked={broker.mode === "LIVE"} onCheckedChange={toggleMode} />
            </div>
            <Field label="Auto Square-off"><Input value={broker.auto_square_off} onChange={(e) => setBroker({ ...broker, auto_square_off: e.target.value })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
            <div className="grid grid-cols-2 gap-2 mt-3">
              <Field label="Max Loss (₹)"><Input type="number" value={broker.max_loss} onChange={(e) => setBroker({ ...broker, max_loss: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
              <Field label="Max Profit (₹)"><Input type="number" value={broker.max_profit} onChange={(e) => setBroker({ ...broker, max_profit: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
            </div>
            <Button onClick={killSwitch} data-testid="kill-switch-btn" className={`w-full mt-4 font-bold ${broker.kill_switch ? "bg-emerald-600 hover:bg-emerald-500" : "bg-rose-600 hover:bg-rose-500"}`}>
              <Power className="h-4 w-4 mr-2" /> {broker.kill_switch ? "Release Kill Switch" : "Trigger Kill Switch"}
            </Button>
          </Card>

          {/* Telegram Alerts */}
          <Card className="bg-zinc-950/80 border-zinc-800 p-5">
            <div className={HDR}>📢 Telegram Alerts</div>
            <div className="space-y-3">
              <Field label="Bot Token">
                <Input data-testid="input-tg-token" type={show.tgtoken ? "text" : "password"} value={broker.telegram_bot_token} onChange={(e) => setBroker({ ...broker, telegram_bot_token: e.target.value })} placeholder="123456:ABC..." className="bg-zinc-900 border-zinc-800 font-mono" />
              </Field>
              <Field label="Chat ID">
                <Input data-testid="input-tg-chat" value={broker.telegram_chat_id} onChange={(e) => setBroker({ ...broker, telegram_chat_id: e.target.value })} placeholder="123456789" className="bg-zinc-900 border-zinc-800 font-mono" />
              </Field>
              <div className="flex items-center gap-3 bg-zinc-900 rounded px-3 py-2">
                <Switch data-testid="toggle-tg-enabled" checked={broker.telegram_enabled} onCheckedChange={(v) => setBroker({ ...broker, telegram_enabled: v })} />
                <div className="text-xs font-mono">Enable alerts</div>
              </div>
              <Button onClick={testTelegram} data-testid="tg-test-btn" variant="outline" className="w-full border-sky-700 text-sky-400 hover:bg-sky-950">
                Send Test Alert
              </Button>
              <div className="text-[10px] text-zinc-500 font-mono">Get token from @BotFather. Chat ID: msg @userinfobot.</div>
            </div>
          </Card>
        </aside>

        {/* Main */}
        <main className="col-span-9 space-y-5">
          {/* Setup */}
          <section className={SECTION} data-testid="section-setup">
            <div className={HDR}><TrendingUp className="h-3 w-3" /> Antigravity Setup</div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 lg:gap-4">
              <Field label="Exchange">
                <Select value={strategy.exchange} onValueChange={(v) => setStrategy({ ...strategy, exchange: v, exchange_segment: v === "BSE" ? "BSE_FNO" : v === "MCX" ? "MCX_COMM" : "NSE_FNO" })}>
                  <SelectTrigger data-testid="select-exchange" className="bg-zinc-900 border-zinc-800"><SelectValue /></SelectTrigger>
                  <SelectContent><SelectItem value="NSE">NSE</SelectItem><SelectItem value="BSE">BSE</SelectItem><SelectItem value="MCX">MCX</SelectItem></SelectContent>
                </Select>
              </Field>
              <Field label="Symbol">
                <Select value={strategy.symbol} onValueChange={(v) => setStrategy({ ...strategy, symbol: v })}>
                  <SelectTrigger data-testid="select-symbol" className="bg-zinc-900 border-zinc-800"><SelectValue /></SelectTrigger>
                  <SelectContent className="max-h-80">
                    {symbolsForExchange.map((s) => (
                      <SelectItem key={s} value={s}>{s}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </Field>
              <Field label="Side">
                <Select value={strategy.side} onValueChange={(v) => setStrategy({ ...strategy, side: v })}>
                  <SelectTrigger data-testid="select-side" className="bg-zinc-900 border-zinc-800"><SelectValue /></SelectTrigger>
                  <SelectContent><SelectItem value="BUY">BUY</SelectItem><SelectItem value="SELL">SELL</SelectItem></SelectContent>
                </Select>
              </Field>
              <Field label="Product">
                <Select value={strategy.product_type} onValueChange={(v) => setStrategy({ ...strategy, product_type: v })}>
                  <SelectTrigger className="bg-zinc-900 border-zinc-800"><SelectValue /></SelectTrigger>
                  <SelectContent><SelectItem value="INTRADAY">INTRADAY</SelectItem><SelectItem value="MARGIN">MARGIN</SelectItem><SelectItem value="CNC">CNC</SelectItem><SelectItem value="MTF">MTF</SelectItem></SelectContent>
                </Select>
              </Field>
              <Field label="Instrument Family">
                <Select value={strategy.instrument_family} onValueChange={(v) => setStrategy({ ...strategy, instrument_family: v })}>
                  <SelectTrigger className="bg-zinc-900 border-zinc-800"><SelectValue /></SelectTrigger>
                  <SelectContent><SelectItem value="Option">Option</SelectItem><SelectItem value="Future">Future</SelectItem><SelectItem value="Equity">Equity</SelectItem></SelectContent>
                </Select>
              </Field>
              <Field label="Expiry">
                <Select value={strategy.expiry_type} onValueChange={(v) => setStrategy({ ...strategy, expiry_type: v })}>
                  <SelectTrigger data-testid="select-expiry" className="bg-zinc-900 border-zinc-800"><SelectValue /></SelectTrigger>
                  <SelectContent><SelectItem value="CURRENT">Current</SelectItem><SelectItem value="NEXT">Next</SelectItem></SelectContent>
                </Select>
              </Field>
              <Field label="Lot Size"><Input data-testid="input-lot-size" type="number" value={strategy.lot_size} onChange={(e) => setStrategy({ ...strategy, lot_size: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
              <Field label="Quantity (lots)"><Input data-testid="input-qty" type="number" value={strategy.quantity} onChange={(e) => setStrategy({ ...strategy, quantity: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
            </div>
          </section>

          {/* Options Config */}
          <section className={SECTION} data-testid="section-options">
            <div className={HDR}>Options Configuration</div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 lg:gap-4">
              <Field label="Option Type">
                <Select value={strategy.option_type} onValueChange={(v) => setStrategy({ ...strategy, option_type: v })}>
                  <SelectTrigger data-testid="select-option-type" className="bg-zinc-900 border-zinc-800"><SelectValue /></SelectTrigger>
                  <SelectContent><SelectItem value="CE">CE (Call)</SelectItem><SelectItem value="PE">PE (Put)</SelectItem></SelectContent>
                </Select>
              </Field>
              <Field label="Moneyness">
                <Select value={strategy.moneyness} onValueChange={(v) => setStrategy({ ...strategy, moneyness: v })}>
                  <SelectTrigger data-testid="select-moneyness" className="bg-zinc-900 border-zinc-800"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {["ATM","OTM1","OTM2","OTM3","ITM1","ITM2","ITM3"].map((x) => <SelectItem key={x} value={x}>{x}</SelectItem>)}
                  </SelectContent>
                </Select>
              </Field>
              <Field label="Strike Selection">
                <Select value={strategy.strike_selection} onValueChange={(v) => setStrategy({ ...strategy, strike_selection: v })}>
                  <SelectTrigger className="bg-zinc-900 border-zinc-800"><SelectValue /></SelectTrigger>
                  <SelectContent><SelectItem value="AUTO">Auto by Moneyness</SelectItem><SelectItem value="MANUAL">Manual Strike</SelectItem></SelectContent>
                </Select>
              </Field>
              <Field label="Manual Strike">
                <Input type="number" value={strategy.manual_strike} onChange={(e) => setStrategy({ ...strategy, manual_strike: Number(e.target.value) })} disabled={strategy.strike_selection === "AUTO"} className="bg-zinc-900 border-zinc-800 font-mono" />
              </Field>
            </div>
            <div className="mt-4">
              <Button onClick={resolveScrip} disabled={loading.resolve} variant="outline" data-testid="resolve-btn" className="border-amber-500/50 text-amber-400 hover:bg-amber-500/10">
                <RefreshCw className={`h-4 w-4 mr-2 ${loading.resolve ? "animate-spin" : ""}`} /> Resolve via Scrip Master
              </Button>
            </div>
          </section>

          {/* Pricing & Exits */}
          <section className={SECTION} data-testid="section-pricing">
            <div className={HDR}>Pricing & Exits</div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 lg:gap-4">
              <Field label="Entry Type">
                <Select value={strategy.entry_type} onValueChange={(v) => setStrategy({ ...strategy, entry_type: v })}>
                  <SelectTrigger className="bg-zinc-900 border-zinc-800"><SelectValue /></SelectTrigger>
                  <SelectContent><SelectItem value="LIMIT">LIMIT</SelectItem><SelectItem value="MARKET">MARKET</SelectItem><SelectItem value="Premium">Premium</SelectItem></SelectContent>
                </Select>
              </Field>
              <Field label="Entry Price"><Input data-testid="input-entry-price" type="number" step="0.05" value={strategy.entry_price} onChange={(e) => setStrategy({ ...strategy, entry_price: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
              <Field label="Limit Price"><Input type="number" step="0.05" value={strategy.limit_price} onChange={(e) => setStrategy({ ...strategy, limit_price: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
              <Field label="SL (Points)"><Input data-testid="input-sl" type="number" step="0.5" value={strategy.sl_points} onChange={(e) => setStrategy({ ...strategy, sl_points: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
              <Field label="Target Gap"><Input type="number" step="0.5" value={strategy.target_gap} onChange={(e) => setStrategy({ ...strategy, target_gap: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
            </div>
            <Separator className="my-4 bg-zinc-800" />
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 lg:gap-4">
              <Field label="T1 Price"><Input type="number" value={t1Effective} onChange={(e) => setStrategy({ ...strategy, t1: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
              <Field label="T2 Price"><Input type="number" value={t2Effective} onChange={(e) => setStrategy({ ...strategy, t2: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
              <Field label="T3 Price"><Input type="number" value={t3Effective} onChange={(e) => setStrategy({ ...strategy, t3: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
              <Field label="T1 Qty %"><Input type="number" value={strategy.t1_qty_pct} onChange={(e) => setStrategy({ ...strategy, t1_qty_pct: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
              <Field label="T2 Qty %"><Input type="number" value={strategy.t2_qty_pct} onChange={(e) => setStrategy({ ...strategy, t2_qty_pct: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
              <Field label="T3 Qty %"><Input type="number" value={strategy.t3_qty_pct} onChange={(e) => setStrategy({ ...strategy, t3_qty_pct: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
            </div>
          </section>

          {/* Advanced Risk */}
          <section className={SECTION} data-testid="section-advanced">
            <div className={HDR}>Advanced Risk & Re-Entry</div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 lg:gap-4">
              <Field label="Trailing SL (pts)"><Input type="number" step="0.5" value={strategy.trailing_sl} onChange={(e) => setStrategy({ ...strategy, trailing_sl: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
              <Field label="Strategy MTM SL (₹)"><Input type="number" value={strategy.strategy_mtm_sl} onChange={(e) => setStrategy({ ...strategy, strategy_mtm_sl: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
              <Field label="Strategy MTM Target (₹)"><Input type="number" value={strategy.strategy_mtm_target} onChange={(e) => setStrategy({ ...strategy, strategy_mtm_target: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
              <div />
              <Field label="Auto Entry Time (HH:MM IST)"><Input data-testid="input-entry-time" type="text" placeholder="09:16" value={strategy.entry_time} onChange={(e) => setStrategy({ ...strategy, entry_time: e.target.value })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
              <Field label="Auto Exit Time (HH:MM IST)"><Input data-testid="input-exit-time" type="text" placeholder="15:15" value={strategy.exit_time} onChange={(e) => setStrategy({ ...strategy, exit_time: e.target.value })} className="bg-zinc-900 border-zinc-800 font-mono" /></Field>
              <Field label="Entry Filter (Momentum)">
                <Select value={strategy.entry_filter} onValueChange={(v) => setStrategy({ ...strategy, entry_filter: v })}>
                  <SelectTrigger data-testid="select-entry-filter" className="bg-zinc-900 border-zinc-800"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="NONE">None — Always Enter</SelectItem>
                    <SelectItem value="UPTICK_ONLY">Only on Uptick (Buy when rising)</SelectItem>
                    <SelectItem value="DOWNTICK_ONLY">Only on Downtick (Buy when falling)</SelectItem>
                  </SelectContent>
                </Select>
              </Field>
              <Field label="Qty Split Mode">
                <Select value={strategy.qty_split_mode} onValueChange={(v) => setStrategy({ ...strategy, qty_split_mode: v })}>
                  <SelectTrigger data-testid="select-qty-split" className="bg-zinc-900 border-zinc-800"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="PERCENT">% Based (25/25/50)</SelectItem>
                    <SelectItem value="EQUAL">Equal Slice (33/33/34)</SelectItem>
                  </SelectContent>
                </Select>
              </Field>
              <div className="flex items-center gap-3 bg-zinc-900 rounded px-3 py-2 col-span-2">
                <Switch data-testid="toggle-reentry-sl" checked={strategy.re_entry_on_sl} onCheckedChange={(v) => setStrategy({ ...strategy, re_entry_on_sl: v })} />
                <div className="text-xs font-mono">Re-Entry on SL hit (same price)</div>
              </div>
              <div className="flex items-center gap-3 bg-zinc-900 rounded px-3 py-2 col-span-2">
                <Switch checked={strategy.re_entry_on_target} onCheckedChange={(v) => setStrategy({ ...strategy, re_entry_on_target: v })} />
                <div className="text-xs font-mono">Re-Execute on Target hit</div>
              </div>
              <Field label="Max Re-entries (0=off, -1=∞)">
                <Input data-testid="input-max-reentries" type="number" step="1" value={strategy.max_reentries} onChange={(e) => setStrategy({ ...strategy, max_reentries: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" />
              </Field>
              <Field label="Grace Period (seconds)">
                <Input data-testid="input-reentry-grace" type="number" step="1" min="0" placeholder="0 = instant" value={strategy.reentry_grace_seconds} onChange={(e) => setStrategy({ ...strategy, reentry_grace_seconds: Number(e.target.value) })} className="bg-zinc-900 border-zinc-800 font-mono" />
              </Field>
              <div className="flex items-center gap-2 bg-zinc-900 rounded px-3 py-2 col-span-2">
                <div className="text-xs font-mono flex-1">
                  Re-entries used: <span className="text-amber-400">{strategy.reentry_count || 0}</span>
                  {strategy.max_reentries > 0 ? <span className="text-zinc-500"> / {strategy.max_reentries}</span> : <span className="text-zinc-500"> / ∞</span>}
                </div>
                <Button data-testid="reset-reentry-btn" size="sm" variant="outline" className="h-7 text-[10px] border-zinc-700" onClick={resetReentry} disabled={!strategy.id || strategy.id.startsWith("draft-")}>Reset</Button>
              </div>
            </div>
          </section>

          {/* Derived */}
          <section className={SECTION}>
            <div className={HDR}>Derived Details (Auto-filled via Scrip Master)</div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 lg:gap-4 text-sm font-mono">
              <div className="bg-zinc-900 rounded px-3 py-3"><div className="text-[10px] text-zinc-500 uppercase">Security ID</div><div data-testid="derived-sec-id" className="text-amber-400">{resolution?.security_id || "—"}</div></div>
              <div className="bg-zinc-900 rounded px-3 py-3"><div className="text-[10px] text-zinc-500 uppercase">Strike</div><div data-testid="derived-strike" className="text-amber-400">{resolution?.strike || "—"}</div></div>
              <div className="bg-zinc-900 rounded px-3 py-3"><div className="text-[10px] text-zinc-500 uppercase">Spot LTP</div><div data-testid="derived-spot" className="text-emerald-400">{resolution?.spot_ltp ? `₹${resolution.spot_ltp}` : "—"}</div></div>
              <div className="bg-zinc-900 rounded px-3 py-3"><div className="text-[10px] text-zinc-500 uppercase">Expiry</div><div className="text-zinc-300">{resolution?.expiry || "—"}</div></div>
              <div className="bg-zinc-900 rounded px-3 py-3 col-span-4"><div className="text-[10px] text-zinc-500 uppercase">Trading Symbol</div><div className="text-zinc-200 truncate">{resolution?.trading_symbol || "Run Resolve to auto-fill"}</div></div>
            </div>
          </section>

          {/* Deploy CTA */}
          <div className="flex items-center gap-3">
            <Button onClick={deploy} disabled={loading.deploy} data-testid="deploy-btn" className={`flex-1 h-14 text-base font-black tracking-wider ${broker.kill_switch ? "bg-zinc-700 hover:bg-zinc-600" : broker.mode === "LIVE" ? "bg-rose-600 hover:bg-rose-500" : "bg-amber-500 hover:bg-amber-400 text-black"}`}>
              <Rocket className="h-5 w-5 mr-2" /> {loading.deploy ? "Deploying…" : `DEPLOY TO ${broker.mode}`}
            </Button>
            <Button
              onClick={async () => {
                const saved = await axios.post(`${API}/strategy`, { ...strategy, status: "SCHEDULED" });
                setStrategy(saved.data);
                toast.success(`Scheduled for ${strategy.entry_time} IST`);
              }}
              variant="outline"
              data-testid="schedule-btn"
              disabled={!strategy.entry_time}
              className="border-emerald-700 text-emerald-400 hover:bg-emerald-950 h-14 disabled:opacity-40"
            >
              ⏰ Schedule
            </Button>
            <Button onClick={async () => { await axios.post(`${API}/strategy`, strategy); toast.success("Strategy saved"); }} variant="outline" className="border-zinc-700 hover:bg-zinc-900 h-14" data-testid="save-btn">
              <Save className="h-4 w-4 mr-2" /> Save
            </Button>
          </div>

          {/* Tabs: Orders / Positions / Logs */}
          <Tabs defaultValue="logs" className="mt-4">
            <TabsList className="bg-zinc-900 border border-zinc-800">
              <TabsTrigger value="logs" data-testid="tab-logs">Audit Logs</TabsTrigger>
              <TabsTrigger value="orders" data-testid="tab-orders">Super Orders</TabsTrigger>
              <TabsTrigger value="positions" data-testid="tab-positions">Positions</TabsTrigger>
            </TabsList>
            <TabsContent value="logs">
              <Card className="bg-zinc-950 border-zinc-800 p-4">
                <div className="flex justify-between mb-3">
                  <div className="text-xs font-mono uppercase text-zinc-500">Recent events</div>
                  <Button size="sm" variant="ghost" onClick={clearLogs} data-testid="clear-logs-btn"><Trash2 className="h-3 w-3 mr-1" /> Clear</Button>
                </div>
                <div className="space-y-1 max-h-96 overflow-auto text-xs font-mono">
                  {logs.length === 0 && <div className="text-zinc-600 py-8 text-center">No events yet. Apply credentials to start.</div>}
                  {logs.map((l) => (
                    <div key={l.id} className="flex gap-3 px-2 py-1.5 border-b border-zinc-900">
                      <span className="text-zinc-600 w-36 shrink-0">{new Date(l.ts).toLocaleString()}</span>
                      <Badge variant="outline" className={`shrink-0 ${l.kind === "ERROR" ? "border-rose-800 text-rose-400" : l.kind === "ORDER" ? "border-amber-800 text-amber-400" : "border-zinc-700 text-zinc-400"}`}>{l.kind}</Badge>
                      <span className="text-zinc-300 truncate">{l.message}</span>
                    </div>
                  ))}
                </div>
              </Card>
            </TabsContent>
            <TabsContent value="orders">
              <Card className="bg-zinc-950 border-zinc-800 p-4 text-xs font-mono">
                {orders.length === 0 ? <div className="text-zinc-600 py-8 text-center">No super orders. Deploy to create.</div> :
                  <table className="w-full"><thead className="text-zinc-500 uppercase text-[10px]"><tr><th className="text-left pb-2">ID</th><th className="text-left">Symbol</th><th>Side</th><th>Qty</th><th>Price</th><th>Status</th></tr></thead>
                    <tbody>{orders.map((o) => (
                      <tr key={o.orderId} className="border-t border-zinc-900"><td className="py-2 text-amber-400">{o.orderId}</td><td>{o.tradingSymbol}</td><td className={o.transactionType === "BUY" ? "text-emerald-400 text-center" : "text-rose-400 text-center"}>{o.transactionType}</td><td className="text-center">{o.quantity}</td><td className="text-center">₹{o.price}</td><td className="text-center"><Badge className="bg-zinc-800">{o.orderStatus}</Badge></td></tr>
                    ))}</tbody></table>}
              </Card>
            </TabsContent>
            <TabsContent value="positions">
              <Card className="bg-zinc-950 border-zinc-800 p-4 text-xs font-mono">
                {positions.length === 0 ? <div className="text-zinc-600 py-8 text-center">No open positions.</div> :
                  <table className="w-full"><thead className="text-zinc-500 uppercase text-[10px]"><tr><th className="text-left pb-2">Symbol</th><th>Net Qty</th><th>Avg</th><th>LTP</th><th>P&L</th></tr></thead>
                    <tbody>{positions.map((p, i) => (
                      <tr key={p.securityId || p.tradingSymbol || `pos-${i}`} className="border-t border-zinc-900"><td className="py-2">{p.tradingSymbol || p.securityId}</td><td className="text-center">{p.netQty || p.positionQty}</td><td className="text-center">₹{p.buyAvg || p.costPrice || 0}</td><td className="text-center">₹{p.ltp || 0}</td><td className={`text-center ${(p.realizedProfit || 0) >= 0 ? "text-emerald-400" : "text-rose-400"}`}>₹{p.realizedProfit || 0}</td></tr>
                    ))}</tbody></table>}
              </Card>
            </TabsContent>
          </Tabs>
        </main>
      </div>

      <footer className="px-4 sm:px-6 py-4 border-t border-zinc-900 text-[9px] sm:text-[10px] text-zinc-600 font-mono uppercase tracking-widest flex flex-col sm:flex-row gap-2 justify-between">
        <div className="break-words">DhanHQ v2 · Static IP: {publicCfg.static_ip ? publicCfg.static_ip.slice(0, 16) + "…" : "Not set"} · Rate {publicCfg.max_orders_per_second}/s</div>
        <div className="flex items-center gap-2"><Activity className="h-3 w-3 text-emerald-500" /> Engine online</div>
      </footer>
    </div>
  );
}
