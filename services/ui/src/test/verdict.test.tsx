import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { VerdictCard } from "../features/verdict/VerdictCard";
import { VerdictWorkspace } from "../features/verdict/VerdictWorkspace";
import { EVIDENCE, result, verdict } from "./fixtures";
import { httpError, mockFetch, renderWithProviders } from "./utils";

describe("VerdictCard", () => {
  it("renders verdict, stability, version, score, confidence, gates and failure reasons", () => {
    renderWithProviders(<VerdictCard verdict={verdict()} evidence={EVIDENCE} title="Study matcher" />);
    expect(screen.getByTestId("verdict-main")).toHaveTextContent("PIVOT");
    expect(screen.getByTestId("stability-badge")).toHaveTextContent(/borderline/i);
    expect(screen.getByTestId("version-badge")).toHaveTextContent("v1");
    expect(screen.getByText("61.2")).toBeInTheDocument();
    expect(screen.getByText("74%")).toBeInTheDocument();
    expect(screen.getByTestId("gate-risk")).toHaveAttribute("data-pass", "false");
    expect(screen.getByTestId("gate-risk")).toHaveTextContent(/minors' data without consent/i);
    expect(screen.getByTestId("gate-evidence")).toHaveAttribute("data-pass", "true");
    expect(screen.getAllByTestId("dimension-row")).toHaveLength(6);
  });

  it("shows weights, thresholds and sensitivity with flip details", () => {
    renderWithProviders(<VerdictCard verdict={verdict()} />);
    expect(within(screen.getByTestId("weights")).getByText("25%")).toBeInTheDocument();
    expect(within(screen.getByTestId("thresholds")).getByText("70")).toBeInTheDocument();
    const sens = screen.getByTestId("sensitivity");
    expect(sens).toHaveTextContent("4/20");
    expect(sens).toHaveTextContent(/flips PIVOT to NO-GO/);
  });

  it("evidence chips open the source link and a drawer with the quote", async () => {
    renderWithProviders(<VerdictCard verdict={verdict()} evidence={EVIDENCE} />);
    const link = screen.getByRole("link", { name: /open source for card_1#c0/i });
    expect(link).toHaveAttribute("href", "https://news.ycombinator.com/item?id=1");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", expect.stringContaining("noopener"));
    await userEvent.click(screen.getByRole("button", { name: /hackernews · card_1#c0/i }));
    const drawer = await screen.findByTestId("evidence-drawer");
    expect(within(drawer).getByText(/students struggle to find study partners/i)).toBeInTheDocument();
    expect(within(drawer).getByRole("link", { name: /open original source/i })).toHaveAttribute("href", "https://news.ycombinator.com/item?id=1");
  });

  it("explains INSUFFICIENT_EVIDENCE: what was missing and what to do", () => {
    const v = verdict({
      verdict: "INSUFFICIENT_EVIDENCE",
      score: 0,
      gates: { evidence: "fail", feasibility: "pass", risk: "pass", duplicate: "pass", failure_reasons: { evidence: "Only 1 independent source; 3 required." } },
      scores: verdict().scores.map((s, i) => ({ ...s, abstained: i === 0, evidence_ids: [] })),
      what_would_make_go: [],
      reason: "Too few sources.",
    });
    renderWithProviders(<VerdictCard verdict={v} />);
    const panel = screen.getByTestId("insufficient-evidence");
    expect(panel).toHaveTextContent(/not enough evidence/i);
    expect(panel).toHaveTextContent("Too few sources.");
    expect(panel).toHaveTextContent(/Only 1 independent source; 3 required\./);
    expect(panel).toHaveTextContent(/demand pain scorer abstained/i);
    expect(panel).toHaveTextContent(/what you can do/i);
    expect(screen.getByText("n/a")).toBeInTheDocument();
  });

  it("lists what-if proposals and applies one", async () => {
    const onApply = vi.fn();
    renderWithProviders(<VerdictCard verdict={verdict()} onApplyWhatIf={onApply} />);
    expect(screen.getByTestId("whatif-item")).toHaveTextContent(/raise demand from 2\.0 to 3\.0/i);
    await userEvent.click(screen.getByRole("button", { name: /apply: raise demand/i }));
    expect(onApply).toHaveBeenCalledWith(expect.objectContaining({ dimension: "demand_pain", delta: 1 }));
  });
});

describe("VerdictWorkspace: challenge, what-if and versions", () => {
  const v2 = verdict({ version: 2, verdict: "GO", score: 72.1, stability: "STABLE", what_would_make_go: [] });

  it("shows a defended challenge outcome and switches to the new version", async () => {
    const m = mockFetch({
      "GET /ideas/idea_1/versions": [{ version: 1, text: "t", created_at: "2026-01-01T00:00:00Z", verdict: verdict() }],
      "POST /ideas/idea_1/challenge": {
        outcome: "defended",
        supported: true,
        reason: "Evidence directly supports the claim.",
        verified_evidence_ids: ["card_1#c0"],
        verdict: verdict({ version: 2 }),
      },
    });
    renderWithProviders(<VerdictWorkspace initial={result()} />);
    await userEvent.click(await screen.findByRole("button", { name: /challenge demand pain claim/i }));
    const dlg = await screen.findByTestId("challenge-dialog");
    await userEvent.click(within(dlg).getByRole("button", { name: /run challenge/i }));
    const outcome = await within(dlg).findByTestId("challenge-outcome");
    expect(outcome).toHaveAttribute("data-outcome", "defended");
    expect(outcome).toHaveTextContent(/claim defended/i);
    expect(outcome).toHaveTextContent(/evidence directly supports/i);
    expect(m.find("POST", "/ideas/idea_1/challenge")[0].body).toMatchObject({ dimension: "demand_pain" });
    await waitFor(() => expect(screen.getByTestId("version-badge")).toHaveTextContent("v2"));
  });

  it("shows a removed claim with penalty and creates a new version", async () => {
    mockFetch({
      "GET /ideas/idea_1/versions": [{ version: 1, text: "t", created_at: "2026-01-01T00:00:00Z", verdict: verdict() }],
      "POST /ideas/idea_1/challenge": {
        outcome: "removed",
        supported: false,
        reason: "No cited evidence contains this claim.",
        verified_evidence_ids: [],
        verdict: verdict({ version: 2, verdict: "NO-GO", score: 44 }),
      },
    });
    renderWithProviders(<VerdictWorkspace initial={result()} />);
    await userEvent.click(await screen.findByRole("button", { name: /challenge demand pain claim/i }));
    const dlg = await screen.findByTestId("challenge-dialog");
    await userEvent.click(within(dlg).getByRole("button", { name: /run challenge/i }));
    const outcome = await within(dlg).findByTestId("challenge-outcome");
    expect(outcome).toHaveAttribute("data-outcome", "removed");
    expect(outcome).toHaveTextContent(/claim removed/i);
    expect(outcome).toHaveTextContent(/penalty was applied/i);
    expect(outcome).toHaveTextContent(/v2 \(NO-GO, 44\.0\)/);
  });

  it("surfaces a challenge API error inline", async () => {
    mockFetch({
      "GET /ideas/idea_1/versions": [{ version: 1, text: "t", created_at: "x", verdict: verdict() }],
      "POST /ideas/idea_1/challenge": httpError(500, "critic offline"),
    });
    renderWithProviders(<VerdictWorkspace initial={result()} />);
    await userEvent.click(await screen.findByRole("button", { name: /challenge demand pain claim/i }));
    const dlg = await screen.findByTestId("challenge-dialog");
    await userEvent.click(within(dlg).getByRole("button", { name: /run challenge/i }));
    expect(await within(dlg).findByRole("alert")).toHaveTextContent(/critic offline/i);
  });

  it("applies a what-if to create v2, then offers a version switcher and diff", async () => {
    const m = mockFetch({
      "GET /ideas/idea_1/versions": [{ version: 1, text: "t", created_at: "x", verdict: verdict() }],
      "POST /ideas/idea_1/whatif": { verdict: v2 },
    });
    renderWithProviders(<VerdictWorkspace initial={result()} />);
    await userEvent.click(await screen.findByRole("button", { name: /apply: raise demand/i }));
    await waitFor(() => expect(screen.getByTestId("version-badge")).toHaveTextContent("v2"));
    expect(m.find("POST", "/ideas/idea_1/whatif")[0].body).toEqual({ change: "Raise demand from 2.0 to 3.0", dimension: "demand_pain", delta: 1 });
    expect(screen.getByTestId("verdict-main")).toHaveTextContent("GO");

    const group = screen.getByRole("group", { name: /verdict versions/i });
    await userEvent.click(within(group).getByRole("button", { name: /^v1/ }));
    expect(screen.getByTestId("version-badge")).toHaveTextContent("v1");
    await userEvent.click(within(group).getByRole("button", { name: /^v2/ }));
    await userEvent.click(screen.getByRole("button", { name: /compare v1 vs v2/i }));
    const diff = screen.getByTestId("version-diff");
    expect(diff).toHaveTextContent(/v1 vs v2/);
    expect(diff).toHaveTextContent("+10.9 score");
  });
});
