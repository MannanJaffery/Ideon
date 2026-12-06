import * as React from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Compass,
  FlaskConical,
  GitCompareArrows,
  History,
  LogOut,
  Menu,
  Server,
  Sparkles,
  UserRound,
} from "lucide-react";
import { api } from "../../api";
import { useAuth } from "../../auth/AuthProvider";
import { cn } from "../../lib/utils";
import { Button } from "../ui/button";
import { Dialog, DialogDescription, DialogTitle, SheetContent } from "../ui/dialog";
import { Tooltip } from "../ui/misc";
import { ErrorBoundary } from "../ErrorBoundary";
import { useOnboardingRedirect } from "../../features/profile/useOnboarding";

export function Logo({ className }: { className?: string }) {
  return (
    <div className={cn("flex items-center gap-2.5", className)}>
      <span className="grid size-8 place-items-center rounded-lg bg-primary text-primary-foreground shadow-sm">
        <Sparkles className="size-4" aria-hidden />
      </span>
      <span className="text-lg font-semibold tracking-tight">Ideon</span>
    </div>
  );
}

const NAV = [
  { to: "/discover", label: "Discover", icon: Compass },
  { to: "/validate", label: "Validate", icon: FlaskConical },
  { to: "/history", label: "History", icon: History },
  { to: "/compare", label: "Compare", icon: GitCompareArrows },
  { to: "/system", label: "System & Ops", icon: Server },
  { to: "/profile", label: "Profile", icon: UserRound },
] as const;

function NavList({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav aria-label="Primary" className="flex flex-col gap-1">
      {NAV.map(({ to, label, icon: Icon }) => (
        <NavLink
          key={to}
          to={to}
          onClick={onNavigate}
          className={({ isActive }) =>
            cn(
              "flex items-center gap-3 rounded-md px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-ring",
              isActive
                ? "bg-primary-soft text-primary-soft-foreground"
                : "text-slate-700 hover:bg-muted hover:text-foreground",
            )
          }
        >
          <Icon className="size-4 shrink-0" aria-hidden />
          {label}
        </NavLink>
      ))}
    </nav>
  );
}

function HealthPill() {
  const { data, isError, isLoading } = useQuery({
    queryKey: ["system", "status", "pill"],
    queryFn: api.systemStatus,
    refetchInterval: 30_000,
    retry: false,
  });
  const down = isError || data?.services.some((s) => s.status === "down");
  const degraded = !down && data?.services.some((s) => s.status === "degraded");
  const label = isLoading ? "Checking services" : down ? "Service issue" : degraded ? "Degraded" : "All systems operational";
  const dot = isLoading ? "bg-slate-400" : down ? "bg-danger" : degraded ? "bg-warning" : "bg-success";
  return (
    <Tooltip content={label}>
      <NavLink
        to="/system"
        className="hidden items-center gap-2 rounded-full border bg-card px-3 py-1 text-xs font-medium text-slate-700 hover:bg-muted sm:inline-flex"
        aria-label={`System status: ${label}`}
      >
        <span className={cn("size-2 rounded-full", dot)} aria-hidden />
        {label}
      </NavLink>
    </Tooltip>
  );
}

export function AppShell() {
  const { user, signOut } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [menuOpen, setMenuOpen] = React.useState(false);
  useOnboardingRedirect();

  React.useEffect(() => setMenuOpen(false), [location.pathname]);

  const initial = (user?.email || "?").charAt(0).toUpperCase();

  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[15rem_1fr]">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[70] focus:rounded-md focus:bg-card focus:px-3 focus:py-2 focus:shadow-lg"
      >
        Skip to content
      </a>

      <aside className="sticky top-0 hidden h-dvh flex-col gap-6 border-r bg-card px-3 py-5 lg:flex">
        <Logo className="px-3" />
        <NavList />
        <div className="mt-auto rounded-lg bg-muted p-3 text-xs text-muted-foreground">
          Every verdict is deterministic and backed by cited evidence. Agents never decide the label.
        </div>
      </aside>

      <div className="flex min-w-0 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b bg-card/90 px-4 backdrop-blur sm:px-6">
          <Button variant="ghost" size="icon" className="lg:hidden" onClick={() => setMenuOpen(true)} aria-label="Open navigation">
            <Menu />
          </Button>
          <Logo className="lg:hidden" />
          <div className="ml-auto flex items-center gap-3">
            <HealthPill />
            <div className="flex items-center gap-2">
              <span
                className="grid size-8 place-items-center rounded-full bg-primary-soft text-sm font-semibold text-primary-soft-foreground"
                aria-hidden
              >
                {initial}
              </span>
              <span className="hidden max-w-48 truncate text-sm text-slate-700 md:inline" data-testid="user-email">
                {user?.email}
              </span>
              <Tooltip content="Sign out">
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label="Sign out"
                  onClick={() => {
                    signOut();
                    navigate("/signin", { replace: true });
                  }}
                >
                  <LogOut />
                </Button>
              </Tooltip>
            </div>
          </div>
        </header>

        <main id="main" className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6 sm:py-8" tabIndex={-1}>
          <ErrorBoundary resetKey={location.pathname}>
            <Outlet />
          </ErrorBoundary>
        </main>
      </div>

      <Dialog open={menuOpen} onOpenChange={setMenuOpen}>
        <SheetContent side="left" className="gap-6">
          <DialogTitle className="sr-only">Navigation</DialogTitle>
          <DialogDescription className="sr-only">Primary navigation links</DialogDescription>
          <Logo />
          <NavList onNavigate={() => setMenuOpen(false)} />
        </SheetContent>
      </Dialog>
    </div>
  );
}
