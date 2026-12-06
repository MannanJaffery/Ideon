import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { tokenStore } from "../api";
import { LiveRunPanel } from "../features/runs/LiveRunPanel";
import { baseRun, MockEventSource } from "./fixtures";
import { httpError, mockFetch, renderWithProviders } from "./utils";

beforeEach(() => {
  MockEventSource.reset();
  vi.stubGlobal("EventSource", MockEventSource);
  tokenStore.set("tok");
});

describe("clarifying question dialog", () => {
  const waiting = baseRun({
    status: "waiting_clarification",
    clarifying_question: { question_id: "q1", question: "Who is the primary user?", why: "Cohorts differ.", options: ["First-year", "Final-year"] },
  });

  it("opens automatically and posts the chosen option", async () => {
    const m = mockFetch({ "GET /runs/run_1": waiting, "POST /runs/run_1/answer": { status: "running" } });
    renderWithProviders(<LiveRunPanel runId="run_1" />);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Who is the primary user?")).toBeInTheDocument();
    expect(within(dialog).getByText(/cohorts differ/i)).toBeInTheDocument();
    const send = within(dialog).getByRole("button", { name: /send answer/i });
    expect(send).toBeDisabled();
    await userEvent.click(within(dialog).getByLabelText("Final-year"));
    await userEvent.click(send);
    await waitFor(() => expect(m.find("POST", "/runs/run_1/answer")).toHaveLength(1));
    expect(m.find("POST", "/runs/run_1/answer")[0].body).toEqual({ answer: "Final-year" });
  });

  it("prefers a typed free-text answer", async () => {
    const m = mockFetch({ "GET /runs/run_1": waiting, "POST /runs/run_1/answer": { status: "running" } });
    renderWithProviders(<LiveRunPanel runId="run_1" />);
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText(/own words/i), "Graduate students");
    await userEvent.click(within(dialog).getByRole("button", { name: /send answer/i }));
    await waitFor(() => expect(m.find("POST", "/runs/run_1/answer")[0]?.body).toEqual({ answer: "Graduate students" }));
  });

  it("can be dismissed and re-opened from the banner", async () => {
    mockFetch({ "GET /runs/run_1": waiting });
    renderWithProviders(<LiveRunPanel runId="run_1" />);
    await userEvent.click(await screen.findByRole("button", { name: /answer later/i }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await userEvent.click(screen.getByRole("button", { name: /answer question/i }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("shows the server error inline when the answer fails", async () => {
    mockFetch({ "GET /runs/run_1": waiting, "POST /runs/run_1/answer": httpError(409, "Run is not waiting for an answer") });
    renderWithProviders(<LiveRunPanel runId="run_1" />);
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByLabelText("First-year"));
    await userEvent.click(within(dialog).getByRole("button", { name: /send answer/i }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(/not waiting/i);
  });
});

describe("approval dialog", () => {
  const waiting = baseRun({
    status: "waiting_approval",
    cost_usd: 0.05,
    pending_approval: { action: "Deep web scouting (3 sources)", estimated_cost_usd: 0.08, reason: "Only 2 evidence items in the KB." },
  });

  it("shows cost, action and reason and posts approve", async () => {
    const m = mockFetch({ "GET /runs/run_1": waiting, "POST /runs/run_1/approve": { status: "running" } });
    renderWithProviders(<LiveRunPanel runId="run_1" />);
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByTestId("approval-cost")).toHaveTextContent("$0.0800");
    expect(within(dialog).getByText("Deep web scouting (3 sources)")).toBeInTheDocument();
    expect(within(dialog).getByText(/only 2 evidence items/i)).toBeInTheDocument();
    expect(within(dialog).getByText(/\$0\.1300 \/ \$0\.25/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: /approve/i }));
    await waitFor(() => expect(m.find("POST", "/runs/run_1/approve")[0]?.body).toEqual({ approved: true }));
  });

  it("posts decline", async () => {
    const m = mockFetch({ "GET /runs/run_1": waiting, "POST /runs/run_1/approve": { status: "declined" } });
    renderWithProviders(<LiveRunPanel runId="run_1" />);
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: /decline/i }));
    await waitFor(() => expect(m.find("POST", "/runs/run_1/approve")[0]?.body).toEqual({ approved: false }));
  });

  it("cannot be dismissed with Escape", async () => {
    mockFetch({ "GET /runs/run_1": waiting });
    renderWithProviders(<LiveRunPanel runId="run_1" />);
    await screen.findByRole("dialog");
    await userEvent.keyboard("{Escape}");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});
