import { useEffect } from "react";
import "@/App.css";
import { Toaster } from "sonner";
import { AuthProvider, useAuth } from "@/lib/auth";
import { AuthPage } from "@/pages/AuthPage";
import { PaywallPage } from "@/pages/PaywallPage";
import Console from "@/pages/Console";

function Router() {
  const { user, subscribed, loading } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen bg-black grid place-items-center">
        <div className="text-zinc-400 font-mono text-sm">Loading…</div>
      </div>
    );
  }
  if (!user) return <AuthPage />;
  if (!subscribed) return <PaywallPage />;
  return <Console />;
}

function App() {
  // Inject Razorpay checkout script once
  useEffect(() => {
    if (document.getElementById("razorpay-script")) return;
    const s = document.createElement("script");
    s.id = "razorpay-script";
    s.src = "https://checkout.razorpay.com/v1/checkout.js";
    s.async = true;
    document.body.appendChild(s);
  }, []); // Empty dependency array - script only needs to be injected once

  return (
    <AuthProvider>
      <Toaster theme="dark" position="top-right" richColors />
      <Router />
    </AuthProvider>
  );
}

export default App;
