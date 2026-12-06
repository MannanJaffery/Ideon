import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { tokenStore } from "../api";
import { httpError, mockFetch, renderApp } from "./utils";

describe("app shell", () => {
  it("redirects anonymous visitors to /signin", async () => {
    mockFetch({});
    renderApp("/discover", { token: null });
    expect(await screen.findByRole("heading", { name: /welcome back/i })).toBeInTheDocument();
  });

  it("validates a persisted token with /auth/me and renders the shell", async () => {
    const m = mockFetch({
      "GET /auth/me": { user_id: "u1", email: "ada@example.com" },
      "GET /system/status": { services: [{ name: "gateway", status: "ok" }], cache_hits: 0, cache_misses: 0 },
      "GET /profile": { skills: ["python"], hours_per_week: 8, weeks_available: 6, team_size: 1, compute: "laptop", goal: "portfolio", interests: ["ml"], profile_version: 3 },
    });
    renderApp("/discover", { token: "tok-123" });
    expect(await screen.findByTestId("user-email")).toHaveTextContent("ada@example.com");
    expect(screen.getByRole("navigation", { name: /primary/i })).toBeInTheDocument();
    expect(m.find("GET", "/auth/me")[0].headers.Authorization).toBe("Bearer tok-123");
  });

  it("clears an invalid persisted token (401) and sends the user to /signin", async () => {
    mockFetch({ "GET /auth/me": httpError(401, "Invalid token") });
    renderApp("/history", { token: "stale" });
    expect(await screen.findByRole("heading", { name: /welcome back/i })).toBeInTheDocument();
    await waitFor(() => expect(tokenStore.get()).toBeNull());
  });

  it("shows a 404 page inside the shell for unknown routes", async () => {
    mockFetch({
      "GET /auth/me": { user_id: "u1", email: "ada@example.com" },
      "GET /system/status": { services: [], cache_hits: 0, cache_misses: 0 },
      "GET /profile": { skills: ["x"], hours_per_week: 8, weeks_available: 6, team_size: 1, compute: "laptop", goal: "portfolio", interests: [], profile_version: 2 },
    });
    renderApp("/nope", { token: "t" });
    expect(await screen.findByText(/page not found/i)).toBeInTheDocument();
  });

  it("signs out from the topbar", async () => {
    mockFetch({
      "GET /auth/me": { user_id: "u1", email: "ada@example.com" },
      "GET /system/status": { services: [], cache_hits: 0, cache_misses: 0 },
      "GET /profile": { skills: ["x"], hours_per_week: 8, weeks_available: 6, team_size: 1, compute: "laptop", goal: "portfolio", interests: [], profile_version: 2 },
    });
    renderApp("/nope", { token: "t" });
    await userEvent.click(await screen.findByRole("button", { name: /sign out/i }));
    expect(await screen.findByRole("heading", { name: /welcome back/i })).toBeInTheDocument();
    expect(tokenStore.get()).toBeNull();
  });
});
