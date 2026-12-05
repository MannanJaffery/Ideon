import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { tokenStore } from "../api";
import { verdict } from "./fixtures";
import { mockFetch, renderApp } from "./utils";

const ideas = [
  { id: "a1", title: "Study matcher", source: "own", created_at: "2026-01-01T00:00:00Z", latest_version: 2, latest_verdict: verdict({ idea_id: "a1", version: 2 }) },
  { id: "b1", title: "Habit tracker", source: "generated", created_at: "2026-01-02T00:00:00Z", latest_version: 1, latest_verdict: verdict({ idea_id: "b1", verdict: "NO-GO", score: 38 }) },
];
const base = {
  "GET /auth/me": { user_id: "u1", email: "ada@example.com" },
  "GET /system/status": { services: [], cache_hits: 0, cache_misses: 0 },
  "GET /profile": { skills: ["x"], hours_per_week: 8, weeks_available: 6, team_size: 1, compute: "laptop", goal: "portfolio", interests: [], profile_version: 2 },
  "GET /ideas": ideas,
};

describe("compare page", () => {
  it("compares two ideas: summary, dimension table with deltas", async () => {
    const m = mockFetch({
      ...base,
      "GET /compare": {
        idea_a: { id: "a1", title: "Study matcher", version: 2, verdict: ideas[0].latest_verdict },
        idea_b: { id: "b1", title: "Habit tracker", version: 1, verdict: ideas[1].latest_verdict },
        dimensions: [
          { dimension: "demand_pain", a: 3.0, b: 1.5, delta: -1.5 },
          { dimension: "competition", a: 2.0, b: 2.5, delta: 0.5 },
          { dimension: "feasibility", a: 3.0, b: 3.0, delta: 0 },
        ],
      },
    });
    renderApp("/compare?a=a1&b=b1", { token: "t" });
    expect(await screen.findByTestId("compare-view")).toBeInTheDocument();
    const rows = screen.getAllByTestId("compare-row");
    expect(rows).toHaveLength(3);
    expect(within(rows[0]).getByText("-1.5")).toBeInTheDocument();
    expect(within(rows[1]).getByText("+0.5")).toBeInTheDocument();
    expect(screen.getByTestId("compare-summary")).toHaveTextContent(/study matcher leads overall/i);
    expect(screen.getByTestId("compare-summary")).toHaveTextContent(/A is ahead on 1 dimension, B on 1/);
    expect(m.calls.find((c) => c.path === "/compare")?.search).toBe("?a=a1&b=b1");
  });

  it("asks for two different ideas", async () => {
    mockFetch(base);
    renderApp("/compare?a=a1&b=a1", { token: "t" });
    expect(await screen.findByText(/pick two different ideas/i)).toBeInTheDocument();
  });

  it("shows an empty state with fewer than two ideas", async () => {
    mockFetch({ ...base, "GET /ideas": [ideas[0]] });
    renderApp("/compare", { token: "t" });
    expect(await screen.findByText(/you need two ideas to compare/i)).toBeInTheDocument();
  });

  it("history lets you pick two ideas and links to compare", async () => {
    mockFetch(base);
    renderApp("/history", { token: "t" });
    await userEvent.click(await screen.findByLabelText(/select study matcher for comparison/i));
    await userEvent.click(screen.getByLabelText(/select habit tracker for comparison/i));
    const link = await within(screen.getByRole("main")).findByRole("link", { name: /^compare$/i });
    expect(link).toHaveAttribute("href", "/compare?a=a1&b=b1");
    expect(tokenStore.get()).toBe("t");
  });
});
