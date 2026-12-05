import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { tokenStore } from "../api";
import { LiveRunPanel } from "../features/runs/LiveRunPanel";
import { mergeEvents } from "../features/runs/useRun";
import { baseRun, ev, MockEventSource } from "./fixtures";
import { httpError, mockFetch, renderWithProviders } from "./utils";

beforeEach(() => {
  MockEventSource.reset();
  vi.stubGlobal("EventSource", MockEventSource);
  tokenStore.set("tok-abc");
});

const emit = (e: ReturnType<typeof ev>) => act(() => MockEventSource.last.emit(e));

describe("LiveRunPanel", () => {
  it("connects to the SSE endpoint with ?token= and renders each event with agent, tool, model, tokens, latency, cost", async () => {
    mockFetch({ "GET /runs/run_1": baseRun() });
    renderWithProviders(<LiveRunPanel runId="run_1" />);
    await waitFor(() => expect(MockEventSource.instances.length).toBe(1));
    expect(MockEventSource.last.url).toMatch(/\/runs\/run_1\/events\?token=tok-abc$/);

    await emit(ev(1, "stage", { stage: "intake", agent: "intake", message: "Reading your idea" }));
    await emit(
      ev(2, "llm_call", {
        stage: "scorers",
        agent: "demand_pain_scorer",
        model: "scorer-lora@v2",
        tokens_in: 600,
        tokens_out: 70,
        latency_ms: 420,
        cost_usd: 0.0006,
        message: "demand pain scored",
      }),
    );
    await emit(ev(3, "tool_call", { stage: "evidence", agent: "retriever", tool: "kb.search", latency_ms: 3, cache_hit: true, message: "Cached search" }));

    const rows = await screen.findAllByTestId("run-event");
    expect(rows).toHaveLength(3);
    const llm = rows[1];
    expect(within(llm).getByText("Demand Pain Scorer")).toBeInTheDocument();
    expect(within(llm).getByText("scorer-lora@v2")).toBeInTheDocument();
    expect(within(llm).getByText(/600 in \/ 70 out/)).toBeInTheDocument();
    expect(within(llm).getByText("420ms")).toBeInTheDocument();
    expect(within(llm).getByText("$0.0006")).toBeInTheDocument();
    const tool = rows[2];
    expect(within(tool).getByText(/tool: kb\.search/)).toBeInTheDocument();
    expect(within(tool).getByText(/cache hit/i)).toBeInTheDocument();
    expect(within(rows[0]).queryByText(/cache hit/i)).toBeNull();
  });

  it("shows spend versus budget from the latest event", async () => {
    mockFetch({ "GET /runs/run_1": baseRun({ budget_usd: 0.5 }) });
    renderWithProviders(<LiveRunPanel runId="run_1" />);
    await waitFor(() => expect(MockEventSource.instances.length).toBe(1));
    await emit(ev(1, "llm_call", { total_cost_usd: 0.1234, budget_usd: 0.5 }));
    expect(await screen.findByTestId("spend-text")).toHaveTextContent("$0.1234 of $0.50 budget");
  });

  it("de-duplicates replayed events by seq after a reconnect", async () => {
    mockFetch({ "GET /runs/run_1": baseRun() });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    renderWithProviders(<LiveRunPanel runId="run_1" />);
    await waitFor(() => expect(MockEventSource.instances.length).toBe(1));
    await emit(ev(1, "stage", { stage: "intake" }));
    await emit(ev(2, "tool_call", { tool: "kb.search" }));
    expect(await screen.findAllByTestId("run-event")).toHaveLength(2);

    // connection drops; client reconnects with backoff, server replays history
    act(() => MockEventSource.last.fail());
    expect(await screen.findByText(/reconnecting/i)).toBeInTheDocument();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1100);
    });
    expect(MockEventSource.instances.length).toBe(2);
    await emit(ev(1, "stage", { stage: "intake" }));
    await emit(ev(2, "tool_call", { tool: "kb.search" }));
    await emit(ev(3, "decision", { message: "new after reconnect" }));
    const rows = await screen.findAllByTestId("run-event");
    expect(rows.map((r) => r.getAttribute("data-seq"))).toEqual(["1", "2", "3"]);
  });

  it("closes the stream on a done event and shows the completed state", async () => {
    const run = baseRun();
    const m = mockFetch({ "GET /runs/run_1": () => run });
    renderWithProviders(<LiveRunPanel runId="run_1" />);
    await waitFor(() => expect(MockEventSource.instances.length).toBe(1));
    run.status = "completed";
    run.finished_at = new Date().toISOString();
    await emit(ev(1, "done", { message: "Run completed" }));
    await waitFor(() => expect(screen.getByTestId("run-status")).toHaveTextContent("Completed"));
    expect(MockEventSource.last.closed).toBe(true);
    expect(m.find("GET", "/runs/run_1").length).toBeGreaterThan(1);
  });

  it("cancels a running run", async () => {
    const m = mockFetch({ "GET /runs/run_1": baseRun(), "POST /runs/run_1/cancel": { status: "cancelled" } });
    renderWithProviders(<LiveRunPanel runId="run_1" />);
    await userEvent.click(await screen.findByRole("button", { name: /cancel run/i }));
    await waitFor(() => expect(m.find("POST", "/runs/run_1/cancel")).toHaveLength(1));
  });

  it.each([
    ["failed", { error: "Critic timed out" }, /critic timed out/i],
    ["declined", {}, /expensive search declined/i],
    ["cancelled", {}, /run cancelled/i],
  ] as const)("renders a graceful %s state", async (status, extra, text) => {
    mockFetch({ "GET /runs/run_1": baseRun({ status, finished_at: new Date().toISOString(), ...extra }) });
    renderWithProviders(<LiveRunPanel runId="run_1" />);
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /cancel run/i })).toBeNull();
  });

  it("shows an error state with retry when the run cannot be loaded", async () => {
    vi.stubGlobal("EventSource", undefined);
    mockFetch({ "GET /runs/run_1": httpError(500, "boom") });
    renderWithProviders(<LiveRunPanel runId="run_1" />);
    expect(await screen.findByText(/could not load this run/i, undefined, { timeout: 8000 })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /retry/i })).toBeInTheDocument();
  }, 15000);

  it("mergeEvents unions by seq and sorts", () => {
    const merged = mergeEvents([ev(2, "stage"), ev(1, "stage")], [ev(2, "stage", { message: "dup" }), ev(3, "done")]);
    expect(merged.map((e) => e.seq)).toEqual([1, 2, 3]);
    expect(merged[1].message).toBe("event 2");
  });
});
