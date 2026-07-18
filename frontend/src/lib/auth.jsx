import axios from "axios";
import { createContext, useContext, useEffect, useState, useCallback, useMemo } from "react";

export const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

axios.defaults.withCredentials = true;
axios.interceptors.request.use((config) => {
  // Use session storage instead of localStorage for better XSS protection
  const t = sessionStorage.getItem("rachi_token");
  if (t) config.headers.Authorization = `Bearer ${t}`;
  return config;
});

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [subscribed, setSubscribed] = useState(false);
  const [loading, setLoading] = useState(true);

  const fetchMe = useCallback(async () => {
    try {
      const r = await axios.get(`${API}/auth/me`);
      setUser(r.data.user);
      setSubscribed(r.data.subscribed);
    } catch {
      setUser(null);
      setSubscribed(false);
      sessionStorage.removeItem("rachi_token");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchMe();
  }, [fetchMe]);

  const login = useCallback(async (email, password) => {
    const r = await axios.post(`${API}/auth/login`, { email, password });
    // Use session storage instead of localStorage for better XSS protection
    sessionStorage.setItem("rachi_token", r.data.access_token);
    setUser(r.data.user);
    setSubscribed(r.data.subscribed);
    return r.data;
  }, []);

  const register = useCallback(async (email, password, name = "", phone = "") => {
    const r = await axios.post(`${API}/auth/register`, { email, password, name, phone });
    // Use session storage instead of localStorage for better XSS protection
    sessionStorage.setItem("rachi_token", r.data.access_token);
    setUser(r.data.user);
    setSubscribed(r.data.subscribed);
    return r.data;
  }, []);

  const logout = useCallback(async () => {
    try {
      await axios.post(`${API}/auth/logout`);
    } catch (err) {
      // Server-side logout failed (maybe offline or token already expired);
      // still clear local state so user is signed out on this device.
      // eslint-disable-next-line no-console
      console.warn("logout: server call failed, clearing local session anyway", err?.message || err);
    }
    sessionStorage.removeItem("rachi_token");
    setUser(null);
    setSubscribed(false);
  }, []);

  // Memoize context value to prevent unnecessary re-renders
  const contextValue = useMemo(() => ({
    user,
    subscribed,
    loading,
    login,
    register,
    logout,
    refresh: fetchMe
  }), [user, subscribed, loading, login, register, logout, fetchMe]);

  return (
    <AuthContext.Provider value={contextValue}>
      {children}
    </AuthContext.Provider>
  );
}

export const useAuth = () => useContext(AuthContext);

export function formatErr(e) {
  const d = e.response?.data?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((x) => x.msg || JSON.stringify(x)).join(" ");
  return JSON.stringify(d);
}
