import * as React from "react";
import { BrowserRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Toaster } from "sonner";
import { ApiError } from "./api";
import { AuthProvider } from "./auth/AuthProvider";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { TooltipProvider } from "./components/ui/misc";
import { AppRoutes } from "./routes";

export function createQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        refetchOnWindowFocus: false,
        retry: (failureCount, error) => {
          // Do not retry client errors (4xx); retry transient failures once.
          if (error instanceof ApiError && error.status >= 400 && error.status < 500) return false;
          return failureCount < 1;
        },
      },
    },
  });
}

/** Providers shared by the real app and by tests (which bring their own Router). */
export function AppProviders({ children, client }: { children: React.ReactNode; client?: QueryClient }) {
  const [qc] = React.useState(() => client ?? createQueryClient());
  return (
    <ErrorBoundary fullPage>
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <AuthProvider>{children}</AuthProvider>
          <Toaster position="bottom-right" richColors closeButton toastOptions={{ className: "font-sans" }} />
        </TooltipProvider>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}

export default function App() {
  return (
    <AppProviders>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </AppProviders>
  );
}
