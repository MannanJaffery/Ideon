import * as React from "react";
import { Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom";
import { useAuth } from "./auth/AuthProvider";
import { AppShell } from "./components/layout/AppShell";
import { PageSkeleton } from "./components/states";
import { SignInPage } from "./features/auth/SignInPage";
import { SignUpPage } from "./features/auth/SignUpPage";
import NotFoundPage from "./pages/NotFound";

const ProfilePage = React.lazy(() => import("./features/profile/ProfilePage"));
const DiscoverPage = React.lazy(() => import("./features/discover/DiscoverPage"));
const ValidatePage = React.lazy(() => import("./features/validate/ValidatePage"));
const HistoryPage = React.lazy(() => import("./features/history/HistoryPage"));
const ComparePage = React.lazy(() => import("./features/history/ComparePage"));
const SystemPage = React.lazy(() => import("./features/system/SystemPage"));

function FullPageLoading() {
  return (
    <div className="grid min-h-dvh place-items-center p-6" role="status" aria-label="Checking your session">
      <div className="w-full max-w-md">
        <PageSkeleton />
      </div>
    </div>
  );
}

/** Redirects anonymous visitors to /signin and remembers where they were going. */
export function RequireAuth() {
  const { status } = useAuth();
  const location = useLocation();
  if (status === "checking") return <FullPageLoading />;
  if (status === "anonymous") {
    return <Navigate to="/signin" replace state={{ from: location.pathname + location.search }} />;
  }
  return <Outlet />;
}

/** Keeps signed-in users away from /signin and /signup. */
export function PublicOnly() {
  const { status } = useAuth();
  const location = useLocation();
  if (status === "checking") return <FullPageLoading />;
  if (status === "authenticated") {
    const from = (location.state as { from?: string } | null)?.from;
    return <Navigate to={from && from !== "/signin" && from !== "/signup" ? from : "/discover"} replace />;
  }
  return <Outlet />;
}

export function AppRoutes() {
  return (
    <Routes>
      <Route element={<PublicOnly />}>
        <Route path="/signin" element={<SignInPage />} />
        <Route path="/signup" element={<SignUpPage />} />
      </Route>
      <Route element={<RequireAuth />}>
        <Route element={<AppShell />}>
          <Route index element={<Navigate to="/discover" replace />} />
          <Route
            path="/discover"
            element={
              <React.Suspense fallback={<PageSkeleton />}>
                <DiscoverPage />
              </React.Suspense>
            }
          />
          <Route
            path="/validate"
            element={
              <React.Suspense fallback={<PageSkeleton />}>
                <ValidatePage />
              </React.Suspense>
            }
          />
          <Route
            path="/history"
            element={
              <React.Suspense fallback={<PageSkeleton />}>
                <HistoryPage />
              </React.Suspense>
            }
          />
          <Route
            path="/compare"
            element={
              <React.Suspense fallback={<PageSkeleton />}>
                <ComparePage />
              </React.Suspense>
            }
          />
          <Route
            path="/system"
            element={
              <React.Suspense fallback={<PageSkeleton />}>
                <SystemPage />
              </React.Suspense>
            }
          />
          <Route
            path="/profile"
            element={
              <React.Suspense fallback={<PageSkeleton />}>
                <ProfilePage />
              </React.Suspense>
            }
          />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Route>
    </Routes>
  );
}
