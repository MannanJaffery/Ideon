import * as React from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, ApiError, setUnauthorizedHandler, tokenStore, type Me } from "../api";

type Status = "checking" | "authenticated" | "anonymous";

interface AuthContextValue {
  status: Status;
  user: Me | null;
  /** Persist a freshly issued token and mark the session authenticated. */
  signIn: (token: string, user: Me) => void;
  signOut: (opts?: { expired?: boolean }) => void;
  /** True when the last sign-out was caused by an expired/invalid token (401). */
  sessionExpired: boolean;
}

const AuthContext = React.createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const qc = useQueryClient();
  const [status, setStatus] = React.useState<Status>(() => (tokenStore.get() ? "checking" : "anonymous"));
  const [user, setUser] = React.useState<Me | null>(null);
  const [sessionExpired, setSessionExpired] = React.useState(false);

  const signOut = React.useCallback(
    (opts?: { expired?: boolean }) => {
      tokenStore.set(null);
      setUser(null);
      setStatus("anonymous");
      setSessionExpired(!!opts?.expired);
      qc.clear();
    },
    [qc],
  );

  const signIn = React.useCallback((token: string, me: Me) => {
    tokenStore.set(token);
    setUser(me);
    setSessionExpired(false);
    setStatus("authenticated");
  }, []);

  // Validate any persisted token once at startup.
  React.useEffect(() => {
    const token = tokenStore.get();
    if (!token) return;
    let cancelled = false;
    api
      .me(token)
      .then((me) => {
        if (cancelled) return;
        setUser(me);
        setStatus("authenticated");
      })
      .catch((err) => {
        if (cancelled) return;
        if (err instanceof ApiError && err.kind === "network") {
          // API unreachable: keep the token, but we cannot confirm identity yet.
          setUser({ user_id: "", email: "" });
          setStatus("authenticated");
          return;
        }
        signOut({ expired: err instanceof ApiError && err.kind === "unauthorized" });
      });
    return () => {
      cancelled = true;
    };
  }, [signOut]);

  // Any 401 on an authenticated call ends the session.
  React.useEffect(() => {
    setUnauthorizedHandler(() => signOut({ expired: true }));
    return () => setUnauthorizedHandler(null);
  }, [signOut]);

  const value = React.useMemo(
    () => ({ status, user, signIn, signOut, sessionExpired }),
    [status, user, signIn, signOut, sessionExpired],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = React.useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}
